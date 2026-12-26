"""Accounting modules for three standards, each posting only through journals:

  * PSAK 71 - expected credit loss (ECL) on trade receivables, simplified approach with a provision matrix:
    receivables are aged from the General Ledger (FIFO: receipts settle the oldest invoices first), each age
    bucket gets a loss rate, an optional forward-looking adjustment is applied, and an AJ journal brings the
    allowance account to the required balance.
  * PSAK 73 - leases (lessee): right-of-use asset and lease liability at the present value of the payments,
    a monthly schedule (interest at the effective rate, straight-line depreciation), and monthly journals with
    catch-up like the fixed-asset depreciation run.
  * Investments in subsidiaries (PSAK 227 separate financial statements, cost or equity method) and in
    associates / joint ventures (PSAK 228 equity method): share of profit, dividends and impairment.

Only DRAFT / SUBMITTED / POSTED journals that are not reversed count (assets._valid_sql)."""
import datetime as dt
import json

from db import rows, one
from ledger import AccountingError, Book, create_journal, submit_journal, audit, parse_date, month_end, to_minor
from assets import _valid_sql, ym, ym_add, ym_diff, _go_live_ym
import reports


def _acct(conn, company_id, aid, label, cats=None, required=True):
    if not aid:
        if required:
            raise AccountingError(f"{label} wajib diisi.")
        return None
    a = one(conn.execute("SELECT id, code, name, category, is_header FROM accounts WHERE id=? AND company_id=?",
                         (int(aid), company_id)))
    if not a or a['is_header']:
        raise AccountingError(f"{label}: pilih akun detail (bukan header) milik perusahaan ini.")
    if cats and a['category'] not in cats:
        raise AccountingError(f"{label}: kategori akun {a['code']} tidak sesuai.")
    return a['id']


def _money(body, key, label, allow_zero=False):
    try:
        v = to_minor(body.get(key) or 0)
    except Exception:
        raise AccountingError(f"{label} tidak valid.")
    if v < 0 or (v == 0 and not allow_zero):
        raise AccountingError(f"{label} harus lebih dari 0.")
    return v


def _journal(conn, company_id, user, ip, date, jtype, ref, desc, lines, submit):
    lines = [l for l in lines if l.get('debit') or l.get('credit')]
    jid = create_journal(conn, company_id, user, {'date': date, 'journal_type': jtype, 'reference': ref,
                                                  'description': desc, 'lines': lines}, ip)
    if submit:
        submit_journal(conn, company_id, user, jid, ip)
    return jid


def _gl(conn, company_id, account_ids, as_of, sign=1):
    """Posted balance (debit +) of accounts at a date, incl. COA opening, times sign."""
    if not account_ids:
        return 0
    book = Book(conn, [company_id])
    cum = book.cumulative(as_of)
    codes = [r[0] for r in conn.execute(f"SELECT code FROM accounts WHERE id IN ({','.join('?' * len(account_ids))})",
                                        list(account_ids))]
    return sign * sum(cum.get(c, 0) for c in codes)


# =================================================================== PSAK 71

ECL_BUCKETS = [('current', 'Belum jatuh tempo', None, 0, 0.5), ('d30', '1–30 hari', 1, 30, 1.0),
               ('d60', '31–60 hari', 31, 60, 3.0), ('d90', '61–90 hari', 61, 90, 5.0),
               ('d180', '91–180 hari', 91, 180, 15.0), ('d365', '181–365 hari', 181, 365, 50.0),
               ('over365', '> 365 hari', 366, None, 100.0)]


def _ecl_bucket(days):
    for key, _l, lo, hi, _r in ECL_BUCKETS:
        if (lo is None or days >= lo) and (hi is None or days <= hi):
            return key
    return 'over365'


def ecl_config(conn, company_id):
    raw = conn.execute("SELECT value FROM settings WHERE company_id=? AND key='ecl_config'", (company_id,)).fetchone()
    cfg = json.loads(raw[0]) if raw and raw[0] else {}
    if not cfg.get('receivable_account_ids'):
        cand = rows(conn.execute(
            "SELECT id, name FROM accounts WHERE company_id=? AND is_header=0 AND is_active=1 AND category='ASSET' "
            "AND normal_balance='D' AND (account_type='AR' OR fs_line='ar') ORDER BY code", (company_id,)))
        named = [r['id'] for r in cand if 'piutang usaha' in (r['name'] or '').lower()]
        cfg['receivable_account_ids'] = named or [r['id'] for r in cand]
    if not cfg.get('allowance_account_id'):
        r = conn.execute("SELECT id FROM accounts WHERE company_id=? AND is_header=0 AND category='ASSET' AND "
                         "(lower(name) LIKE '%cadangan%' OR lower(name) LIKE '%penurunan nilai%' OR lower(name) LIKE '%allowance%' "
                         "OR lower(name) LIKE '%penyisihan piutang%') ORDER BY code LIMIT 1", (company_id,)).fetchone()
        cfg['allowance_account_id'] = r[0] if r else None
    if not cfg.get('expense_account_id'):
        r = conn.execute("SELECT id FROM accounts WHERE company_id=? AND is_header=0 AND category IN ('OPEX','OTHER_EXPENSE') AND "
                         "(fs_line='bad_debt_expe' OR lower(name) LIKE '%kerugian kredit%' OR lower(name) LIKE '%penurunan nilai%' "
                         "OR lower(name) LIKE '%piutang tak tertagih%' OR lower(name) LIKE '%bad debt%') "
                         "ORDER BY (lower(name) LIKE '%piutang%') DESC, code LIMIT 1",
                         (company_id,)).fetchone()
        cfg['expense_account_id'] = r[0] if r else None
    cfg.setdefault('terms_days', 30)
    cfg.setdefault('forward_pct', 0.0)
    rates = cfg.get('rates') or {}
    cfg['rates'] = {k: float(rates.get(k, d)) for k, _l, _lo, _hi, d in ECL_BUCKETS}
    return cfg


def save_ecl_config(conn, company_id, user, body, ip=None):
    cfg = {'receivable_account_ids': [_acct(conn, company_id, a, 'Akun piutang', ('ASSET',))
                                      for a in (body.get('receivable_account_ids') or [])]}
    if not cfg['receivable_account_ids']:
        raise AccountingError("Pilih minimal satu akun Piutang Usaha.")
    cfg['allowance_account_id'] = _acct(conn, company_id, body.get('allowance_account_id'), 'Akun cadangan kerugian', ('ASSET',))
    if cfg['allowance_account_id'] in cfg['receivable_account_ids']:
        raise AccountingError("Akun cadangan kerugian harus berbeda dari akun piutang.")
    cfg['expense_account_id'] = _acct(conn, company_id, body.get('expense_account_id'), 'Akun beban kerugian kredit',
                                      ('OPEX', 'OTHER_EXPENSE', 'COGS'))
    try:
        cfg['terms_days'] = int(body.get('terms_days') or 0)
        cfg['forward_pct'] = float(body.get('forward_pct') or 0)
        rates = body.get('rates') or {}
        cfg['rates'] = {k: float(rates.get(k, d)) for k, _l, _lo, _hi, d in ECL_BUCKETS}
    except (TypeError, ValueError):
        raise AccountingError("Termin, penyesuaian forward-looking dan tarif harus berupa angka.")
    if not 0 <= cfg['terms_days'] <= 365:
        raise AccountingError("Termin pembayaran 0–365 hari.")
    if not -100 < cfg['forward_pct'] <= 500:
        raise AccountingError("Penyesuaian forward-looking tidak wajar.")
    if any(not 0 <= v <= 100 for v in cfg['rates'].values()):
        raise AccountingError("Tarif kerugian harus 0–100%.")
    conn.execute("INSERT INTO settings(company_id, key, value) VALUES (?, 'ecl_config', ?) "
                 "ON CONFLICT(company_id, key) DO UPDATE SET value=excluded.value", (company_id, json.dumps(cfg)))
    audit(conn, user['id'], company_id, 'ECL_CONFIG', 'settings', None, cfg, ip)
    return cfg


def _receivable_items(conn, company_id, account_ids, as_of, terms_days):
    """Open receivable items per (account, customer) at as_of. Opening balances come from the per-customer openings
    (partner_openings) where they exist, the rest of the COA opening as one item dated the day before go-live.
    Due date = journal due date, else date + customer terms, else date + the default terms. Per customer, receipts
    settle the oldest invoices first (FIFO); receipts not tagged to a customer then settle the oldest remaining
    items of the account; what is left over is a customer advance (no credit risk)."""
    as_of_d = parse_date(as_of)
    go_live = parse_date(conn.execute("SELECT go_live_date FROM companies WHERE id=?", (company_id,)).fetchone()[0])
    default_due = lambda d, t=None: (parse_date(d) + dt.timedelta(days=terms_days if t is None else t)).isoformat()
    out = []
    for aid in account_ids:
        a = one(conn.execute("SELECT id, code, name, opening_balance, normal_balance FROM accounts WHERE id=?", (aid,)))
        groups = {}
        ob = a['opening_balance'] if a['normal_balance'] == 'D' else -a['opening_balance']
        for r in conn.execute("SELECT partner_id, doc_date, due_date, reference, amount FROM partner_openings "
                              "WHERE company_id=? AND account_id=? ORDER BY doc_date", (company_id, aid)):
            groups.setdefault(r['partner_id'], []).append({'date': r['doc_date'], 'due': r['due_date'], 'amt': r['amount'],
                                                           'ref': r['reference'] or 'Saldo awal'})
            ob -= r['amount']
        if ob:
            d0 = (go_live - dt.timedelta(days=1)).isoformat()
            groups.setdefault(None, []).insert(0, {'date': d0, 'due': default_due(d0), 'amt': ob, 'ref': 'Saldo awal'})
        for r in conn.execute(
                "SELECT j.date, j.due_date, j.number, l.debit, l.credit, l.partner_id, p.terms_days FROM journal_lines l "
                "JOIN journals j ON j.id=l.journal_id LEFT JOIN partners p ON p.id=l.partner_id "
                "WHERE l.account_id=? AND j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' AND j.date<=? "
                "ORDER BY j.date, j.id, l.line_no", (aid, company_id, as_of)):
            due = r['due_date'] or default_due(r['date'], r['terms_days'] if r['partner_id'] and r['terms_days'] else None)
            groups.setdefault(r['partner_id'], []).append({'date': r['date'], 'due': due, 'amt': r['debit'] - r['credit'],
                                                           'ref': r['number']})
        opens_all, leftover = [], {}

        def settle(opens, credit):
            for o in opens:
                use = min(credit, o['open'])
                o['open'] -= use
                credit -= use
            return credit
        for pid, its in groups.items():
            opens = [dict(it, open=it['amt'], pid=pid) for it in its if it['amt'] > 0]
            leftover[pid] = settle(opens, sum(-it['amt'] for it in its if it['amt'] < 0))
            opens_all += opens
        if leftover.get(None):   # untagged receipts: oldest remaining items of the account
            opens_all.sort(key=lambda o: (o['due'], o['date']))
            leftover[None] = settle(opens_all, leftover[None])
        for o in opens_all:
            if o['open'] > 0:
                days = (as_of_d - parse_date(o['due'])).days
                out.append({'account_id': aid, 'account_code': a['code'], 'account_name': a['name'], 'partner_id': o['pid'],
                            'date': o['date'], 'due': o['due'], 'ref': o['ref'], 'open': o['open'],
                            'days_overdue': max(days, 0), 'bucket': _ecl_bucket(days)})
        for pid, credit in leftover.items():
            if credit:
                out.append({'account_id': aid, 'account_code': a['code'], 'account_name': a['name'], 'partner_id': pid,
                            'date': as_of, 'due': as_of, 'ref': 'Kelebihan bayar / uang muka', 'open': -credit,
                            'days_overdue': 0, 'bucket': 'advance'})
    return out


def _ecl_pending(conn, company_id):
    """Allowance adjustments in journals not yet posted (counted so a second run does not double-book)."""
    return sum(r[0] for r in conn.execute(
        f"SELECT e.adjustment FROM ecl_runs e JOIN journals j ON j.id=e.journal_id WHERE e.company_id=? "
        f"AND j.status IN ('DRAFT','SUBMITTED') AND {_valid_sql('j')}", (company_id,)))


def ecl_upload_info(conn, company_id, as_of):
    u = one(conn.execute("SELECT u.*, us.full_name created_by_name, (SELECT COUNT(*) FROM ecl_upload_items i WHERE i.upload_id=u.id) n, "
                         "(SELECT COALESCE(SUM(amount),0) FROM ecl_upload_items i WHERE i.upload_id=u.id) total "
                         "FROM ecl_uploads u LEFT JOIN users us ON us.id=u.created_by WHERE u.company_id=? AND u.as_of=?",
                         (company_id, as_of)))
    return u


def _upload_items(conn, upload_id, as_of):
    as_of_d = parse_date(as_of)
    out = []
    for r in conn.execute("SELECT i.*, a.code account_code, a.name account_name FROM ecl_upload_items i "
                          "LEFT JOIN accounts a ON a.id=i.account_id WHERE i.upload_id=? ORDER BY i.row_no", (upload_id,)):
        if r['amount'] < 0:
            bucket, days = 'advance', 0
        else:
            days = (as_of_d - parse_date(r['due_date'])).days
            bucket = _ecl_bucket(days)
        out.append({'account_id': r['account_id'], 'account_code': r['account_code'] or '', 'account_name': r['account_name'] or '',
                    'partner_id': r['partner_id'], 'customer': ' · '.join(x for x in (r['customer_code'], r['customer_name']) if x),
                    'date': r['invoice_date'], 'due': r['due_date'], 'ref': r['invoice'], 'open': r['amount'],
                    'days_overdue': max(days, 0), 'bucket': bucket})
    return out


def save_ecl_upload(conn, company_id, user, as_of, filename, items, ip=None):
    """Store an AR aging from Excel as the ECL data for as_of (replaces an earlier upload for that date).
    items: dicts with row_no, customer_code, customer_name, invoice, invoice_date, due_date, account_code, amount."""
    if not items:
        raise AccountingError("Tidak ada baris piutang di file.")
    cfg = ecl_config(conn, company_id)
    partners = {r['code'].upper(): r['id'] for r in conn.execute("SELECT id, code FROM partners WHERE company_id=?", (company_id,))}
    accts = {r['code']: r['id'] for r in conn.execute("SELECT id, code FROM accounts WHERE company_id=? AND is_header=0", (company_id,))}
    default_acct = cfg['receivable_account_ids'][0] if len(cfg['receivable_account_ids']) == 1 else None
    errors = []
    for it in items:
        if it.get('account_code'):
            it['account_id'] = accts.get(it['account_code'])
            if not it['account_id']:
                errors.append({'row': it['row_no'], 'error': f"Akun {it['account_code']} tidak ada di Chart of Account"})
        else:
            it['account_id'] = default_acct
        it['partner_id'] = partners.get((it.get('customer_code') or '').upper())
        if not it.get('due_date'):
            it['due_date'] = (parse_date(it['invoice_date']) + dt.timedelta(days=cfg['terms_days'])).isoformat()
    if errors:
        raise AccountingError(f"File ditolak: {len(errors)} kesalahan.", details=errors)
    old = conn.execute("SELECT id FROM ecl_uploads WHERE company_id=? AND as_of=?", (company_id, as_of)).fetchone()
    if old:
        conn.execute("DELETE FROM ecl_upload_items WHERE upload_id=?", (old[0],))
        conn.execute("DELETE FROM ecl_uploads WHERE id=?", (old[0],))
    uid = conn.execute("INSERT INTO ecl_uploads(company_id, as_of, filename, created_by) VALUES (?,?,?,?)",
                       (company_id, as_of, filename, user['id'])).lastrowid
    conn.executemany("INSERT INTO ecl_upload_items(upload_id, row_no, partner_id, customer_code, customer_name, invoice, "
                     "invoice_date, due_date, account_id, amount) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     [(uid, it['row_no'], it['partner_id'], it.get('customer_code'), it.get('customer_name'), it.get('invoice'),
                       it.get('invoice_date'), it['due_date'], it['account_id'], it['amount']) for it in items])
    audit(conn, user['id'], company_id, 'ECL_UPLOAD', 'ecl_upload', uid,
          {'as_of': as_of, 'file': filename, 'rows': len(items), 'total': sum(i['amount'] for i in items)}, ip)
    return {'id': uid, 'rows': len(items), 'total': sum(i['amount'] for i in items),
            'matched_customers': sum(1 for i in items if i['partner_id'])}


def delete_ecl_upload(conn, company_id, user, as_of, ip=None):
    u = conn.execute("SELECT id FROM ecl_uploads WHERE company_id=? AND as_of=?", (company_id, as_of)).fetchone()
    if not u:
        raise AccountingError("Tidak ada upload untuk tanggal ini.", status=404)
    conn.execute("DELETE FROM ecl_upload_items WHERE upload_id=?", (u[0],))
    conn.execute("DELETE FROM ecl_uploads WHERE id=?", (u[0],))
    audit(conn, user['id'], company_id, 'ECL_UPLOAD_DELETE', 'ecl_upload', u[0], {'as_of': as_of}, ip)


def ecl(conn, company_id, as_of, source='auto'):
    """source: 'auto' = the Excel upload for as_of when there is one, else the GL aging; 'gl' = always the GL."""
    cfg = ecl_config(conn, company_id)
    upload = ecl_upload_info(conn, company_id, as_of)
    use_upload = bool(upload) and source != 'gl'
    if use_upload:
        items = _upload_items(conn, upload['id'], as_of)
    else:
        items = _receivable_items(conn, company_id, cfg['receivable_account_ids'], as_of, cfg['terms_days'])
    partners = {r['id']: r for r in rows(conn.execute("SELECT id, code, name FROM partners WHERE company_id=?", (company_id,)))}
    fl = 1 + cfg['forward_pct'] / 100
    matrix = []
    for key, label, _lo, _hi, _d in ECL_BUCKETS:
        gross = sum(i['open'] for i in items if i['bucket'] == key)
        rate = cfg['rates'][key]
        ecl_amt = round(gross * rate / 100 * fl)
        matrix.append({'key': key, 'label': label, 'gross': gross, 'rate': rate, 'rate_adj': round(rate * fl, 4), 'ecl': ecl_amt})
    advance = -sum(i['open'] for i in items if i['bucket'] == 'advance')
    gross = sum(m['gross'] for m in matrix)
    required = sum(m['ecl'] for m in matrix)
    posted = _gl(conn, company_id, [cfg['allowance_account_id']], as_of, -1) if cfg['allowance_account_id'] else 0
    pending = _ecl_pending(conn, company_id)
    existing = posted + pending
    gl_receivable = _gl(conn, company_id, cfg['receivable_account_ids'], as_of)
    by_cust = {}
    for i in items:
        if i['bucket'] == 'advance':
            continue
        p = partners.get(i['partner_id'])
        label = f"{p['code']} · {p['name']}" if p else (i.get('customer') or '(tanpa pelanggan)')
        k = (label, i['account_id'])
        r = by_cust.setdefault(k, {'partner': label,
                                   'account': f"{i['account_code']} {i['account_name']}",
                                   **{b[0]: 0 for b in ECL_BUCKETS}, 'gross': 0, 'ecl': 0})
        r[i['bucket']] += i['open']
        r['gross'] += i['open']
    for r in by_cust.values():
        r['ecl'] = sum(round(r[k] * cfg['rates'][k] / 100 * fl) for k, *_ in ECL_BUCKETS)
    accts = {r['id']: r for r in rows(conn.execute("SELECT id, code, name FROM accounts WHERE company_id=?", (company_id,)))}
    runs = rows(conn.execute(
        "SELECT e.id, e.as_of, e.gross, e.required, e.existing, e.adjustment, j.id journal_id, j.number, j.status "
        "FROM ecl_runs e JOIN journals j ON j.id=e.journal_id WHERE e.company_id=? ORDER BY e.as_of DESC, e.id DESC LIMIT 24",
        (company_id,)))
    return {
        'as_of': as_of, 'config': cfg,
        'accounts': {'receivables': [accts[a] for a in cfg['receivable_account_ids'] if a in accts],
                     'allowance': accts.get(cfg['allowance_account_id']), 'expense': accts.get(cfg['expense_account_id'])},
        'matrix': matrix, 'gross': gross, 'advance': advance, 'required': required,
        'allowance_posted': posted, 'allowance_pending': pending, 'existing': existing, 'adjustment': required - existing,
        'coverage': round(required / gross * 100, 2) if gross else 0,
        'reconciliation': {'gl': gl_receivable, 'aged': gross - advance, 'difference': gl_receivable - (gross - advance)},
        'source': 'UPLOAD' if use_upload else 'GL', 'upload': upload,
        'customers': sorted(by_cust.values(), key=lambda r: -r['gross']), 'runs': runs,
        'ready': bool(cfg['receivable_account_ids'] and cfg['allowance_account_id'] and cfg['expense_account_id']),
    }


def run_ecl(conn, company_id, user, as_of, submit=True, ip=None, source='auto'):
    d = ecl(conn, company_id, as_of, source)
    if not d['ready']:
        raise AccountingError("Lengkapi dulu pengaturan akun PSAK 71 (piutang, cadangan kerugian, beban).")
    adj = d['adjustment']
    if adj == 0:
        raise AccountingError("Cadangan kerugian sudah sesuai, tidak ada penyesuaian.", status=409)
    cfg = d['config']
    a, e = cfg['allowance_account_id'], cfg['expense_account_id']
    amt = abs(adj) / 100
    lines = ([{'account_id': e, 'debit': amt, 'description': 'Beban kerugian kredit ekspektasian (PSAK 71)'},
              {'account_id': a, 'credit': amt, 'description': 'Cadangan kerugian penurunan nilai piutang'}] if adj > 0 else
             [{'account_id': a, 'debit': amt, 'description': 'Pemulihan cadangan kerugian penurunan nilai'},
              {'account_id': e, 'credit': amt, 'description': 'Pemulihan kerugian kredit ekspektasian (PSAK 71)'}])
    jid = _journal(conn, company_id, user, ip, as_of, 'AJ', f"ECL-{as_of}",
                   f"PSAK 71 - {'pembentukan' if adj > 0 else 'pemulihan'} cadangan kerugian kredit ekspektasian per {as_of}"
                   f"{' (data AR dari Excel: ' + (d['upload']['filename'] or '') + ')' if d['source'] == 'UPLOAD' else ''}",
                   lines, submit)
    conn.execute("INSERT INTO ecl_runs(company_id, as_of, gross, required, existing, adjustment, detail, journal_id, created_by) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (company_id, as_of, d['gross'], d['required'], d['existing'], adj,
                                                 json.dumps(d['matrix']), jid, user['id']))
    audit(conn, user['id'], company_id, 'ECL_RUN', 'journal', jid, {'as_of': as_of, 'adjustment': adj}, ip)
    return jid


# =================================================================== PSAK 73

def lease_schedule(l):
    """Monthly schedule from the commencement month. Liability accrues interest monthly at the effective rate;
    payments in advance fall at the start of their month, in arrears at the end."""
    n, f, pay = l['term_months'], l['frequency'], l['payment']
    r = (1 + l['rate'] / 100) ** (1 / 12) - 1
    times = [k * f for k in range(n // f)] if l['timing'] == 'ADVANCE' else [(k + 1) * f for k in range(n // f)]
    pv = round(sum(pay / (1 + r) ** t for t in times))
    rou = pv + (l.get('idc') or 0)
    start = ym(l['start_date'])
    out, bal = [], pv
    for m in range(n):
        opening = bal
        paid = 0
        if l['timing'] == 'ADVANCE' and m % f == 0:
            paid += pay
            bal -= pay
        interest = round(bal * r)
        bal += interest
        if l['timing'] == 'ARREARS' and (m + 1) % f == 0:
            paid += pay
            bal -= pay
        if m == n - 1 and bal:   # rounding: the last month closes the liability exactly
            interest -= bal
            bal = 0
        dep = round(rou * (m + 1) / n) - round(rou * m / n)
        out.append({'ym': ym_add(start, m), 'opening': opening, 'payment': paid, 'interest': interest, 'closing': bal,
                    'depreciation': dep, 'rou_nbv': rou - round(rou * (m + 1) / n)})
    return {'pv': pv, 'rou': rou, 'monthly_rate': r, 'months': out}


def _lease_rows(conn, company_id, lease_id=None):
    sql = ("SELECT l.*, ra.code rou_code, ra.name rou_name, la.code liab_code, la.name liab_name FROM leases l "
           "JOIN accounts ra ON ra.id=l.rou_account_id JOIN accounts la ON la.id=l.liability_account_id WHERE l.company_id=?")
    par = [company_id]
    if lease_id:
        sql += " AND l.id=?"
        par.append(lease_id)
    return rows(conn.execute(sql + " ORDER BY l.code", par))


def _lease_booked(conn, lease_id):
    return {r['ym']: r for r in rows(conn.execute(
        f"SELECT e.ym, e.interest, e.depreciation, e.payment, j.status FROM lease_entries e JOIN journals j ON j.id=e.journal_id "
        f"WHERE e.lease_id=? AND {_valid_sql('j')}", (lease_id,)))}


def _at(sched, target_ym, key, before):
    """Value of a schedule column at the end of target_ym (before = value before the first month)."""
    last = None
    for m in sched['months']:
        if m['ym'] <= target_ym:
            last = m
    return last[key] if last else before


def lease_register(conn, company_id, as_of):
    t = ym(as_of)
    t12 = ym_add(t, 12)
    gl_ym = _go_live_ym(conn, company_id)
    out = []
    for l in _lease_rows(conn, company_id):
        s = lease_schedule(l)
        booked = _lease_booked(conn, l['id'])
        liab = _at(s, t, 'closing', s['pv'])
        liab12 = _at(s, t12, 'closing', s['pv'])
        end = s['months'][-1]['ym']
        due = [m['ym'] for m in s['months'] if gl_ym <= m['ym'] <= t and m['ym'] not in booked]
        out.append({k: l[k] for k in ('id', 'code', 'name', 'lessor', 'start_date', 'term_months', 'payment', 'frequency',
                                      'timing', 'rate', 'rou_code', 'liab_code', 'recog_journal_id')} | {
            'end_ym': end, 'pv': s['pv'], 'rou': s['rou'], 'liability': liab, 'current': liab - liab12,
            'non_current': liab12, 'rou_nbv': _at(s, t, 'rou_nbv', s['rou']),
            'status': 'ENDED' if t > end else ('NOT_STARTED' if t < s['months'][0]['ym'] else 'ACTIVE'),
            'booked_through': max(booked) if booked else None, 'unbooked_months': len(due)})
    return out


def lease_detail(conn, company_id, lease_id):
    ls = _lease_rows(conn, company_id, lease_id)
    if not ls:
        raise AccountingError("Sewa tidak ditemukan.", status=404)
    s = lease_schedule(ls[0])
    booked = _lease_booked(conn, lease_id)
    for m in s['months']:
        m['booked'] = m['ym'] in booked
    return {'lease': ls[0], 'schedule': s}


def lease_payload(conn, company_id, body):
    g = body.get
    try:
        term, freq, rate = int(g('term_months') or 0), int(g('frequency') or 1), float(g('rate') or 0)
    except (TypeError, ValueError):
        raise AccountingError("Jangka waktu, frekuensi dan suku bunga harus angka.")
    if term < 1 or freq not in (1, 3, 6, 12) or term % freq:
        raise AccountingError("Jangka waktu (bulan) harus kelipatan frekuensi pembayaran.")
    if not 0 <= rate <= 100:
        raise AccountingError("Suku bunga pinjaman inkremental (IBR) 0–100% per tahun.")
    timing = g('timing') or 'ADVANCE'
    if timing not in ('ADVANCE', 'ARREARS'):
        raise AccountingError("Waktu pembayaran tidak valid.")
    if not (g('code') or '').strip() or not (g('name') or '').strip():
        raise AccountingError("Kode dan nama sewa wajib diisi.")
    return {
        'code': g('code').strip(), 'name': g('name').strip(), 'lessor': (g('lessor') or '').strip() or None,
        'start_date': parse_date(g('start_date')).isoformat(), 'term_months': term, 'frequency': freq, 'timing': timing,
        'rate': rate, 'payment': _money(body, 'payment', 'Pembayaran sewa'), 'idc': _money(body, 'idc', 'Biaya langsung awal', True),
        'rou_account_id': _acct(conn, company_id, g('rou_account_id'), 'Akun aset hak guna', ('ASSET',)),
        'accum_account_id': _acct(conn, company_id, g('accum_account_id'), 'Akun akumulasi penyusutan', ('ASSET',), False),
        'depr_account_id': _acct(conn, company_id, g('depr_account_id'), 'Akun beban penyusutan', ('COGS', 'OPEX')),
        'liability_account_id': _acct(conn, company_id, g('liability_account_id'), 'Akun liabilitas sewa', ('LIABILITY',)),
        'interest_account_id': _acct(conn, company_id, g('interest_account_id'), 'Akun beban bunga',
                                     ('OTHER_EXPENSE', 'OPEX', 'COGS')),
        'payment_account_id': _acct(conn, company_id, g('payment_account_id'), 'Akun pembayaran', ('ASSET', 'LIABILITY'), False),
        'branch_id': int(g('branch_id')) if g('branch_id') else None,
        'cost_center_id': int(g('cost_center_id')) if g('cost_center_id') else None,
        'notes': (g('notes') or '').strip() or None,
    }


def create_lease(conn, company_id, user, body, ip=None):
    p = lease_payload(conn, company_id, body)
    if conn.execute("SELECT 1 FROM leases WHERE company_id=? AND code=?", (company_id, p['code'])).fetchone():
        raise AccountingError(f"Kode sewa {p['code']} sudah dipakai.", status=409)
    if p['idc'] and not body.get('idc_account_id') and body.get('recognize'):
        raise AccountingError("Pilih akun sumber biaya langsung awal (kas/bank/utang).")
    cols = list(p)
    cur = conn.execute(f"INSERT INTO leases(company_id, {','.join(cols)}, created_by) VALUES (?, {','.join('?' * len(cols))}, ?)",
                       [company_id] + [p[c] for c in cols] + [user['id']])
    lid = cur.lastrowid
    s = lease_schedule(p)
    go_live = conn.execute("SELECT go_live_date FROM companies WHERE id=?", (company_id,)).fetchone()[0]
    if body.get('recognize') and p['start_date'] >= go_live:
        lines = [{'account_id': p['rou_account_id'], 'debit': s['rou'] / 100, 'description': 'Aset hak guna'},
                 {'account_id': p['liability_account_id'], 'credit': s['pv'] / 100, 'description': 'Liabilitas sewa (nilai kini)'}]
        if p['idc']:
            lines.append({'account_id': _acct(conn, company_id, body.get('idc_account_id'), 'Akun biaya langsung awal'),
                          'credit': p['idc'] / 100, 'description': 'Biaya langsung awal'})
        jid = _journal(conn, company_id, user, ip, p['start_date'], 'GJ', f"LEASE-{p['code']}",
                       f"PSAK 73 - pengakuan awal sewa {p['code']} {p['name']}", lines, bool(body.get('submit', True)))
        conn.execute("UPDATE leases SET recog_journal_id=? WHERE id=?", (jid, lid))
    audit(conn, user['id'], company_id, 'LEASE_CREATE', 'lease', lid, {'code': p['code'], 'pv': s['pv']}, ip)
    return {'id': lid, 'pv': s['pv'], 'rou': s['rou']}


def delete_lease(conn, company_id, user, lease_id, ip=None):
    l = one(conn.execute("SELECT * FROM leases WHERE id=? AND company_id=?", (lease_id, company_id)))
    if not l:
        raise AccountingError("Sewa tidak ditemukan.", status=404)
    if _lease_booked(conn, lease_id) or (l['recog_journal_id'] and conn.execute(
            f"SELECT 1 FROM journals j WHERE j.id=? AND {_valid_sql('j')}", (l['recog_journal_id'],)).fetchone()):
        raise AccountingError("Sewa ini sudah punya jurnal. Void / reverse jurnalnya dulu.", status=409)
    conn.execute("DELETE FROM lease_entries WHERE lease_id=?", (lease_id,))
    conn.execute("DELETE FROM leases WHERE id=?", (lease_id,))
    audit(conn, user['id'], company_id, 'LEASE_DELETE', 'lease', lease_id, {'code': l['code']}, ip)


def _lease_due(conn, company_id, target):
    gl_ym = _go_live_ym(conn, company_id)
    out = []
    for l in _lease_rows(conn, company_id):
        s = lease_schedule(l)
        booked = _lease_booked(conn, l['id'])
        for m in s['months']:
            if gl_ym <= m['ym'] <= target and m['ym'] not in booked:
                out.append({'lease': l, 'm': m})
    return out


def lease_run_preview(conn, company_id, year, month):
    target = f"{year:04d}-{month:02d}"
    due = _lease_due(conn, company_id, target)
    items = [{'code': d['lease']['code'], 'name': d['lease']['name'], 'ym': d['m']['ym'], 'interest': d['m']['interest'],
              'depreciation': d['m']['depreciation'],
              'payment': d['m']['payment'] if d['lease']['payment_account_id'] else 0} for d in due]
    return {'year': year, 'month': month, 'date': month_end(year, month).isoformat(), 'items': items,
            'totals': {k: sum(i[k] for i in items) for k in ('interest', 'depreciation', 'payment')}}


def run_leases(conn, company_id, user, year, month, submit=True, ip=None):
    if not (1 <= month <= 12 and 2000 <= year <= 2100):
        raise AccountingError("Periode tidak valid.")
    target = f"{year:04d}-{month:02d}"
    due = _lease_due(conn, company_id, target)
    if not due:
        raise AccountingError("Tidak ada bunga / penyusutan sewa yang perlu dijurnal sampai periode ini.", status=409)
    agg = {}

    def add(aid, side, amt, desc, cc=None):
        if amt:
            k = (aid, side, cc, desc)
            agg[k] = agg.get(k, 0) + amt
    for d in due:
        l, m = d['lease'], d['m']
        add(l['interest_account_id'], 'debit', m['interest'], 'Beban bunga sewa', l['cost_center_id'])
        add(l['liability_account_id'], 'credit', m['interest'], 'Bunga liabilitas sewa')
        add(l['depr_account_id'], 'debit', m['depreciation'], 'Penyusutan aset hak guna', l['cost_center_id'])
        add(l['accum_account_id'] or l['rou_account_id'], 'credit', m['depreciation'], 'Akumulasi penyusutan aset hak guna')
        if l['payment_account_id'] and m['payment']:
            add(l['liability_account_id'], 'debit', m['payment'], 'Pembayaran sewa')
            add(l['payment_account_id'], 'credit', m['payment'], 'Pembayaran sewa')
    lines = [{'account_id': k[0], k[1]: v / 100, 'cost_center_id': k[2], 'description': k[3]}
             for k, v in sorted(agg.items(), key=lambda x: (x[0][1] != 'debit', x[0][0]))]
    jid = _journal(conn, company_id, user, ip, month_end(year, month).isoformat(), 'GJ', f"LEASE-{target}",
                   f"PSAK 73 - bunga, penyusutan dan pembayaran sewa s.d. {target} ({len({d['lease']['id'] for d in due})} sewa)",
                   lines, submit)
    for d in due:
        l, m = d['lease'], d['m']
        conn.execute("INSERT INTO lease_entries(lease_id, journal_id, ym, interest, depreciation, payment) VALUES (?,?,?,?,?,?)",
                     (l['id'], jid, m['ym'], m['interest'], m['depreciation'], m['payment'] if l['payment_account_id'] else 0))
    audit(conn, user['id'], company_id, 'LEASE_RUN', 'journal', jid, {'period': target, 'months': len(due)}, ip)
    return jid


# ====================================================== Investments (PSAK 227 / 228)

RELATIONS = {'SUBSIDIARY': 'Entitas Anak', 'ASSOCIATE': 'Entitas Asosiasi', 'JV': 'Ventura Bersama'}
METHODS = {'COST': 'Metode biaya (PSAK 227)', 'EQUITY': 'Metode ekuitas (PSAK 228)'}


def _inv_rows(conn, company_id, inv_id=None):
    sql = ("SELECT i.*, a.code account_code, a.name account_name, c.code investee_code FROM investments i "
           "JOIN accounts a ON a.id=i.investment_account_id LEFT JOIN companies c ON c.id=i.investee_company_id "
           "WHERE i.company_id=?")
    par = [company_id]
    if inv_id:
        sql += " AND i.id=?"
        par.append(inv_id)
    return rows(conn.execute(sql + " ORDER BY i.code", par))


def _inv_moves(conn, inv_id):
    return rows(conn.execute(
        f"SELECT m.*, j.number, j.status FROM investment_moves m JOIN journals j ON j.id=m.journal_id "
        f"WHERE m.investment_id=? AND {_valid_sql('j')} ORDER BY m.date, m.id", (inv_id,)))


def investments(conn, company_id, as_of):
    out, by_acct = [], {}
    for i in _inv_rows(conn, company_id):
        if i['acquisition_date'] > as_of:
            continue
        mv = [m for m in _inv_moves(conn, i['id']) if m['date'] <= as_of]
        s = lambda k: sum(m['amount'] for m in mv if m['kind'] == k)
        carrying = i['cost'] + sum(m['amount'] for m in mv)
        posted = i['cost'] + sum(m['amount'] for m in mv if m['status'] == 'POSTED')
        out.append({**{k: i[k] for k in ('id', 'code', 'investee_name', 'investee_company_id', 'investee_code', 'relation',
                                         'method', 'ownership', 'acquisition_date', 'cost', 'account_code', 'account_name',
                                         'notes')},
                    'share_profit': s('PROFIT'), 'dividends': -s('DIVIDEND'), 'impairment': -s('IMPAIRMENT'),
                    'carrying': carrying, 'pending': carrying - posted,
                    'last_profit_to': max((m['period_to'] for m in mv if m['kind'] == 'PROFIT' and m['period_to']), default=None)})
        by_acct.setdefault(i['investment_account_id'], [i['account_code'], i['account_name'], 0])[2] += posted
    recon = []
    for aid, (code, name, reg) in by_acct.items():
        gl = _gl(conn, company_id, [aid], as_of)
        recon.append({'code': code, 'name': name, 'gl': gl, 'register': reg, 'difference': gl - reg})
    return {'as_of': as_of, 'investments': out, 'reconciliation': recon, 'relations': RELATIONS, 'methods': METHODS,
            'ok': all(r['difference'] == 0 for r in recon)}


def investment_detail(conn, company_id, inv_id):
    i = _inv_rows(conn, company_id, inv_id)
    if not i:
        raise AccountingError("Investasi tidak ditemukan.", status=404)
    return {'investment': i[0], 'moves': _inv_moves(conn, inv_id)}


def create_investment(conn, company_id, user, body, ip=None):
    g = body.get
    rel, method = g('relation'), g('method')
    if rel not in RELATIONS or method not in METHODS:
        raise AccountingError("Pilih jenis hubungan dan metode pencatatan.")
    if rel in ('ASSOCIATE', 'JV') and method != 'EQUITY':
        raise AccountingError("Investasi pada entitas asosiasi / ventura bersama dicatat dengan metode ekuitas (PSAK 228).")
    try:
        own = float(g('ownership') or 0)
    except (TypeError, ValueError):
        raise AccountingError("Persentase kepemilikan harus angka.")
    if not 0 < own <= 100:
        raise AccountingError("Persentase kepemilikan 0–100%.")
    if rel == 'SUBSIDIARY' and own <= 50 and not g('control_note'):
        pass   # control can exist below 50% (PSAK 110); no block, the UI shows a hint
    code, name = (g('code') or '').strip(), (g('investee_name') or '').strip()
    if not code or not name:
        raise AccountingError("Kode dan nama investee wajib diisi.")
    if conn.execute("SELECT 1 FROM investments WHERE company_id=? AND code=?", (company_id, code)).fetchone():
        raise AccountingError(f"Kode investasi {code} sudah dipakai.", status=409)
    investee = int(g('investee_company_id')) if g('investee_company_id') else None
    if investee == company_id:
        raise AccountingError("Perusahaan tidak bisa berinvestasi pada dirinya sendiri.")
    p = {'code': code, 'investee_name': name, 'investee_company_id': investee, 'relation': rel, 'method': method,
         'ownership': own, 'acquisition_date': parse_date(g('acquisition_date')).isoformat(),
         'cost': _money(body, 'cost', 'Biaya perolehan'),
         'investment_account_id': _acct(conn, company_id, g('investment_account_id'), 'Akun investasi', ('ASSET',)),
         'income_account_id': _acct(conn, company_id, g('income_account_id'), 'Akun bagian laba / dividen',
                                    ('OTHER_INCOME', 'REVENUE'), False),
         'notes': (g('notes') or '').strip() or None}
    cols = list(p)
    iid = conn.execute(f"INSERT INTO investments(company_id, {','.join(cols)}, created_by) VALUES (?, {','.join('?' * len(cols))}, ?)",
                       [company_id] + [p[c] for c in cols] + [user['id']]).lastrowid
    if g('recognize'):
        src = _acct(conn, company_id, g('source_account_id'), 'Akun sumber pembayaran')
        jid = _journal(conn, company_id, user, ip, p['acquisition_date'], 'GJ', f"INV-{code}",
                       f"Perolehan investasi pada {RELATIONS[rel].lower()} {name} ({own:g}%)",
                       [{'account_id': p['investment_account_id'], 'debit': p['cost'] / 100, 'description': f"Investasi {name}"},
                        {'account_id': src, 'credit': p['cost'] / 100, 'description': f"Pembayaran investasi {name}"}],
                       bool(g('submit', True)))
        conn.execute("UPDATE investments SET acq_journal_id=? WHERE id=?", (jid, iid))
    audit(conn, user['id'], company_id, 'INVESTMENT_CREATE', 'investment', iid, {'code': code, 'cost': p['cost']}, ip)
    return {'id': iid}


def investee_profit(conn, company_id, inv_id, date_from, date_to):
    i = _inv_rows(conn, company_id, inv_id)
    if not i:
        raise AccountingError("Investasi tidak ditemukan.", status=404)
    i = i[0]
    out = {'investee_company_id': i['investee_company_id'], 'profit': None}
    if i['investee_company_id']:
        b = Book(conn, [i['investee_company_id']])
        out['profit'] = reports.profit(b, date_from, date_to)
    out['share'] = round(out['profit'] * i['ownership'] / 100) if out['profit'] is not None else None
    return out


def investment_move(conn, company_id, user, inv_id, body, ip=None):
    i = _inv_rows(conn, company_id, inv_id)
    if not i:
        raise AccountingError("Investasi tidak ditemukan.", status=404)
    i = i[0]
    kind = body.get('kind')
    date = parse_date(body.get('date')).isoformat()
    if date < i['acquisition_date']:
        raise AccountingError("Tanggal transaksi sebelum tanggal perolehan investasi.")
    inv_acct, name = i['investment_account_id'], i['investee_name']
    submit = bool(body.get('submit', True))
    if kind == 'PROFIT':
        if i['method'] != 'EQUITY':
            raise AccountingError("Bagian laba hanya dicatat untuk metode ekuitas. Metode biaya mengakui dividen saja.")
        pf, pt = parse_date(body.get('period_from')).isoformat(), parse_date(body.get('period_to')).isoformat()
        if pf > pt:
            raise AccountingError("Periode laba tidak valid.")
        if i['investee_company_id'] and not body.get('manual'):
            prof = reports.profit(Book(conn, [i['investee_company_id']]), pf, pt)
        else:
            try:
                prof = to_minor(body.get('investee_profit'))
            except Exception:
                raise AccountingError("Laba (rugi) investee tidak valid.")
        share = round(prof * i['ownership'] / 100)
        if not share:
            raise AccountingError("Bagian laba nihil, tidak ada yang dijurnal.", status=409)
        inc = i['income_account_id'] or _acct(conn, company_id, body.get('income_account_id'), 'Akun bagian laba entitas asosiasi')
        amt = abs(share) / 100
        lines = ([{'account_id': inv_acct, 'debit': amt}, {'account_id': inc, 'credit': amt}] if share > 0 else
                 [{'account_id': inc, 'debit': amt}, {'account_id': inv_acct, 'credit': amt}])
        desc = f"Bagian {'laba' if share > 0 else 'rugi'} {name} {i['ownership']:g}% periode {pf} s.d. {pt}"
        move = {'amount': share, 'investee_profit': prof, 'period_from': pf, 'period_to': pt}
    elif kind == 'DIVIDEND':
        amt_m = _money(body, 'amount', 'Jumlah dividen')
        dest = _acct(conn, company_id, body.get('account_id'), 'Akun penerimaan dividen (kas/bank/piutang dividen)', ('ASSET',))
        if i['method'] == 'EQUITY':
            cr, eff = inv_acct, -amt_m    # equity method: dividends reduce the carrying amount
        else:
            cr = i['income_account_id'] or _acct(conn, company_id, body.get('income_account_id'), 'Akun pendapatan dividen')
            eff = 0                       # cost method: dividend income, carrying amount unchanged
        lines = [{'account_id': dest, 'debit': amt_m / 100}, {'account_id': cr, 'credit': amt_m / 100}]
        desc = f"Dividen dari {name}"
        move = {'amount': eff}
    elif kind == 'IMPAIRMENT':
        amt_m = _money(body, 'amount', 'Jumlah penurunan nilai')
        exp = _acct(conn, company_id, body.get('account_id'), 'Akun beban penurunan nilai', ('OPEX', 'OTHER_EXPENSE', 'OTHER_INCOME'))
        lines = [{'account_id': exp, 'debit': amt_m / 100}, {'account_id': inv_acct, 'credit': amt_m / 100}]
        desc = f"Penurunan nilai investasi {name}"
        move = {'amount': -amt_m}
    else:
        raise AccountingError("Jenis transaksi investasi tidak valid.")
    desc = (body.get('description') or '').strip() or desc
    jid = _journal(conn, company_id, user, ip, date, 'GJ', f"INV-{i['code']}", desc, lines, submit)
    conn.execute("INSERT INTO investment_moves(investment_id, date, kind, amount, investee_profit, period_from, period_to, "
                 "description, journal_id, created_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (inv_id, date, kind, move['amount'], move.get('investee_profit'), move.get('period_from'),
                  move.get('period_to'), desc, jid, user['id']))
    audit(conn, user['id'], company_id, f'INVESTMENT_{kind}', 'investment', inv_id, {'journal_id': jid, **move}, ip)
    return {'journal_id': jid, **move}

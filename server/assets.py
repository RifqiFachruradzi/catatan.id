"""Fixed asset register (PSAK 216) with commercial and fiscal depreciation.

The register holds the asset master; money only moves through journals:
  * acquisition: the purchase journal (optionally generated from here),
  * depreciation: one FA journal per monthly run, with the per-asset split
    kept in depreciation_entries,
  * disposal: one FA journal that books depreciation up to the disposal
    month, derecognises cost and accumulated depreciation and recognises the
    gain or loss.
A run or disposal counts only while its journal is DRAFT, SUBMITTED or
POSTED and has not been reversed; reports use POSTED journals only.

Depreciation is cumulative ("catch-up"): a run books, per asset, the
scheduled depreciation up to that month minus what is already booked, so a
skipped month is never lost and nothing is booked twice. Migrated assets are
depreciated prospectively from their book value at go-live over the
remaining life."""
import datetime as dt

from db import rows, one
from ledger import AccountingError, Book, create_journal, submit_journal, audit, parse_date, month_end, to_minor

# Indonesian tax depreciation groups (UU PPh Pasal 11 as amended by UU HPP; PMK 72 Tahun 2023)
FISCAL_GROUPS = {
    'K1': {'label': 'Kelompok 1 (4 tahun)', 'months': 48, 'methods': ('SL', 'DDB')},
    'K2': {'label': 'Kelompok 2 (8 tahun)', 'months': 96, 'methods': ('SL', 'DDB')},
    'K3': {'label': 'Kelompok 3 (16 tahun)', 'months': 192, 'methods': ('SL', 'DDB')},
    'K4': {'label': 'Kelompok 4 (20 tahun)', 'months': 240, 'methods': ('SL', 'DDB')},
    'BP': {'label': 'Bangunan permanen (20 tahun)', 'months': 240, 'methods': ('SL',)},
    'BTP': {'label': 'Bangunan tidak permanen (10 tahun)', 'months': 120, 'methods': ('SL',)},
    'NONE': {'label': 'Tidak disusutkan (tanah)', 'months': 0, 'methods': ('SL',)},
}
METHODS = {'SL': 'Straight-line', 'DDB': 'Declining balance (double rate)', 'NONE': 'Not depreciated'}


# ------------------------------------------------------------------ helpers

def ym(date_str):
    return date_str[:7]


def ym_add(s, n):
    y, m = int(s[:4]), int(s[5:7])
    t = y * 12 + (m - 1) + n
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def ym_diff(a, b):
    """Months from a to b (b - a)."""
    return (int(b[:4]) * 12 + int(b[5:7])) - (int(a[:4]) * 12 + int(a[5:7]))


def schedule(cost, residual, life, method, first_ym, opening_accum=0, go_live_ym=None, calendar=False):
    """Monthly depreciation {YYYY-MM: amount} over the remaining life.
    Migrated assets (first_ym before go-live) start at go-live with the book
    value left after `opening_accum`. With `calendar`, declining balance is
    computed per calendar (tax) year as UU PPh Pasal 11 requires: rate x book
    value at the start of the tax year, pro rata in the first year, and the
    remaining book value written off in the year the useful life ends."""
    if method == 'NONE' or life <= 0:
        return {}
    start, used = first_ym, 0
    if go_live_ym and first_ym < go_live_ym:
        used = ym_diff(first_ym, go_live_ym)
        start = go_live_ym
    remaining = life - used
    base = cost - residual - opening_accum
    if remaining <= 0 or base <= 0:
        return {}
    out = {}
    if method == 'SL':
        prev = 0
        for n in range(1, remaining + 1):
            cum = round(base * n / remaining)
            out[ym_add(start, n - 1)] = cum - prev
            prev = cum
        return out
    rate = 24 / life  # 2 x straight-line annual rate (life in months)
    if calendar:
        months = [ym_add(start, k) for k in range(remaining)]
        nbv = cost - opening_accum
        groups = {}
        for mth in months:
            groups.setdefault(mth[:4], []).append(mth)
        for i, (yr, grp) in enumerate(sorted(groups.items())):
            last = i == len(groups) - 1
            amt = nbv - residual if last else min(round(nbv * rate * len(grp) / 12), nbv - residual)
            prev = 0
            for k, mth in enumerate(grp, 1):
                cum = round(amt * k / len(grp))
                out[mth] = cum - prev
                prev = cum
            nbv -= amt
        return {k: v for k, v in out.items() if v}
    # double-declining balance on book value at the start of each asset year;
    # the last (partial) year writes the remaining amount down to residual
    nbv = cost - opening_accum
    n = 0
    while n < remaining:
        left = remaining - n
        block = min(12, left)
        if left <= 12:
            year_amt = nbv - residual
        else:
            year_amt = min(round(nbv * rate), nbv - residual)
        prev = 0
        for k in range(1, block + 1):
            cum = round(year_amt * k / block) if left <= 12 else round(year_amt * k / 12)
            out[ym_add(start, n + k - 1)] = cum - prev
            prev = cum
        nbv -= prev
        n += block
        if nbv <= residual:
            break
    return {k: v for k, v in out.items() if v}


def _go_live_ym(conn, company_id):
    return ym(conn.execute("SELECT go_live_date FROM companies WHERE id=?", (company_id,)).fetchone()[0])


def _valid_sql(alias='j'):
    return (f"{alias}.status IN ('DRAFT','SUBMITTED','POSTED') AND NOT EXISTS "
            f"(SELECT 1 FROM journals r WHERE r.reversal_of={alias}.id AND r.status<>'VOID')")


def commercial_schedule(a, go_live_ym):
    return schedule(a['cost'], a['residual'], a['useful_life_months'], a['method'], a['depr_start'],
                    a['opening_accum'], go_live_ym)


def fiscal_schedule(a, go_live_ym):
    g = FISCAL_GROUPS.get(a['fiscal_group'], FISCAL_GROUPS['K1'])
    if not g['months']:
        return {}
    method = a['fiscal_method'] if a['fiscal_method'] in g['methods'] else 'SL'
    # fiscal depreciation starts in the month the cost is incurred (Pasal 11 ayat 3)
    return schedule(a['cost'], 0, g['months'], method, ym(a['acquisition_date']), a['fiscal_opening_accum'], go_live_ym,
                    calendar=True)


def _load(conn, company_id, asset_id=None):
    sql = ("SELECT f.*, aa.code asset_account_code, aa.name asset_account_name, ac.code accum_account_code, "
           "ae.code expense_account_code, b.name branch_name, c.code cost_center_code, "
           "dj.status disposal_status, dj.number disposal_number, dj.date disposal_journal_date, "
           f"CASE WHEN f.disposal_journal_id IS NOT NULL AND {_valid_sql('dj')} THEN 1 ELSE 0 END disposal_valid, "
           "qj.status acquisition_status, qj.number acquisition_number "
           "FROM fixed_assets f JOIN accounts aa ON aa.id=f.asset_account_id LEFT JOIN accounts ac ON ac.id=f.accum_account_id "
           "LEFT JOIN accounts ae ON ae.id=f.expense_account_id LEFT JOIN branches b ON b.id=f.branch_id "
           "LEFT JOIN cost_centers c ON c.id=f.cost_center_id LEFT JOIN journals dj ON dj.id=f.disposal_journal_id "
           "LEFT JOIN journals qj ON qj.id=f.acquisition_journal_id WHERE f.company_id=?")
    params = [company_id]
    if asset_id:
        sql += " AND f.id=?"
        params.append(asset_id)
    return rows(conn.execute(sql + " ORDER BY f.code", params))


def _entries(conn, company_id, asset_ids=None, posted_only=False, as_of=None):
    """{asset_id: [(year, month, amount, journal_id, status, kind)]} for valid journals."""
    sql = (f"SELECT e.asset_id, e.year, e.month, e.amount, e.kind, j.id jid, j.status, j.date, j.number "
           f"FROM depreciation_entries e JOIN journals j ON j.id=e.journal_id "
           f"JOIN fixed_assets f ON f.id=e.asset_id WHERE f.company_id=? AND {_valid_sql('j')}")
    params = [company_id]
    if posted_only:
        sql += " AND j.status='POSTED'"
    if as_of:
        sql += " AND j.date<=?"
        params.append(as_of)
    out = {}
    for r in conn.execute(sql, params):
        out.setdefault(r['asset_id'], []).append(dict(r))
    return out


def _cum(sched, through_ym):
    return sum(v for k, v in sched.items() if k <= through_ym)


# ------------------------------------------------------------------ register

def register(conn, company_id, as_of):
    """Register as at `as_of` with POSTED-basis accumulated depreciation and
    book value, plus pending (unposted) depreciation."""
    gl_ym = _go_live_ym(conn, company_id)
    assets = _load(conn, company_id)
    posted = _entries(conn, company_id, posted_only=True, as_of=as_of)
    allv = _entries(conn, company_id)
    out = []
    for a in assets:
        acc_posted = a['opening_accum'] + sum(e['amount'] for e in posted.get(a['id'], []))
        booked = sum(e['amount'] for e in allv.get(a['id'], []))
        pending = booked - sum(e['amount'] for e in posted.get(a['id'], []))
        sched = commercial_schedule(a, gl_ym)
        disposed = bool(a['disposal_valid']) and a['disposal_status'] == 'POSTED' and a['disposal_journal_date'] <= as_of
        status = 'DISPOSED' if disposed else ('DISPOSAL_PENDING' if a['disposal_valid'] else
                                              ('ACTIVE' if a['acquisition_date'] <= as_of else 'NOT_YET_ACQUIRED'))
        months_total = a['useful_life_months']
        months_used = max(0, min(months_total, ym_diff(a['depr_start'], ym(as_of)) + 1)) if a['method'] != 'NONE' else 0
        out.append({**a, 'accum': acc_posted, 'nbv': a['cost'] - acc_posted, 'pending_depr': pending,
                    'booked_since_go_live': booked, 'status': status,
                    'scheduled_to_date': _cum(sched, ym(as_of)), 'remaining_life': max(0, months_total - months_used),
                    'monthly': sched.get(ym(as_of)) or (sched.get(ym_add(ym(as_of), 1)) or 0),
                    'fiscal_group_label': FISCAL_GROUPS.get(a['fiscal_group'], {}).get('label', a['fiscal_group'])})
    return out


def asset_detail(conn, company_id, asset_id, as_of):
    lst = [a for a in register(conn, company_id, as_of) if a['id'] == asset_id]
    if not lst:
        raise AccountingError("Asset not found.", status=404)
    a = lst[0]
    gl_ym = _go_live_ym(conn, company_id)
    com, fis = commercial_schedule(a, gl_ym), fiscal_schedule(a, gl_ym)
    months = sorted(set(com) | set(fis))
    nbv, fnbv, sched = a['cost'] - a['opening_accum'], a['cost'] - a['fiscal_opening_accum'], []
    for mth in months:
        nbv -= com.get(mth, 0)
        fnbv -= fis.get(mth, 0)
        sched.append({'ym': mth, 'commercial': com.get(mth, 0), 'nbv': nbv, 'fiscal': fis.get(mth, 0), 'fiscal_nbv': fnbv})
    a['schedule'] = sched
    a['entries'] = sorted(_entries(conn, company_id).get(asset_id, []), key=lambda e: (e['year'], e['month']))
    a['history'] = rows(conn.execute(
        "SELECT a.ts, a.action, a.details, u.full_name user FROM audit_log a LEFT JOIN users u ON u.id=a.user_id "
        "WHERE a.entity='asset' AND a.entity_id=? AND a.company_id=? ORDER BY a.id", (str(asset_id), company_id)))
    return a


def _check_account(conn, company_id, aid, types=None, cats=None, label=''):
    a = one(conn.execute("SELECT * FROM accounts WHERE id=? AND company_id=?", (aid, company_id)))
    if not a or a['is_header'] or not a['is_active']:
        raise AccountingError(f"{label}: choose an active postable account.")
    if types and a['account_type'] not in types:
        raise AccountingError(f"{label}: account {a['code']} must be of type {' / '.join(types)}.")
    if cats and a['category'] not in cats:
        raise AccountingError(f"{label}: account {a['code']} must be an expense account.")
    return a


def asset_payload(conn, company_id, body, existing=None):
    def g(k, default=None):
        return body.get(k) if k in body else (existing[k] if existing else default)
    code = (g('code') or '').strip().upper()
    name = (g('name') or '').strip()
    if not code or len(code) > 30:
        raise AccountingError("Asset code is required (max 30 characters).")
    if not name:
        raise AccountingError("Asset name is required.")
    method = (g('method') or 'SL').upper()
    if method not in METHODS:
        raise AccountingError("Method must be SL, DDB or NONE.")
    _check_account(conn, company_id, g('asset_account_id'), ('FIXED_ASSET',), label='Asset account')
    if method != 'NONE':
        _check_account(conn, company_id, g('accum_account_id'), ('ACCUM_DEPRECIATION',), label='Accumulated depreciation account')
        _check_account(conn, company_id, g('expense_account_id'), cats=('OPEX', 'COGS'), label='Depreciation expense account')
    acq = parse_date(g('acquisition_date')).isoformat()
    start = (g('depr_start') or ym(acq))[:7]
    try:
        parse_date(start + '-01')
    except AccountingError:
        raise AccountingError("Depreciation start must be a month (YYYY-MM).")
    if start < ym(acq):
        raise AccountingError("Depreciation cannot start before the acquisition month.")
    cost = to_minor(body['cost']) if 'cost' in body else existing['cost']
    residual = to_minor(body['residual']) if 'residual' in body else (existing['residual'] if existing else 0)
    life = int(g('useful_life_months', 0) or 0)
    if cost <= 0:
        raise AccountingError("Cost must be positive.")
    if residual < 0 or residual >= cost:
        raise AccountingError("Residual value must be at least zero and below cost.")
    if method != 'NONE' and not 1 <= life <= 1200:
        raise AccountingError("Useful life must be between 1 and 1200 months.")
    go_live = conn.execute("SELECT go_live_date FROM companies WHERE id=?", (company_id,)).fetchone()[0]
    oa = to_minor(body['opening_accum']) if 'opening_accum' in body else (existing['opening_accum'] if existing else 0)
    foa = to_minor(body['fiscal_opening_accum']) if 'fiscal_opening_accum' in body else (existing['fiscal_opening_accum'] if existing else 0)
    if (oa or foa) and acq >= go_live:
        raise AccountingError("Opening accumulated depreciation applies only to assets acquired before go-live.")
    if oa < 0 or oa > cost - residual or foa < 0 or foa > cost:
        raise AccountingError("Opening accumulated depreciation is out of range.")
    fg = (g('fiscal_group') or ('NONE' if method == 'NONE' else 'K1')).upper()
    if fg not in FISCAL_GROUPS:
        raise AccountingError("Unknown fiscal group.")
    fm = (g('fiscal_method') or 'SL').upper()
    if fm not in FISCAL_GROUPS[fg]['methods']:
        raise AccountingError(f"{FISCAL_GROUPS[fg]['label']} may only use: {', '.join(FISCAL_GROUPS[fg]['methods'])}.")
    br = g('branch_id') or None
    if br and not conn.execute("SELECT 1 FROM branches WHERE id=? AND company_id=?", (br, company_id)).fetchone():
        raise AccountingError("Invalid branch.")
    cc = g('cost_center_id') or None
    if cc and not conn.execute("SELECT 1 FROM cost_centers WHERE id=? AND company_id=?", (cc, company_id)).fetchone():
        raise AccountingError("Invalid cost center.")
    return {'code': code, 'name': name[:150], 'asset_account_id': int(g('asset_account_id')),
            'accum_account_id': int(g('accum_account_id')) if g('accum_account_id') else None,
            'expense_account_id': int(g('expense_account_id')) if g('expense_account_id') else None,
            'branch_id': br, 'cost_center_id': cc, 'location': (g('location') or '')[:150], 'acquisition_date': acq,
            'depr_start': start, 'cost': cost, 'residual': residual, 'useful_life_months': life if method != 'NONE' else 0,
            'method': method, 'opening_accum': oa, 'fiscal_group': fg, 'fiscal_method': fm, 'fiscal_opening_accum': foa,
            'notes': (g('notes') or '')[:500]}


FINANCIAL_FIELDS = ('asset_account_id', 'accum_account_id', 'acquisition_date', 'depr_start', 'cost', 'residual',
                    'useful_life_months', 'method', 'opening_accum')


def create_asset(conn, company_id, user, body, ip=None):
    p = asset_payload(conn, company_id, body)
    if conn.execute("SELECT 1 FROM fixed_assets WHERE company_id=? AND code=?", (company_id, p['code'])).fetchone():
        raise AccountingError("Asset code already exists.", status=409)
    acq = body.get('acquisition') or None
    if acq and body.get('acquisition_journal_id'):
        raise AccountingError("Either link an existing purchase journal or generate one, not both.")
    jid = None
    if body.get('acquisition_journal_id'):
        jid = int(body['acquisition_journal_id'])
        j = conn.execute("SELECT status FROM journals WHERE id=? AND company_id=?", (jid, company_id)).fetchone()
        if not j or j[0] in ('VOID', 'REJECTED'):
            raise AccountingError("Purchase journal not found or not valid.")
    elif acq:
        cr = _check_account(conn, company_id, acq.get('credit_account_id'), label='Paid from / payable')
        vat = to_minor(acq.get('vat') or 0)
        lines = [{'account_id': p['asset_account_id'], 'debit': p['cost'] / 100, 'cost_center_id': p['cost_center_id'],
                  'description': f"{p['code']} {p['name']}"}]
        if vat:
            vin = conn.execute("SELECT id FROM accounts WHERE company_id=? AND account_type='VAT_IN' AND is_header=0 "
                               "ORDER BY code LIMIT 1", (company_id,)).fetchone()
            if not vin:
                raise AccountingError("No PPN Masukan (VAT_IN) account in the chart of accounts.")
            lines.append({'account_id': vin[0], 'debit': vat / 100, 'description': 'PPN Masukan', 'tax_code': acq.get('tax_code')})
        lines.append({'account_id': cr['id'], 'credit': (p['cost'] + vat) / 100, 'description': 'Asset acquisition',
                      'partner_id': acq.get('partner_id')})
        jid = create_journal(conn, company_id, user, {
            'date': p['acquisition_date'], 'journal_type': 'FA', 'branch_id': p['branch_id'],
            'description': f"Perolehan aset tetap {p['code']} {p['name']}", 'reference': acq.get('reference') or p['code'],
            'partner_id': acq.get('partner_id'), 'lines': lines}, ip)
        if acq.get('submit'):
            submit_journal(conn, company_id, user, jid, ip)
    cols = list(p) + ['acquisition_journal_id', 'created_by']
    vals = list(p.values()) + [jid, user['id']]
    aid = conn.execute(f"INSERT INTO fixed_assets(company_id,{','.join(cols)}) VALUES (?,{','.join('?' * len(cols))})",
                       [company_id] + vals).lastrowid
    audit(conn, user['id'], company_id, 'CREATE', 'asset', aid, {'code': p['code'], 'cost': p['cost'], 'journal_id': jid}, ip)
    return {'id': aid, 'journal_id': jid}


def update_asset(conn, company_id, user, asset_id, body, ip=None):
    ex = one(conn.execute("SELECT * FROM fixed_assets WHERE id=? AND company_id=?", (asset_id, company_id)))
    if not ex:
        raise AccountingError("Asset not found.", status=404)
    p = asset_payload(conn, company_id, body, ex)
    booked = _entries(conn, company_id).get(asset_id)
    locked = [k for k in FINANCIAL_FIELDS if p[k] != ex[k]]
    if booked and locked:
        raise AccountingError("Depreciation has been booked for this asset, so cost, life, method, residual, start and "
                              f"accounts are locked (changed: {', '.join(locked)}). A change in estimate needs a new "
                              "asset record after disposal or an adjusting journal.", status=409)
    if ex['disposal_journal_id'] and conn.execute(f"SELECT 1 FROM journals j WHERE j.id=? AND {_valid_sql('j')}",
                                                  (ex['disposal_journal_id'],)).fetchone():
        raise AccountingError("A disposed asset cannot be edited.", status=409)
    if p['code'] != ex['code'] and conn.execute("SELECT 1 FROM fixed_assets WHERE company_id=? AND code=? AND id<>?",
                                                (company_id, p['code'], asset_id)).fetchone():
        raise AccountingError("Asset code already exists.", status=409)
    conn.execute(f"UPDATE fixed_assets SET {', '.join(f'{k}=?' for k in p)} WHERE id=?", (*p.values(), asset_id))
    audit(conn, user['id'], company_id, 'UPDATE', 'asset', asset_id,
          {k: [ex[k], v] for k, v in p.items() if ex[k] != v}, ip)


# -------------------------------------------------------------- depreciation

def _due(conn, company_id, through_ym, assets=None):
    """Per-asset depreciation still to book up to and including `through_ym`."""
    gl_ym = _go_live_ym(conn, company_id)
    assets = assets if assets is not None else _load(conn, company_id)
    booked = _entries(conn, company_id)
    out = []
    for a in assets:
        if a['method'] == 'NONE' or a['disposal_valid'] or ym(a['acquisition_date']) > through_ym:
            continue
        sched = commercial_schedule(a, gl_ym)
        amt = _cum(sched, through_ym) - sum(e['amount'] for e in booked.get(a['id'], []))
        if amt > 0:
            out.append({'asset': a, 'amount': amt, 'scheduled_month': sched.get(through_ym, 0)})
    return out


def depreciation_preview(conn, company_id, year, month):
    target = f"{year:04d}-{month:02d}"
    due = _due(conn, company_id, target)
    runs = rows(conn.execute(
        f"SELECT r.year, r.month, j.id journal_id, j.number, j.status, j.date FROM depreciation_runs r "
        f"JOIN journals j ON j.id=r.journal_id WHERE r.company_id=? AND {_valid_sql('j')} ORDER BY r.year DESC, r.month DESC",
        (company_id,)))
    existing = [r for r in runs if (r['year'], r['month']) == (year, month)]
    by_acct = {}
    for d in due:
        a = d['asset']
        k = (a['expense_account_code'], a['accum_account_code'])
        by_acct[k] = by_acct.get(k, 0) + d['amount']
    return {
        'year': year, 'month': month, 'date': month_end(year, month).isoformat(),
        'items': [{'id': d['asset']['id'], 'code': d['asset']['code'], 'name': d['asset']['name'],
                   'asset_account_code': d['asset']['asset_account_code'], 'expense_account_code': d['asset']['expense_account_code'],
                   'accum_account_code': d['asset']['accum_account_code'], 'amount': d['amount'],
                   'scheduled_month': d['scheduled_month'], 'catch_up': d['amount'] - d['scheduled_month']} for d in due],
        'total': sum(d['amount'] for d in due),
        'by_account': [{'expense': k[0], 'accum': k[1], 'amount': v} for k, v in sorted(by_acct.items())],
        'existing_run': existing[0] if existing else None,
        'runs': runs[:24],
    }


def run_depreciation(conn, company_id, user, year, month, submit=True, ip=None):
    if not (1 <= month <= 12 and 2000 <= year <= 2100):
        raise AccountingError("Invalid period.")
    if conn.execute(f"SELECT 1 FROM depreciation_runs r JOIN journals j ON j.id=r.journal_id WHERE r.company_id=? "
                    f"AND r.year=? AND r.month=? AND {_valid_sql('j')}", (company_id, year, month)).fetchone():
        raise AccountingError(f"Depreciation for {year}-{month:02d} has already been run. Void or reverse that journal "
                              "to run it again.", status=409)
    target = f"{year:04d}-{month:02d}"
    due = _due(conn, company_id, target)
    if not due:
        raise AccountingError("Nothing to depreciate for this period.", status=409)
    dr, cr = {}, {}
    for d in due:
        a = d['asset']
        dr[(a['expense_account_id'], a['cost_center_id'])] = dr.get((a['expense_account_id'], a['cost_center_id']), 0) + d['amount']
        cr[a['accum_account_id']] = cr.get(a['accum_account_id'], 0) + d['amount']
    lines = [{'account_id': k[0], 'cost_center_id': k[1], 'debit': v / 100, 'description': 'Beban penyusutan'}
             for k, v in sorted(dr.items(), key=lambda x: (x[0][0], x[0][1] or 0))]
    lines += [{'account_id': k, 'credit': v / 100, 'description': 'Akumulasi penyusutan'} for k, v in sorted(cr.items())]
    jid = create_journal(conn, company_id, user, {
        'date': month_end(year, month).isoformat(), 'journal_type': 'FA', 'reference': f"DEPR-{target}",
        'description': f"Penyusutan aset tetap periode {target} ({len(due)} aset, dari register)", 'lines': lines}, ip)
    for d in due:
        conn.execute("INSERT INTO depreciation_entries(asset_id,journal_id,year,month,amount,kind) VALUES (?,?,?,?,?,'RUN')",
                     (d['asset']['id'], jid, year, month, d['amount']))
    conn.execute("INSERT INTO depreciation_runs(company_id,year,month,journal_id,created_by) VALUES (?,?,?,?,?)",
                 (company_id, year, month, jid, user['id']))
    audit(conn, user['id'], company_id, 'DEPRECIATION_RUN', 'asset', None,
          {'period': target, 'journal_id': jid, 'assets': len(due), 'total': sum(d['amount'] for d in due)}, ip)
    if submit:
        submit_journal(conn, company_id, user, jid, ip)
    return jid


def dispose_asset(conn, company_id, user, asset_id, body, ip=None):
    lst = _load(conn, company_id, asset_id)
    if not lst:
        raise AccountingError("Asset not found.", status=404)
    a = lst[0]
    if a['disposal_valid']:
        raise AccountingError("This asset already has a disposal journal.", status=409)
    date = parse_date(body.get('date')).isoformat()
    if date < a['acquisition_date']:
        raise AccountingError("Disposal date is before the acquisition date.")
    proceeds = to_minor(body.get('proceeds') or 0)
    if proceeds < 0:
        raise AccountingError("Proceeds cannot be negative.")
    recv = _check_account(conn, company_id, body.get('proceeds_account_id'), label='Proceeds account') if proceeds else None
    gain_acct = _check_account(conn, company_id, body.get('gain_account_id'), label='Gain account')
    loss_acct = _check_account(conn, company_id, body.get('loss_account_id'), label='Loss account')
    due = _due(conn, company_id, ym(date), [a])
    catch_up = due[0]['amount'] if due else 0
    booked = a['opening_accum'] + sum(e['amount'] for e in _entries(conn, company_id).get(asset_id, []))
    accum_total = booked + catch_up
    nbv = a['cost'] - accum_total
    gain = proceeds - nbv
    lines = []
    if catch_up:
        lines.append({'account_id': a['expense_account_id'], 'cost_center_id': a['cost_center_id'], 'debit': catch_up / 100,
                      'description': 'Penyusutan s.d. bulan pelepasan'})
    if booked:
        lines.append({'account_id': a['accum_account_id'], 'debit': booked / 100, 'description': 'Penghapusan akumulasi penyusutan'})
    if proceeds:
        lines.append({'account_id': recv['id'], 'debit': proceeds / 100, 'description': 'Hasil pelepasan',
                      'partner_id': body.get('partner_id')})
    if gain < 0:
        lines.append({'account_id': loss_acct['id'], 'debit': -gain / 100, 'description': 'Rugi pelepasan aset tetap'})
    lines.append({'account_id': a['asset_account_id'], 'credit': a['cost'] / 100, 'description': 'Penghapusan harga perolehan'})
    if gain > 0:
        lines.append({'account_id': gain_acct['id'], 'credit': gain / 100, 'description': 'Laba pelepasan aset tetap'})
    jid = create_journal(conn, company_id, user, {
        'date': date, 'journal_type': 'FA', 'branch_id': a['branch_id'], 'reference': a['code'],
        'partner_id': body.get('partner_id'),
        'description': f"Pelepasan aset tetap {a['code']} {a['name']}" + (f" — {body.get('reason')}" if body.get('reason') else ''),
        'lines': lines}, ip)
    if catch_up:
        d = parse_date(date)
        conn.execute("INSERT INTO depreciation_entries(asset_id,journal_id,year,month,amount,kind) VALUES (?,?,?,?,?,'DISPOSAL')",
                     (asset_id, jid, d.year, d.month, catch_up))
    conn.execute("UPDATE fixed_assets SET disposal_date=?, disposal_proceeds=?, disposal_journal_id=? WHERE id=?",
                 (date, proceeds, jid, asset_id))
    audit(conn, user['id'], company_id, 'DISPOSE', 'asset', asset_id,
          {'journal_id': jid, 'proceeds': proceeds, 'nbv': nbv, 'gain': gain}, ip)
    if body.get('submit'):
        submit_journal(conn, company_id, user, jid, ip)
    return {'journal_id': jid, 'nbv': nbv, 'gain': gain, 'catch_up': catch_up}


# ------------------------------------------------------- reconciliation & tax

def reconciliation(conn, company_id, as_of):
    """Register (posted basis) vs General Ledger, per asset and accumulated
    depreciation account."""
    reg = register(conn, company_id, as_of)
    book = Book(conn, [company_id])
    cum = book.cumulative(as_of)
    accts = {a['id']: a for a in rows(conn.execute(
        "SELECT id, code, name, account_type FROM accounts WHERE company_id=? AND account_type IN "
        "('FIXED_ASSET','ACCUM_DEPRECIATION') AND is_header=0", (company_id,)))}
    reg_cost, reg_acc = {}, {}
    for a in reg:
        if a['status'] in ('DISPOSED', 'NOT_YET_ACQUIRED'):
            continue
        if a['acquisition_journal_id'] and a['acquisition_status'] != 'POSTED':
            continue
        reg_cost[a['asset_account_id']] = reg_cost.get(a['asset_account_id'], 0) + a['cost']
        if a['accum_account_id']:
            reg_acc[a['accum_account_id']] = reg_acc.get(a['accum_account_id'], 0) + a['accum']
    lines = []
    for aid, acct in sorted(accts.items(), key=lambda x: x[1]['code']):
        gl = cum.get(acct['code'], 0)
        if acct['account_type'] == 'FIXED_ASSET':
            r = reg_cost.get(aid, 0)
        else:
            gl, r = -gl, reg_acc.get(aid, 0)
        lines.append({'code': acct['code'], 'name': acct['name'], 'type': acct['account_type'], 'gl': gl, 'register': r,
                      'difference': gl - r})
    return {'as_of': as_of, 'lines': lines, 'ok': all(l['difference'] == 0 for l in lines)}


def fiscal_comparison(conn, company_id, year):
    """Commercial (booked, posted) vs fiscal depreciation for a tax year."""
    gl_ym = _go_live_ym(conn, company_id)
    end = f"{year}-12-31"
    assets = _load(conn, company_id)
    posted = _entries(conn, company_id, posted_only=True)
    out, tc, tf = [], 0, 0
    for a in assets:
        com = sum(e['amount'] for e in posted.get(a['id'], []) if e['year'] == year)
        last = ym(a['disposal_journal_date']) if a['disposal_valid'] and a['disposal_status'] == 'POSTED' else f"{year}-12"
        fis = sum(v for k, v in fiscal_schedule(a, gl_ym).items() if k.startswith(str(year)) and k <= last)
        if not com and not fis:
            continue
        out.append({'id': a['id'], 'code': a['code'], 'name': a['name'], 'fiscal_group': a['fiscal_group'],
                    'fiscal_method': a['fiscal_method'], 'commercial': com, 'fiscal': fis, 'difference': com - fis})
        tc += com
        tf += fis
    exp_ids = {a['expense_account_id'] for a in assets if a['expense_account_id']}
    treatments = {r[0] for r in conn.execute(
        f"SELECT fiscal_treatment FROM accounts WHERE id IN ({','.join('?' * len(exp_ids)) or 'NULL'})", list(exp_ids))}
    return {'year': year, 'assets': out, 'commercial': tc, 'fiscal': tf, 'difference': tc - tf,
            'applies': bool(out) and treatments <= {'DEDUCTIBLE', 'NONE'}, 'as_of': end}

"""Accounts receivable / payable subledger.

Balances per customer and supplier come from the same POSTED journal lines
as every other report: the lines on control accounts (account_type AR or AP)
carry a partner_id. Open items brought forward at go-live live in
partner_openings and must add up to the control account's COA opening
balance.

Settlement lines may name the invoice they pay (journal_lines.applies_to).
Aging first applies those explicit matches, then applies whatever remains
to the invoices that fall due first (FIFO). A reversal names the journal it
reverses, so a reversed invoice closes itself and a reversed receipt
reopens what it paid."""
import datetime as dt

from db import rows, one
from ledger import AccountingError, Book, CONTROL_TYPES, parse_date

KINDS = ('AR', 'AP')
BUCKETS = [('current', 'Not yet due', None, 0), ('d30', '1–30 days', 1, 30), ('d60', '31–60 days', 31, 60),
           ('d90', '61–90 days', 61, 90), ('over90', '> 90 days', 91, None)]


def control_accounts(conn, company_id, kind):
    return rows(conn.execute(
        "SELECT id, code, name, opening_balance, normal_balance FROM accounts "
        "WHERE company_id=? AND account_type=? AND is_header=0 ORDER BY code", (company_id, kind)))


def _sign(kind):
    # AR grows with debits, AP with credits; everything below is "positive = owed"
    return 1 if kind == 'AR' else -1


def _bucket(days_overdue):
    for key, _label, lo, hi in BUCKETS:
        if lo is None and days_overdue <= hi:
            return key
        if lo is not None and days_overdue >= lo and (hi is None or days_overdue <= hi):
            return key
    return 'over90'


# ------------------------------------------------------------------ partners

def partner_payload(conn, company_id, body, existing=None):
    def g(k, default=None):
        return body.get(k) if k in body else (existing[k] if existing else default)
    code = (g('code') or '').strip().upper()
    name = (g('name') or '').strip()
    if not code or len(code) > 20 or not all(ch.isalnum() or ch in '-_.' for ch in code):
        raise AccountingError("Partner code must be 1-20 letters, digits, '-', '_' or '.'.")
    if not name:
        raise AccountingError("Partner name is required.")
    kind = (g('kind') or 'CUSTOMER').upper()
    if kind not in ('CUSTOMER', 'SUPPLIER', 'BOTH'):
        raise AccountingError("Kind must be CUSTOMER, SUPPLIER or BOTH.")
    try:
        terms = int(g('terms_days', 30) or 0)
    except (TypeError, ValueError):
        raise AccountingError("Payment terms must be a whole number of days.")
    if not 0 <= terms <= 365:
        raise AccountingError("Payment terms must be between 0 and 365 days.")
    from ledger import to_minor
    limit = to_minor(body['credit_limit']) if 'credit_limit' in body else (existing['credit_limit'] if existing else 0)
    if limit < 0:
        raise AccountingError("Credit limit cannot be negative.")
    rel = g('related_company_id') or None
    if rel and not conn.execute("SELECT 1 FROM companies WHERE id=?", (rel,)).fetchone():
        raise AccountingError("Unknown related company.")
    active = 0 if g('is_active', 1) in (0, False, '0') else 1
    return {'code': code, 'name': name[:150], 'kind': kind, 'npwp': (g('npwp') or '')[:30],
            'address': (g('address') or '')[:300], 'email': (g('email') or '')[:120], 'phone': (g('phone') or '')[:40],
            'terms_days': terms, 'credit_limit': limit, 'related_company_id': rel, 'is_active': active}


def partner_balances(conn, company_id, as_of):
    """{partner_id: {'AR': owed_to_us, 'AP': owed_by_us}} incl. go-live open items."""
    out = {}
    for kind in KINDS:
        accts = control_accounts(conn, company_id, kind)
        if not accts:
            continue
        ids = [a['id'] for a in accts]
        ph = ','.join('?' * len(ids))
        sg = _sign(kind)
        for r in conn.execute(f"SELECT partner_id, SUM(amount) v FROM partner_openings WHERE company_id=? "
                              f"AND account_id IN ({ph}) GROUP BY partner_id", [company_id] + ids):
            out.setdefault(r['partner_id'], {'AR': 0, 'AP': 0})[kind] += sg * r['v']
        for r in conn.execute(
                f"SELECT l.partner_id, SUM(l.debit)-SUM(l.credit) v FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
                f"WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' AND j.date<=? AND l.account_id IN ({ph}) "
                f"AND l.partner_id IS NOT NULL GROUP BY l.partner_id", [company_id, as_of] + ids):
            out.setdefault(r['partner_id'], {'AR': 0, 'AP': 0})[kind] += sg * r['v']
    return out


# ---------------------------------------------------------------------- aging

def _items(conn, company_id, kind, as_of, partner_id=None):
    accts = control_accounts(conn, company_id, kind)
    ids = [a['id'] for a in accts] or [-1]
    ph = ','.join('?' * len(ids))
    sg = _sign(kind)
    pf = " AND o.partner_id=?" if partner_id else ""
    items = []
    for r in conn.execute(
            f"SELECT o.partner_id, o.doc_date, o.due_date, o.reference, o.amount FROM partner_openings o "
            f"WHERE o.company_id=? AND o.account_id IN ({ph}){pf}", [company_id] + ids + ([partner_id] if partner_id else [])):
        items.append({'partner_id': r['partner_id'], 'date': r['doc_date'], 'due': r['due_date'], 'number': 'Opening',
                      'reference': r['reference'], 'journal_id': None, 'amount': sg * r['amount']})
    pf = " AND l.partner_id=?" if partner_id else ""
    for r in conn.execute(
            f"SELECT l.partner_id, l.debit, l.credit, l.applies_to, j.id jid, j.date, j.due_date, j.number, j.reference, j.description, "
            f"COALESCE(p.terms_days, 0) terms FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
            f"LEFT JOIN partners p ON p.id=l.partner_id WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' "
            f"AND j.date<=? AND l.account_id IN ({ph}){pf} ORDER BY j.date, j.id, l.line_no",
            [company_id, as_of] + ids + ([partner_id] if partner_id else [])):
        due = r['due_date'] or (parse_date(r['date']) + dt.timedelta(days=r['terms'])).isoformat()
        items.append({'partner_id': r['partner_id'], 'date': r['date'], 'due': due, 'number': r['number'],
                      'reference': r['reference'], 'description': r['description'], 'journal_id': r['jid'],
                      'applies_to': r['applies_to'], 'amount': sg * (r['debit'] - r['credit'])})
    return accts, items


def _match(items):
    """Net explicit applications into the documents they name. Returns the
    documents (one per journal, plus openings) with their remaining amount,
    leftovers of applications included as standalone items."""
    docs, apps, out = {}, [], []
    for it in items:
        if it.get('applies_to'):
            apps.append(it)
        elif it['journal_id'] is None:
            out.append(dict(it))
        else:
            d = docs.get(it['journal_id'])
            if d:
                d['amount'] += it['amount']
            else:
                docs[it['journal_id']] = dict(it)
    for it in sorted(apps, key=lambda x: (x['date'], x['journal_id'])):
        d = docs.get(it['applies_to'])
        amt = it['amount']
        if d is None:
            out.append(dict(it))
            continue
        if (amt > 0) == (d['amount'] > 0) or d['amount'] == 0:
            d['amount'] += amt   # reopening / supplementary
            d.setdefault('matched', 0)
            continue
        take = min(abs(amt), abs(d['amount']))
        d['amount'] += take if amt > 0 else -take
        d['matched'] = d.get('matched', 0) + take
        rest = abs(amt) - take
        if rest:
            out.append({**it, 'amount': rest if amt > 0 else -rest})
    return list(docs.values()) + out


def _fifo(items, as_of_d):
    """Apply explicit matches, then the remaining settlements in date order:
    each settlement pays the invoices already open on its date, earliest due
    first; what is left is an advance that pays later invoices as they are
    issued. Returns open invoices with their remaining amount, and any
    unapplied credit (advance / overpayment)."""
    items = _match(items)
    events = sorted((i for i in items if i['amount']), key=lambda i: (i['date'], i['amount'] < 0, i.get('journal_id') or 0))
    open_list, credit = [], 0
    for ev in events:
        if ev['amount'] > 0:
            inv = {**ev, 'rem': ev['amount']}
            take = min(credit, inv['rem'])
            credit -= take
            inv['rem'] -= take
            if inv['rem']:
                open_list.append(inv)
                open_list.sort(key=lambda i: (i['due'], i['date']))
        else:
            left = -ev['amount']
            for inv in open_list:
                if not left:
                    break
                take = min(left, inv['rem'])
                inv['rem'] -= take
                left -= take
            open_list = [i for i in open_list if i['rem']]
            credit += left
    open_items = []
    for inv in open_list:
        days = (as_of_d - parse_date(inv['due'])).days
        open_items.append({**{k: v for k, v in inv.items() if k != 'rem'}, 'open': inv['rem'],
                           'days_overdue': max(0, days), 'bucket': _bucket(days)})
    return open_items, credit


def aging(conn, company_id, kind, as_of):
    if kind not in KINDS:
        raise AccountingError("Aging type must be AR or AP.")
    as_of_d = parse_date(as_of)
    accts, items = _items(conn, company_id, kind, as_of)
    partners = {p['id']: p for p in rows(conn.execute("SELECT * FROM partners WHERE company_id=?", (company_id,)))}
    by_partner = {}
    unassigned = 0
    for it in items:
        if it['partner_id'] is None:
            unassigned += it['amount']
        else:
            by_partner.setdefault(it['partner_id'], []).append(it)
    out_rows = []
    totals = {k: 0 for k, *_ in BUCKETS}
    totals.update({'total': 0, 'advance': 0, 'overdue': 0})
    # activity in the last 90 days, for DSO / DPO
    d90 = (as_of_d - dt.timedelta(days=89)).isoformat()
    billed90 = sum(i['amount'] for i in items if i['amount'] > 0 and i['journal_id'] and i['date'] >= d90)
    for pid, its in by_partner.items():
        open_items, advance = _fifo(its, as_of_d)
        b = {k: 0 for k, *_ in BUCKETS}
        for o in open_items:
            b[o['bucket']] += o['open']
        total = sum(b.values()) - advance
        if not total and not open_items and not advance:
            continue
        p = partners.get(pid, {'code': '?', 'name': 'Unknown', 'terms_days': 0, 'credit_limit': 0})
        overdue = sum(v for k, v in b.items() if k != 'current')
        row = {'partner_id': pid, 'code': p['code'], 'name': p['name'], 'terms_days': p['terms_days'],
               'credit_limit': p['credit_limit'], **b, 'advance': advance, 'total': total, 'overdue': overdue,
               'over_limit': bool(p['credit_limit']) and kind == 'AR' and total > p['credit_limit'],
               'oldest_days': max((o['days_overdue'] for o in open_items), default=0),
               'open_items': [{k: o.get(k) for k in ('date', 'due', 'number', 'reference', 'journal_id', 'amount', 'open',
                                                     'days_overdue', 'bucket', 'matched')} for o in open_items]}
        out_rows.append(row)
        for k in b:
            totals[k] += b[k]
        totals['advance'] += advance
        totals['total'] += total
        totals['overdue'] += overdue
    out_rows.sort(key=lambda r: -r['total'])
    # reconciliation to the control accounts in the General Ledger
    book = Book(conn, [company_id])
    cum = book.cumulative(as_of)
    sg = _sign(kind)
    gl = sum(sg * cum.get(a['code'], 0) for a in accts)
    opening_gl = sum(sg * book.opening(a['code']) for a in accts)
    opening_sub = sum(sg * r[0] for r in conn.execute(
        f"SELECT COALESCE(SUM(amount),0) FROM partner_openings WHERE company_id=? AND account_id IN "
        f"({','.join('?' * len(accts)) or 'NULL'})", [company_id] + [a['id'] for a in accts]))
    unallocated_opening = opening_gl - opening_sub
    sub_total = totals['total'] + unassigned + unallocated_opening
    return {
        'kind': kind, 'as_of': as_of, 'buckets': [{'key': k, 'label': l} for k, l, *_ in BUCKETS],
        'rows': out_rows, 'totals': totals,
        'accounts': [{'code': a['code'], 'name': a['name'], 'balance': sg * cum.get(a['code'], 0)} for a in accts],
        'days_outstanding': round(totals['total'] / (billed90 / 90)) if billed90 > 0 else None,
        'reconciliation': {'gl_balance': gl, 'subledger': totals['total'], 'unassigned_lines': unassigned,
                           'unallocated_opening': unallocated_opening, 'difference': gl - sub_total,
                           'ok': gl == totals['total'] and not unassigned and not unallocated_opening},
        'method': 'Settlements matched to an invoice are applied to it first; the rest pays, in date order, the invoices open at the time, earliest due first.',
    }


def statement(conn, company_id, partner_id, date_from, date_to):
    p = one(conn.execute("SELECT * FROM partners WHERE id=? AND company_id=?", (partner_id, company_id)))
    if not p:
        raise AccountingError("Customer/supplier not found.", status=404)
    out = {'partner': p, 'from': date_from, 'to': date_to, 'ledgers': []}
    for kind in KINDS:
        accts, items = _items(conn, company_id, kind, date_to, partner_id)
        if not items:
            continue
        opening = sum(i['amount'] for i in items if i['date'] < date_from)
        period = [i for i in items if i['date'] >= date_from]
        period.sort(key=lambda i: (i['date'], i['journal_id'] or 0))
        bal = opening
        lines = []
        for i in period:
            bal += i['amount']
            lines.append({**{k: i.get(k) for k in ('date', 'due', 'number', 'reference', 'description', 'journal_id')},
                          'increase': max(i['amount'], 0), 'decrease': max(-i['amount'], 0), 'balance': bal})
        open_items, advance = _fifo(items, parse_date(date_to))
        out['ledgers'].append({'kind': kind, 'opening': opening, 'lines': lines, 'closing': bal,
                               'open_items': open_items, 'advance': advance})
    return out


# ------------------------------------------------------- invoice application

def open_invoices(conn, company_id, partner_id, kind, as_of):
    """Open documents of a partner (after explicit matching and FIFO), for
    choosing what a settlement pays."""
    _accts, items = _items(conn, company_id, kind, as_of, partner_id)
    open_items, advance = _fifo(items, parse_date(as_of))
    return {'kind': kind, 'items': [o for o in open_items if o['journal_id']], 'advance': advance,
            'opening_items': [o for o in open_items if not o['journal_id']]}


def check_applications(conn, company_id, lines, jid=None):
    """A settlement line may name a POSTED invoice of the same partner on the
    same control account, in the opposite direction, up to what is still
    unpaid after other explicit applications."""
    apps = {}
    for l in lines:
        if l.get('applies_to'):
            apps.setdefault((l['applies_to'], l['account_id'], l['partner_id']), []).append(l)
    for (target, aid, pid), ls in apps.items():
        no = ls[0]['line_no']
        j = conn.execute("SELECT number, status FROM journals WHERE id=? AND company_id=?", (target, company_id)).fetchone()
        if not j:
            raise AccountingError(f"Line {no}: the invoice it applies to was not found.")
        if target == jid:
            raise AccountingError(f"Line {no}: a journal cannot be applied to itself.")
        if j['status'] != 'POSTED':
            raise AccountingError(f"Line {no}: {j['number']} is not posted; only posted invoices can be settled.")
        base = conn.execute("SELECT COALESCE(SUM(debit-credit),0), COUNT(*) FROM journal_lines WHERE journal_id=? "
                            "AND account_id=? AND partner_id IS ? AND applies_to IS NULL", (target, aid, pid)).fetchone()
        if not base[1] or not base[0]:
            raise AccountingError(f"Line {no}: {j['number']} has no amount for this customer/supplier on this account.")
        applied = conn.execute(
            "SELECT COALESCE(SUM(l.debit-l.credit),0) FROM journal_lines l JOIN journals x ON x.id=l.journal_id "
            "WHERE l.applies_to=? AND l.account_id=? AND l.partner_id IS ? AND x.status IN ('DRAFT','SUBMITTED','POSTED') "
            "AND x.id IS NOT ?", (target, aid, pid, jid)).fetchone()[0]
        mine = sum(l['debit'] - l['credit'] for l in ls)
        if (mine > 0) == (base[0] > 0):
            raise AccountingError(f"Line {no}: a settlement of {j['number']} must go in the opposite direction.")
        remaining = base[0] + applied
        if abs(mine) > abs(remaining) or (remaining > 0) != (base[0] > 0) and remaining:
            raise AccountingError(f"Line {no}: {j['number']} has only {abs(remaining)/100:,.2f} left to settle "
                                  f"(applied {abs(mine)/100:,.2f}).", details={'remaining': abs(remaining)})

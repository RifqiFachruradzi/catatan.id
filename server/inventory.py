"""Inventory subledger: items, perpetual moving-average cost, stock card,
valuation and reconciliation to the inventory accounts.

There is no separate stock table. A stock movement is a journal line on an
item's inventory account that carries item_id and a signed qty (+ received
on a debit, - issued on a credit); its IDR amount is the movement's value.
Quantities and values on hand are therefore the same POSTED journal lines
the General Ledger uses, plus the item's go-live opening.

Issues are valued at moving-average cost: cost(q) = value_on_hand x q /
qty_on_hand, rounded to the sen, and the last unit takes the remaining value
exactly. On saving a journal the cost of each issue is checked against that
figure and the quantity against stock available (posted stock less issues
already waiting in drafts or for approval).

Stock is held per warehouse (journal_lines.warehouse_id; go-live openings
sit in the default warehouse). Availability is checked per warehouse, cost
is one moving average per item across warehouses, so a transfer moves
quantity at average cost and leaves value and average unchanged.

Net realisable value (PSAK 202): a review compares each item's cost with
its estimated selling price less costs to sell and books the change in the
allowance (account type INVENTORY_ALLOWANCE) against the write-down expense
(type INVENTORY_WRITEDOWN)."""
import json
import datetime as dt
from decimal import Decimal, ROUND_HALF_UP

from db import rows, one
from ledger import AccountingError, Book, INVENTORY_TYPE, QTY_EPS, parse_date, to_minor

COST_TOLERANCE = 100   # sen per item per journal (rounding of the unit price)


def qround(x):
    return round(float(x or 0), 3)


def issue_cost(value, qty, q):
    """Moving-average cost (sen) of issuing q units from (qty, value) on hand."""
    if q <= QTY_EPS:
        return 0
    if qty <= QTY_EPS:
        return 0
    if abs(q - qty) <= QTY_EPS:
        return int(value)
    return int((Decimal(int(value)) * Decimal(repr(q)) / Decimal(repr(qty))).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def inventory_accounts(conn, company_id):
    return rows(conn.execute("SELECT id, code, name, opening_balance FROM accounts WHERE company_id=? AND account_type=? "
                             "AND is_header=0 ORDER BY code", (company_id, INVENTORY_TYPE)))


# ---------------------------------------------------------------- positions

def default_warehouse(conn, company_id):
    r = conn.execute("SELECT id FROM warehouses WHERE company_id=? AND is_default=1", (company_id,)).fetchone()
    return r[0] if r else None


def position(conn, company_id, item_id, date, exclude_jid=None, reserve=True, warehouse_id=None):
    """(qty, value) of an item at the end of `date`: opening + POSTED
    movements, less issues pending in DRAFT / SUBMITTED journals when
    reserve=True (stock that is already promised). With warehouse_id the
    quantity is that warehouse's (value stays the item's total)."""
    it = conn.execute("SELECT account_id, opening_qty, opening_value FROM items WHERE id=? AND company_id=?",
                      (item_id, company_id)).fetchone()
    if not it:
        raise AccountingError("Item not found.", status=404)
    status = "(j.status='POSTED' OR (j.status IN ('DRAFT','SUBMITTED') AND l.credit>0))" if reserve else "j.status='POSTED'"
    wf, args = "", []
    if warehouse_id:
        wf = " AND l.warehouse_id=?"
        args = [warehouse_id]
    q, v = conn.execute(
        f"SELECT COALESCE(SUM(l.qty),0), COALESCE(SUM(l.debit-l.credit),0) FROM journal_lines l "
        f"JOIN journals j ON j.id=l.journal_id WHERE l.item_id=? AND l.account_id=? AND j.company_id=? "
        f"AND j.scope='ENTITY' AND j.date<=? AND {status} AND j.id IS NOT ?{wf}",
        [item_id, it['account_id'], company_id, date, exclude_jid] + args).fetchone()
    oq, ov = it['opening_qty'], it['opening_value']
    if warehouse_id and warehouse_id != default_warehouse(conn, company_id):
        oq = 0
    return qround(oq + q), int(ov + v)


def cost_quote(conn, company_id, item_id, date, qty, exclude_jid=None, warehouse_id=None):
    oq, ov = position(conn, company_id, item_id, date, exclude_jid)
    wq = position(conn, company_id, item_id, date, exclude_jid, warehouse_id=warehouse_id)[0] if warehouse_id else oq
    q = abs(qround(qty))
    return {'item_id': item_id, 'date': date, 'on_hand': oq, 'value': ov, 'warehouse_on_hand': wq,
            'avg_cost': round(ov / oq) if oq > QTY_EPS else 0, 'qty': q,
            'cost': issue_cost(ov, oq, q), 'available': wq + QTY_EPS >= q}


def check_lines(conn, company_id, lines, date, jid=None, trusted=False):
    """Stock available for every item issued, and issues at moving-average
    cost (trusted reversals keep the cost of the entry they reverse)."""
    inv_accts = {a['id'] for a in inventory_accounts(conn, company_id)}
    issues = {}
    for l in lines:
        if l.get('item_id') and l['account_id'] in inv_accts and (l.get('qty') or 0) < -QTY_EPS:
            issues.setdefault(l['item_id'], []).append(l)
    # availability per warehouse (receipts into the same warehouse in this journal count)
    by_wh = {}
    for item_id, ls in issues.items():
        for l in ls:
            by_wh.setdefault((item_id, l.get('warehouse_id')), []).append(l)
    for (item_id, wh), ls in by_wh.items():
        q = qround(-sum(l['qty'] for l in ls))
        wq = position(conn, company_id, item_id, date, jid, warehouse_id=wh)[0] if wh else None
        if wq is None:
            continue
        wq = qround(wq + sum(l['qty'] for l in lines if l.get('item_id') == item_id and l.get('warehouse_id') == wh
                              and (l.get('qty') or 0) > 0 and l['account_id'] in inv_accts))
        if q > wq + QTY_EPS:
            it = conn.execute("SELECT code, unit FROM items WHERE id=?", (item_id,)).fetchone()
            w = conn.execute("SELECT code FROM warehouses WHERE id=?", (wh,)).fetchone()
            raise AccountingError(
                f"Line {ls[0]['line_no']}: not enough stock of {it['code']} in {w[0] if w else 'the warehouse'} on {date}: "
                f"{wq:,.3f} {it['unit']} available (posted, less issues awaiting approval), {q:,.3f} requested.",
                details={'item': it['code'], 'warehouse': w[0] if w else None, 'available': wq, 'requested': q})
    for item_id, ls in issues.items():
        it = conn.execute("SELECT code, unit FROM items WHERE id=?", (item_id,)).fetchone()
        q = qround(-sum(l['qty'] for l in ls))
        oq, ov = position(conn, company_id, item_id, date, jid)
        # receipts of the same item in this journal (e.g. a transfer) count as available
        q_in = sum(l['qty'] for l in lines if l.get('item_id') == item_id and (l.get('qty') or 0) > 0
                   and l['account_id'] in inv_accts)
        v_in = sum(l['debit'] - l['credit'] for l in lines if l.get('item_id') == item_id and (l.get('qty') or 0) > 0
                   and l['account_id'] in inv_accts)
        oq, ov = qround(oq + q_in), ov + v_in
        if q > oq + QTY_EPS:
            raise AccountingError(
                f"Line {ls[0]['line_no']}: not enough stock of {it['code']} on {date}: {oq:,.3f} {it['unit']} available "
                f"(posted, less issues awaiting approval), {q:,.3f} requested.",
                details={'item': it['code'], 'available': oq, 'requested': q})
        if trusted:
            continue
        expected = issue_cost(ov, oq, q)
        booked = sum(l['credit'] - l['debit'] for l in ls)
        if abs(booked - expected) > COST_TOLERANCE * len(ls):
            raise AccountingError(
                f"Line {ls[0]['line_no']}: {it['code']} is issued at moving-average cost: {q:,.3f} {it['unit']} = "
                f"Rp {expected/100:,.2f} on {date} (entered Rp {booked/100:,.2f}). Recalculate the cost.",
                details={'item': it['code'], 'expected': expected, 'entered': booked})


# -------------------------------------------------------------------- master

def item_payload(conn, company_id, body, existing=None):
    def g(k, default=None):
        return body.get(k) if k in body else (existing[k] if existing else default)
    code = (g('code') or '').strip().upper()
    if not code or len(code) > 30 or not all(ch.isalnum() or ch in '-_.' for ch in code):
        raise AccountingError("Item code must be 1-30 letters, digits, '-', '_' or '.'.")
    name = (g('name') or '').strip()
    if not name:
        raise AccountingError("Item name is required.")
    acct = {r['id']: r for r in rows(conn.execute(
        "SELECT id, account_type, category, is_header FROM accounts WHERE company_id=?", (company_id,)))}

    def acc(key, check, label, required=False):
        v = g(key)
        if not v:
            if required:
                raise AccountingError(f"{label} is required.")
            return None
        a = acct.get(int(v))
        if not a or a['is_header'] or not check(a):
            raise AccountingError(f"Invalid {label.lower()}.")
        return a['id']
    inv = acc('account_id', lambda a: a['account_type'] == INVENTORY_TYPE, 'Inventory account', True)
    cogs = acc('cogs_account_id', lambda a: a['category'] in ('COGS', 'OPEX'), 'Cost of sales account')
    rev = acc('revenue_account_id', lambda a: a['category'] == 'REVENUE', 'Revenue account')
    try:
        reorder = qround(g('reorder_level', 0))
        oq = qround(g('opening_qty', 0))
    except (TypeError, ValueError):
        raise AccountingError("Quantities must be numbers.")
    price = to_minor(body['sale_price']) if 'sale_price' in body else (existing['sale_price'] if existing else 0)
    ov = to_minor(body['opening_value']) if 'opening_value' in body else (existing['opening_value'] if existing else 0)
    if min(reorder, oq, price, ov) < 0:
        raise AccountingError("Prices, quantities and values cannot be negative.")
    if (oq > 0) != (ov > 0):
        raise AccountingError("Opening quantity and opening value go together (both zero or both positive).")
    unit = (g('unit') or 'PCS').strip().upper()[:12]
    return {'code': code, 'name': name[:150], 'unit': unit, 'category': (g('category') or '').strip()[:60] or None,
            'account_id': inv, 'cogs_account_id': cogs, 'revenue_account_id': rev, 'sale_price': price,
            'reorder_level': reorder, 'opening_qty': oq, 'opening_value': ov,
            'tax_item_code': (g('tax_item_code') or '000000').strip()[:12],
            'tax_unit_code': (g('tax_unit_code') or 'UM.0018').strip()[:12],
            'is_active': 0 if g('is_active', 1) in (0, False, '0') else 1}


def item_used(conn, item_id):
    return bool(conn.execute("SELECT 1 FROM journal_lines l JOIN journals j ON j.id=l.journal_id WHERE l.item_id=? "
                             "AND j.status<>'VOID' LIMIT 1", (item_id,)).fetchone())


def save_item(conn, company_id, body, item_id=None):
    ex = None
    if item_id:
        ex = one(conn.execute("SELECT * FROM items WHERE id=? AND company_id=?", (item_id, company_id)))
        if not ex:
            raise AccountingError("Item not found.", status=404)
    p = item_payload(conn, company_id, body, ex)
    dup = conn.execute("SELECT id FROM items WHERE company_id=? AND code=? AND id IS NOT ?", (company_id, p['code'], item_id)).fetchone()
    if dup:
        raise AccountingError(f"Item code {p['code']} already exists.", status=409)
    if ex and item_used(conn, item_id):
        locked = [k for k in ('account_id', 'opening_qty', 'opening_value') if p[k] != ex[k]]
        if locked:
            raise AccountingError("This item has stock movements: its inventory account and go-live opening are locked.",
                                  status=409)
    if ex and not p['is_active'] and ex['is_active']:
        q, v = position(conn, company_id, item_id, '9999-12-31', reserve=False)
        if abs(q) > QTY_EPS or v:
            raise AccountingError(f"The item still has {q:,.3f} {ex['unit']} in stock; issue or adjust it before "
                                  f"deactivating.", status=409)
        if conn.execute("SELECT 1 FROM journal_lines l JOIN journals j ON j.id=l.journal_id WHERE l.item_id=? "
                        "AND j.status IN ('DRAFT','SUBMITTED')", (item_id,)).fetchone():
            raise AccountingError("There are unposted journals for this item.", status=409)
    cols = list(p)
    if ex:
        conn.execute(f"UPDATE items SET {', '.join(c + '=?' for c in cols)} WHERE id=?", [p[c] for c in cols] + [item_id])
        return item_id
    return conn.execute(f"INSERT INTO items(company_id, {', '.join(cols)}) VALUES (?{', ?' * len(cols)})",
                        [company_id] + [p[c] for c in cols]).lastrowid


# ------------------------------------------------------------------- reports

def _movements(conn, company_id, as_of, item_id=None, date_from=None):
    f, args = "", [company_id, as_of]
    if item_id:
        f += " AND l.item_id=?"
        args.append(item_id)
    if date_from:
        f += " AND j.date>=?"
        args.append(date_from)
    return rows(conn.execute(
        f"SELECT l.item_id, l.qty, l.debit, l.credit, l.description, l.line_no, l.warehouse_id, w.code warehouse_code, "
        f"j.id journal_id, j.number, j.date, j.journal_type, j.description jdesc, j.counterparty "
        f"FROM journal_lines l JOIN journals j ON j.id=l.journal_id LEFT JOIN warehouses w ON w.id=l.warehouse_id "
        f"JOIN items i ON i.id=l.item_id AND i.account_id=l.account_id "
        f"WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' AND j.date<=?{f} ORDER BY j.date, j.id, l.line_no",
        args))


def items_report(conn, company_id, as_of):
    """Items with quantity, value and average cost on hand, reorder status,
    cover, and year-to-date sales and gross margin of item-tagged lines."""
    items = rows(conn.execute(
        "SELECT i.*, a.code account_code, a.name account_name FROM items i JOIN accounts a ON a.id=i.account_id "
        "WHERE i.company_id=? ORDER BY i.code", (company_id,)))
    as_d = parse_date(as_of)
    d90 = (as_d - dt.timedelta(days=89)).isoformat()
    ytd = f"{as_of[:4]}-01-01"
    pos = {i['id']: [i['opening_qty'], i['opening_value'], None, None, 0.0] for i in items}
    whs = {w['id']: w['code'] for w in rows(conn.execute("SELECT id, code FROM warehouses WHERE company_id=?", (company_id,)))}
    dflt = default_warehouse(conn, company_id)
    by_wh = {i['id']: ({whs[dflt]: i['opening_qty']} if dflt and i['opening_qty'] else {}) for i in items}
    for m in _movements(conn, company_id, as_of):
        p = pos[m['item_id']]
        wc = m['warehouse_code'] or whs.get(dflt)
        by_wh[m['item_id']][wc] = qround(by_wh[m['item_id']].get(wc, 0) + (m['qty'] or 0))
        p[0] += m['qty'] or 0
        p[1] += m['debit'] - m['credit']
        if (m['qty'] or 0) > 0:
            p[2] = m['date']
        elif (m['qty'] or 0) < 0:
            p[3] = m['date']
            if m['date'] >= d90:
                p[4] += -m['qty']
    sales = {r['item_id']: r for r in rows(conn.execute(
        "SELECT l.item_id, SUM(CASE WHEN a.category='REVENUE' THEN l.credit-l.debit ELSE 0 END) revenue, "
        "SUM(CASE WHEN a.category='REVENUE' THEN -COALESCE(l.qty,0) ELSE 0 END) qty_sold, "
        "SUM(CASE WHEN a.category IN ('COGS','OPEX') THEN l.debit-l.credit ELSE 0 END) cogs "
        "FROM journal_lines l JOIN journals j ON j.id=l.journal_id JOIN accounts a ON a.id=l.account_id "
        "WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' AND j.date BETWEEN ? AND ? "
        "AND l.item_id IS NOT NULL AND a.category IN ('REVENUE','COGS','OPEX') GROUP BY l.item_id", (company_id, ytd, as_of)))}
    out, total_value, below = [], 0, 0
    for i in items:
        q, v, last_in, last_out, out90 = pos[i['id']]
        q = qround(q)
        s = sales.get(i['id'], {})
        rev, cogs = s.get('revenue') or 0, s.get('cogs') or 0
        low = i['is_active'] and i['reorder_level'] > 0 and q <= i['reorder_level']
        below += 1 if low else 0
        total_value += v
        out.append({**{k: i[k] for k in ('id', 'code', 'name', 'unit', 'category', 'account_code', 'account_name',
                                         'reorder_level', 'sale_price', 'is_active', 'account_id', 'cogs_account_id',
                                         'revenue_account_id', 'opening_qty', 'opening_value', 'tax_item_code',
                                         'tax_unit_code')},
                    'qty': q, 'value': v, 'avg_cost': round(v / q) if q > QTY_EPS else 0, 'below_reorder': bool(low),
                    'by_warehouse': {k: qround(x) for k, x in by_wh[i['id']].items() if abs(x) > QTY_EPS},
                    'last_in': last_in, 'last_out': last_out, 'issued_90d': qround(out90),
                    'days_cover': round(q / (out90 / 90)) if out90 > QTY_EPS else None,
                    'revenue_ytd': rev, 'cogs_ytd': cogs, 'qty_sold_ytd': qround(s.get('qty_sold') or 0),
                    'margin_ytd': round((rev - cogs) / rev * 100, 1) if rev else None})
    return {'as_of': as_of, 'items': out, 'total_value': total_value, 'below_reorder': below,
            'warehouses': rows(conn.execute("SELECT w.*, b.code branch_code FROM warehouses w LEFT JOIN branches b ON b.id=w.branch_id "
                                            "WHERE w.company_id=? ORDER BY w.is_default DESC, w.code", (company_id,))),
            'reconciliation': reconciliation(conn, company_id, as_of, out)}


def reconciliation(conn, company_id, as_of, item_rows=None):
    """Inventory accounts in the GL vs the item subledger."""
    if item_rows is None:
        item_rows = items_report(conn, company_id, as_of)['items']
    book = Book(conn, [company_id])
    cum = book.cumulative(as_of)
    accts = inventory_accounts(conn, company_id)
    out, ok = [], True
    for a in accts:
        gl = cum.get(a['code'], 0)
        sub = sum(r['value'] for r in item_rows if r['account_code'] == a['code'])
        unassigned = conn.execute(
            "SELECT COALESCE(SUM(l.debit-l.credit),0) FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
            "WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' AND j.date<=? AND l.account_id=? "
            "AND l.item_id IS NULL", (company_id, as_of, a['id'])).fetchone()[0]
        opening_items = conn.execute("SELECT COALESCE(SUM(opening_value),0) FROM items WHERE account_id=?", (a['id'],)).fetchone()[0]
        unalloc = book.opening(a['code']) - opening_items
        diff = gl - sub
        row_ok = diff == 0 and not unassigned and not unalloc
        ok = ok and row_ok
        out.append({'code': a['code'], 'name': a['name'], 'gl_balance': gl, 'subledger': sub, 'unassigned_lines': unassigned,
                    'unallocated_opening': unalloc, 'difference': diff, 'ok': row_ok})
    return {'accounts': out, 'ok': ok, 'gl_balance': sum(r['gl_balance'] for r in out),
            'subledger': sum(r['subledger'] for r in out), 'difference': sum(r['difference'] for r in out)}


def stock_card(conn, company_id, item_id, date_from, date_to):
    it = one(conn.execute("SELECT i.*, a.code account_code, a.name account_name FROM items i JOIN accounts a "
                          "ON a.id=i.account_id WHERE i.id=? AND i.company_id=?", (item_id, company_id)))
    if not it:
        raise AccountingError("Item not found.", status=404)
    q, v = it['opening_qty'], it['opening_value']
    dflt = conn.execute("SELECT code FROM warehouses WHERE company_id=? AND is_default=1", (company_id,)).fetchone()
    whq = {dflt[0]: it['opening_qty']} if dflt and it['opening_qty'] else {}
    lines = []
    for m in _movements(conn, company_id, date_to, item_id):
        wc = m['warehouse_code'] or (dflt[0] if dflt else '')
        whq[wc] = qround(whq.get(wc, 0) + (m['qty'] or 0))
        amt = m['debit'] - m['credit']
        if m['date'] < date_from:
            q, v = q + (m['qty'] or 0), v + amt
            continue
        if not lines:
            opening = (qround(q), v)
        avg_before = v / q if q > QTY_EPS else 0
        mq = m['qty'] or 0
        unit_cost = abs(amt) / abs(mq) if abs(mq) > QTY_EPS else None
        variance = None
        if mq < -QTY_EPS and avg_before:
            exp = issue_cost(v, q, -mq)
            variance = (-amt) - exp
        q, v = q + mq, v + amt
        lines.append({'date': m['date'], 'journal_id': m['journal_id'], 'number': m['number'], 'type': m['journal_type'],
                      'warehouse': wc, 'warehouse_qty': whq[wc],
                      'description': m['description'] or m['jdesc'], 'counterparty': m['counterparty'],
                      'qty_in': qround(mq) if mq > 0 else 0, 'qty_out': qround(-mq) if mq < 0 else 0,
                      'value_in': amt if amt > 0 else 0, 'value_out': -amt if amt < 0 else 0,
                      'unit_cost': round(unit_cost) if unit_cost is not None else None,
                      'qty': qround(q), 'value': v, 'avg_cost': round(v / q) if q > QTY_EPS else 0,
                      'cost_variance': variance if variance and abs(variance) > COST_TOLERANCE else 0})
    if not lines:
        opening = (qround(q), v)
    return {'item': it, 'from': date_from, 'to': date_to, 'opening_qty': opening[0], 'opening_value': opening[1],
            'lines': lines, 'closing_qty': qround(q), 'closing_value': v,
            'by_warehouse': {k: x for k, x in whq.items() if abs(x) > QTY_EPS},
            'closing_avg': round(v / q) if q > QTY_EPS else 0,
            'method': 'Moving-average cost; issues are valued at value on hand x quantity / quantity on hand.'}


# ----------------------------------------------------- warehouses

def save_warehouse(conn, company_id, body, wh_id=None):
    if wh_id:   # partial update: fields not sent keep their value
        cur = one(conn.execute("SELECT code, name, branch_id, is_active FROM warehouses WHERE id=? AND company_id=?",
                               (wh_id, company_id)))
        if not cur:
            raise AccountingError("Warehouse not found.", status=404)
        body = {**cur, **body}
    code = (body.get('code') or '').strip().upper()
    name = (body.get('name') or '').strip()
    if not code or len(code) > 20 or not name:
        raise AccountingError("Warehouse code (max 20) and name are required.")
    br = body.get('branch_id') or None
    if br and not conn.execute("SELECT 1 FROM branches WHERE id=? AND company_id=?", (br, company_id)).fetchone():
        raise AccountingError("Invalid branch.")
    if conn.execute("SELECT 1 FROM warehouses WHERE company_id=? AND code=? AND id IS NOT ?", (company_id, code, wh_id)).fetchone():
        raise AccountingError(f"Warehouse {code} already exists.", status=409)
    active = 0 if body.get('is_active', 1) in (0, False, '0') else 1
    if wh_id:
        ex = one(conn.execute("SELECT * FROM warehouses WHERE id=? AND company_id=?", (wh_id, company_id)))
        if not ex:
            raise AccountingError("Warehouse not found.", status=404)
        if not active and ex['is_active']:
            if ex['is_default']:
                raise AccountingError("The default warehouse cannot be deactivated.", status=409)
            held = conn.execute(
                "SELECT COALESCE(SUM(l.qty),0) FROM journal_lines l JOIN journals j ON j.id=l.journal_id WHERE l.warehouse_id=? "
                "AND j.status IN ('POSTED','DRAFT','SUBMITTED') GROUP BY l.item_id HAVING ABS(SUM(l.qty))>1e-9 LIMIT 1", (wh_id,)).fetchone()
            if held:
                raise AccountingError("The warehouse still holds stock; transfer it out before deactivating.", status=409)
        conn.execute("UPDATE warehouses SET code=?, name=?, branch_id=?, is_active=? WHERE id=?", (code, name[:120], br, active, wh_id))
        return wh_id
    return conn.execute("INSERT INTO warehouses(company_id, code, name, branch_id, is_active) VALUES (?,?,?,?,?)",
                        (company_id, code, name[:120], br, active)).lastrowid


# ----------------------------------------------------- net realisable value

def _typed_account(conn, company_id, typ):
    r = conn.execute("SELECT id, code, name FROM accounts WHERE company_id=? AND account_type=? AND is_header=0 AND is_active=1 "
                     "ORDER BY code LIMIT 1", (company_id, typ)).fetchone()
    return dict(r) if r else None


def nrv_review(conn, company_id, as_of, overrides=None, cost_to_sell_pct=None):
    """Cost vs net realisable value per item. The estimated selling price is
    the override if given, else the average selling price of the last 90
    days, else the list price. Items with no issue for 180 days are flagged
    slow-moving (the estimate is the reviewer's call, not an automatic cut)."""
    from ledger import get_setting
    overrides = {int(k): v for k, v in (overrides or {}).items() if v not in (None, '')}
    pct = float(cost_to_sell_pct if cost_to_sell_pct not in (None, '') else get_setting(conn, company_id, 'nrv_cost_to_sell_pct', '3'))
    if not 0 <= pct < 100:
        raise AccountingError("Costs to sell must be between 0 and 100%.")
    rep_ = items_report(conn, company_id, as_of)
    d90 = (parse_date(as_of) - dt.timedelta(days=89)).isoformat()
    d180 = (parse_date(as_of) - dt.timedelta(days=179)).isoformat()
    recent = {r['item_id']: r for r in rows(conn.execute(
        "SELECT l.item_id, SUM(l.credit-l.debit) rev, SUM(-l.qty) q FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
        "JOIN accounts a ON a.id=l.account_id WHERE j.company_id=? AND j.status='POSTED' AND j.date BETWEEN ? AND ? "
        "AND a.category='REVENUE' AND l.item_id IS NOT NULL AND l.qty<0 GROUP BY l.item_id", (company_id, d90, as_of)))}
    out = []
    for it in rep_['items']:
        if it['qty'] <= QTY_EPS or it['value'] <= 0:
            continue
        r = recent.get(it['id'])
        if it['id'] in overrides:
            est, basis = to_minor(overrides[it['id']]), 'Reviewer estimate'
        elif r and r['q'] and r['q'] > QTY_EPS:
            est, basis = round(r['rev'] / r['q']), 'Average selling price, last 90 days'
        elif it['sale_price']:
            est, basis = it['sale_price'], 'List price'
        else:
            est, basis = None, 'No selling price: internal-use item, carried at cost'
        slow = not it['last_out'] or it['last_out'] < d180
        if est is None:
            nrv_unit, nrv, wd = None, None, 0
        else:
            nrv_unit = round(est * (1 - pct / 100))
            nrv = round(nrv_unit * it['qty'])
            wd = max(0, it['value'] - nrv)
        out.append({'item_id': it['id'], 'code': it['code'], 'name': it['name'], 'unit': it['unit'], 'qty': it['qty'],
                    'cost': it['value'], 'avg_cost': it['avg_cost'], 'est_price': est, 'basis': basis, 'nrv_unit': nrv_unit,
                    'nrv': nrv, 'writedown': wd, 'slow_moving': slow, 'last_out': it['last_out']})
    target = sum(x['writedown'] for x in out)
    allow = _typed_account(conn, company_id, 'INVENTORY_ALLOWANCE')
    expense = _typed_account(conn, company_id, 'INVENTORY_WRITEDOWN')
    current = 0
    if allow:
        current = -Book(conn, [company_id]).cumulative(as_of).get(allow['code'], 0)
    pending = conn.execute(
        "SELECT j.number FROM nrv_reviews n JOIN journals j ON j.id=n.journal_id WHERE n.company_id=? "
        "AND j.status IN ('DRAFT','SUBMITTED')", (company_id,)).fetchone()
    return {'as_of': as_of, 'cost_to_sell_pct': pct, 'items': sorted(out, key=lambda x: -x['writedown']),
            'cost': sum(x['cost'] for x in out), 'target_allowance': target, 'current_allowance': current,
            'adjustment': target - current, 'allowance_account': allow, 'expense_account': expense,
            'pending': pending[0] if pending else None,
            'history': rows(conn.execute(
                "SELECT n.as_of, n.target, j.number, j.status, j.id journal_id FROM nrv_reviews n JOIN journals j ON j.id=n.journal_id "
                "WHERE n.company_id=? ORDER BY n.id DESC LIMIT 12", (company_id,)))}


def book_nrv(conn, company_id, user, as_of, overrides=None, cost_to_sell_pct=None, submit=True, ip=None):
    from ledger import create_journal, submit_journal
    rv = nrv_review(conn, company_id, as_of, overrides, cost_to_sell_pct)
    if rv['pending']:
        raise AccountingError(f"NRV adjustment {rv['pending']} is still awaiting approval; approve or void it first.", status=409)
    if not rv['allowance_account'] or not rv['expense_account']:
        raise AccountingError("Add accounts of type INVENTORY_ALLOWANCE and INVENTORY_WRITEDOWN to the chart of accounts.")
    adj = rv['adjustment']
    if not adj:
        raise AccountingError("The allowance already equals the write-down required; nothing to book.", status=409)
    a, e = rv['allowance_account'], rv['expense_account']
    desc = (f"Penyesuaian penyisihan penurunan nilai persediaan ke NRV per {as_of} "
            f"(penyisihan {rv['current_allowance']/100:,.0f} -> {rv['target_allowance']/100:,.0f})")
    amt = abs(adj) / 100
    lines = ([{'account_id': e['id'], 'debit': amt, 'description': 'Kerugian penurunan nilai persediaan'},
              {'account_id': a['id'], 'credit': amt, 'description': 'Penyisihan NRV'}] if adj > 0 else
             [{'account_id': a['id'], 'debit': amt, 'description': 'Pemulihan penyisihan NRV'},
              {'account_id': e['id'], 'credit': amt, 'description': 'Pemulihan penurunan nilai persediaan'}])
    jid = create_journal(conn, company_id, user, {'date': as_of, 'journal_type': 'AJ', 'description': desc[:500],
                                                  'reference': f'NRV-{as_of}', 'lines': lines}, ip)
    conn.execute("INSERT INTO nrv_reviews(company_id, as_of, journal_id, target, details, created_by) VALUES (?,?,?,?,?,?)",
                 (company_id, as_of, jid, rv['target_allowance'],
                  json.dumps([{k: x[k] for k in ('code', 'qty', 'cost', 'est_price', 'nrv', 'writedown')} for x in rv['items'] if x['writedown']]),
                  user['id']))
    if submit:
        submit_journal(conn, company_id, user, jid, ip)
    return {'journal_id': jid, 'adjustment': adj, 'target': rv['target_allowance']}

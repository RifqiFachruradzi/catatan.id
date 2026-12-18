"""Purchasing: purchase order -> goods receipt -> supplier invoice, with a
three-way match.

A purchase order is a commitment and does not touch the ledger. A goods
receipt is a GR journal: Dr inventory (item, quantity, warehouse) at the PO
price / Cr goods received not invoiced (account type GRNI). The supplier
invoice is a PJ journal: Dr GRNI for the quantity invoiced at the PO price,
the price difference to purchase price variance (type PURCHASE_VARIANCE),
Dr PPN Masukan / Cr accounts payable for the supplier.

The match: a receipt cannot exceed what was ordered and not yet received;
an invoice cannot exceed what was received and not yet invoiced, and its
unit price must be within the price tolerance of the PO price. Quantities
come from po_matches rows whose journals are still valid (draft, submitted
or posted, and not reversed), so voiding or reversing a receipt or an
invoice reopens the PO line."""
import datetime as dt

from db import rows, one
from ledger import (AccountingError, Book, QTY_EPS, audit, create_journal, get_setting, parse_date, submit_journal,
                    to_minor)

VALID = ("j.status IN ('DRAFT','SUBMITTED','POSTED') AND NOT EXISTS "
         "(SELECT 1 FROM journals r WHERE r.reversal_of=j.id AND r.status<>'VOID')")


def _q(x):
    return round(float(x or 0), 3)


def _acct(conn, company_id, typ, label):
    r = conn.execute("SELECT id, code FROM accounts WHERE company_id=? AND account_type=? AND is_header=0 AND is_active=1 "
                     "ORDER BY code LIMIT 1", (company_id, typ)).fetchone()
    if not r:
        raise AccountingError(f"Add an active account of type {typ} ({label}) to the chart of accounts.")
    return r[0]


def tolerance(conn, company_id):
    return float(get_setting(conn, company_id, 'po_price_tolerance_pct', '2'))


# ------------------------------------------------------------------ reading

def _matched(conn, po_ids, posted_only=False):
    """{po_line_id: {'GR': qty, 'INV': qty, 'GR_amt':, 'INV_amt':, 'INV_po_amt':}}"""
    if not po_ids:
        return {}
    ph = ','.join('?' * len(po_ids))
    st = " AND j.status='POSTED'" if posted_only else ''
    out = {}
    for r in conn.execute(
            f"SELECT m.po_line_id, m.kind, SUM(m.qty) q, SUM(m.amount) a, SUM(m.qty * pl.price) pa FROM po_matches m "
            f"JOIN journals j ON j.id=m.journal_id JOIN po_lines pl ON pl.id=m.po_line_id "
            f"WHERE pl.po_id IN ({ph}) AND {VALID}{st} GROUP BY m.po_line_id, m.kind", po_ids):
        d = out.setdefault(r['po_line_id'], {'GR': 0, 'INV': 0, 'GR_amt': 0, 'INV_amt': 0, 'INV_po_amt': 0})
        d[r['kind']] = _q(r['q'])
        d[f"{r['kind']}_amt"] = r['a']
        if r['kind'] == 'INV':
            d['INV_po_amt'] = round(r['pa'])
    return out


def _status(po, lines):
    if po['status'] in ('DRAFT', 'CANCELLED', 'CLOSED'):
        return po['status']
    ordered = sum(l['qty'] for l in lines)
    rec = sum(l['received'] for l in lines)
    inv = sum(l['invoiced'] for l in lines)
    if rec <= QTY_EPS:
        return 'APPROVED'
    if rec + QTY_EPS < ordered:
        return 'PARTIALLY_RECEIVED'
    if inv + QTY_EPS < rec:
        return 'RECEIVED'
    return 'COMPLETED'


def get_po(conn, company_id, po_id):
    po = one(conn.execute(
        "SELECT po.*, p.code partner_code, p.name partner_name, p.terms_days, w.code warehouse_code, w.name warehouse_name, "
        "cu.full_name created_by_name, au.full_name approved_by_name FROM purchase_orders po "
        "JOIN partners p ON p.id=po.partner_id LEFT JOIN warehouses w ON w.id=po.warehouse_id "
        "LEFT JOIN users cu ON cu.id=po.created_by LEFT JOIN users au ON au.id=po.approved_by "
        "WHERE po.id=? AND po.company_id=?", (po_id, company_id)))
    if not po:
        raise AccountingError("Purchase order not found.", status=404)
    lines = rows(conn.execute(
        "SELECT pl.*, i.code item_code, i.name item_name, i.unit, i.account_id FROM po_lines pl JOIN items i ON i.id=pl.item_id "
        "WHERE pl.po_id=? ORDER BY pl.line_no", (po_id,)))
    m = _matched(conn, [po_id])
    for l in lines:
        d = m.get(l['id'], {})
        l['received'], l['invoiced'] = d.get('GR', 0), d.get('INV', 0)
        l['amount'] = round(l['qty'] * l['price'])
        l['to_receive'] = _q(max(0, l['qty'] - l['received']))
        l['to_invoice'] = _q(max(0, l['received'] - l['invoiced']))
        l['invoiced_amount'] = d.get('INV_amt', 0)
        l['variance'] = d.get('INV_amt', 0) - d.get('INV_po_amt', 0)
    po['lines'] = lines
    po['total'] = sum(l['amount'] for l in lines)
    po['state'] = _status(po, lines)
    po['journals'] = rows(conn.execute(
        "SELECT DISTINCT j.id, j.number, j.date, j.journal_type, j.status, j.total, j.reference, m.kind FROM po_matches m "
        "JOIN journals j ON j.id=m.journal_id JOIN po_lines pl ON pl.id=m.po_line_id WHERE pl.po_id=? ORDER BY j.date, j.id", (po_id,)))
    po['tolerance_pct'] = tolerance(conn, company_id)
    return po


def list_pos(conn, company_id, status=None):
    pos = rows(conn.execute(
        "SELECT po.*, p.code partner_code, p.name partner_name, w.code warehouse_code FROM purchase_orders po "
        "JOIN partners p ON p.id=po.partner_id LEFT JOIN warehouses w ON w.id=po.warehouse_id WHERE po.company_id=? "
        "ORDER BY po.date DESC, po.id DESC", (company_id,)))
    if not pos:
        return []
    ids = [p['id'] for p in pos]
    ph = ','.join('?' * len(ids))
    lines = {}
    for l in rows(conn.execute(f"SELECT * FROM po_lines WHERE po_id IN ({ph})", ids)):
        lines.setdefault(l['po_id'], []).append(l)
    m = _matched(conn, ids)
    out = []
    for po in pos:
        ls = lines.get(po['id'], [])
        for l in ls:
            d = m.get(l['id'], {})
            l['received'], l['invoiced'] = d.get('GR', 0), d.get('INV', 0)
        po['total'] = sum(round(l['qty'] * l['price']) for l in ls)
        po['received_value'] = sum(round(l['received'] * l['price']) for l in ls)
        po['invoiced_value'] = sum(round(l['invoiced'] * l['price']) for l in ls)
        po['state'] = _status(po, ls)
        po['lines_count'] = len(ls)
        if status and po['state'] != status:
            continue
        out.append(po)
    return out


# ------------------------------------------------------------------ writing

def _payload(conn, company_id, body):
    date = parse_date(body.get('date')).isoformat()
    pid = body.get('partner_id')
    p = one(conn.execute("SELECT id, kind, is_active FROM partners WHERE id=? AND company_id=?", (pid, company_id)))
    if not p or p['kind'] not in ('SUPPLIER', 'BOTH'):
        raise AccountingError("Choose a supplier.")
    if not p['is_active']:
        raise AccountingError("The supplier is inactive.")
    wh = body.get('warehouse_id') or None
    if not wh:
        r = conn.execute("SELECT id FROM warehouses WHERE company_id=? AND is_default=1", (company_id,)).fetchone()
        wh = r[0] if r else None
    if not conn.execute("SELECT 1 FROM warehouses WHERE id=? AND company_id=? AND is_active=1", (wh, company_id)).fetchone():
        raise AccountingError("Invalid warehouse.")
    exp = body.get('expected_date') or None
    if exp:
        exp = parse_date(exp).isoformat()
        if exp < date:
            raise AccountingError("Expected delivery cannot be before the order date.")
    vat = body.get('vat_code') or None
    if vat and not conn.execute("SELECT 1 FROM tax_codes WHERE company_id=? AND code=? AND tax_type='PPN_IN'", (company_id, vat)).fetchone():
        raise AccountingError("Invalid PPN Masukan code.")
    lines = []
    for n, l in enumerate(body.get('lines') or [], 1):
        it = one(conn.execute("SELECT i.id, i.code, i.is_active, a.account_type FROM items i JOIN accounts a ON a.id=i.account_id "
                              "WHERE i.id=? AND i.company_id=?", (l.get('item_id'), company_id)))
        if not it or it['account_type'] != 'INVENTORY':
            raise AccountingError(f"Line {n}: choose a stock item.")
        if not it['is_active']:
            raise AccountingError(f"Line {n}: item {it['code']} is inactive.")
        try:
            q = _q(l.get('qty'))
        except (TypeError, ValueError):
            q = 0
        price = to_minor(l.get('price'))
        if q <= 0 or price <= 0:
            raise AccountingError(f"Line {n}: quantity and unit price must be positive.")
        lines.append({'item_id': it['id'], 'qty': q, 'price': price, 'description': (l.get('description') or '')[:200]})
    if not lines:
        raise AccountingError("A purchase order needs at least one line.")
    br = conn.execute("SELECT branch_id FROM warehouses WHERE id=?", (wh,)).fetchone()[0]
    return {'date': date, 'partner_id': p['id'], 'warehouse_id': wh, 'branch_id': body.get('branch_id') or br,
            'expected_date': exp, 'vat_code': vat, 'notes': (body.get('notes') or '')[:500]}, lines


def _write_lines(conn, po_id, lines):
    conn.execute("DELETE FROM po_lines WHERE po_id=?", (po_id,))
    for n, l in enumerate(lines, 1):
        conn.execute("INSERT INTO po_lines(po_id, line_no, item_id, description, qty, price) VALUES (?,?,?,?,?,?)",
                     (po_id, n, l['item_id'], l['description'], l['qty'], l['price']))


def create_po(conn, company_id, user, body, ip=None):
    h, lines = _payload(conn, company_id, body)
    d = parse_date(h['date'])
    prefix = f"PO-{d.year}{d.month:02d}"
    r = conn.execute("SELECT value FROM sequences WHERE company_id=? AND prefix=?", (company_id, prefix)).fetchone()
    val = (r[0] if r else 0) + 1
    conn.execute("INSERT INTO sequences(company_id,prefix,value) VALUES (?,?,?) ON CONFLICT(company_id,prefix) "
                 "DO UPDATE SET value=excluded.value", (company_id, prefix, val))
    number = f"{prefix}-{val:04d}"
    po_id = conn.execute(
        "INSERT INTO purchase_orders(company_id, number, date, partner_id, warehouse_id, branch_id, expected_date, vat_code, notes, "
        "created_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (company_id, number, h['date'], h['partner_id'], h['warehouse_id'], h['branch_id'], h['expected_date'], h['vat_code'],
         h['notes'], user['id'])).lastrowid
    _write_lines(conn, po_id, lines)
    audit(conn, user['id'], company_id, 'CREATE', 'purchase_order', po_id, {'number': number}, ip)
    return po_id


def update_po(conn, company_id, user, po_id, body, ip=None):
    po = get_po(conn, company_id, po_id)
    if po['status'] != 'DRAFT':
        raise AccountingError("Only draft purchase orders can be edited.", status=409)
    h, lines = _payload(conn, company_id, body)
    conn.execute("UPDATE purchase_orders SET date=?, partner_id=?, warehouse_id=?, branch_id=?, expected_date=?, vat_code=?, notes=? "
                 "WHERE id=?", (h['date'], h['partner_id'], h['warehouse_id'], h['branch_id'], h['expected_date'], h['vat_code'],
                                h['notes'], po_id))
    _write_lines(conn, po_id, lines)
    audit(conn, user['id'], company_id, 'UPDATE', 'purchase_order', po_id, {'number': po['number']}, ip)


def set_status(conn, company_id, user, po_id, action, ip=None):
    po = get_po(conn, company_id, po_id)
    if action == 'approve':
        if user['role'] not in ('admin', 'approver'):
            raise AccountingError("Only approvers can approve purchase orders.", status=403)
        if po['status'] != 'DRAFT':
            raise AccountingError("Only draft purchase orders can be approved.", status=409)
        if get_setting(conn, company_id, 'segregation_of_duties', '1') == '1' and po['created_by'] == user['id']:
            raise AccountingError("Segregation of duties: you cannot approve a purchase order you created.", status=403)
        conn.execute("UPDATE purchase_orders SET status='APPROVED', approved_by=?, approved_at=datetime('now') WHERE id=?",
                     (user['id'], po_id))
    elif action == 'cancel':
        if po['status'] not in ('DRAFT', 'APPROVED') or any(l['received'] > QTY_EPS for l in po['lines']):
            raise AccountingError("Only purchase orders with nothing received can be cancelled; close it instead.", status=409)
        conn.execute("UPDATE purchase_orders SET status='CANCELLED' WHERE id=?", (po_id,))
    elif action == 'close':
        if po['status'] != 'APPROVED':
            raise AccountingError("Only approved purchase orders can be closed.", status=409)
        if any(l['to_invoice'] > QTY_EPS for l in po['lines']):
            raise AccountingError("Goods received are still waiting for the supplier's invoice; invoice them before closing.",
                                  status=409)
        conn.execute("UPDATE purchase_orders SET status='CLOSED' WHERE id=?", (po_id,))
    else:
        raise AccountingError("Unknown action.")
    audit(conn, user['id'], company_id, action.upper(), 'purchase_order', po_id, {'number': po['number']}, ip)


def receive(conn, company_id, user, po_id, body, ip=None):
    po = get_po(conn, company_id, po_id)
    if po['status'] != 'APPROVED':
        raise AccountingError("Goods can only be received against an approved, open purchase order.", status=409)
    date = parse_date(body.get('date')).isoformat()
    if date < po['date']:
        raise AccountingError("The receipt cannot be dated before the order.")
    wh = body.get('warehouse_id') or po['warehouse_id']
    by_id = {l['id']: l for l in po['lines']}
    grni = _acct(conn, company_id, 'GRNI', 'goods received not invoiced')
    jl, matches, total = [], [], 0
    for r in body.get('lines') or []:
        l = by_id.get(int(r.get('po_line_id') or 0))
        q = _q(r.get('qty'))
        if not l or q <= 0:
            continue
        if q > l['to_receive'] + QTY_EPS:
            raise AccountingError(f"{l['item_code']}: receiving {q:g} exceeds the {l['to_receive']:g} {l['unit']} still on order.")
        amt = round(q * l['price'])
        jl.append({'account_id': l['account_id'], 'debit': amt / 100, 'item_id': l['item_id'], 'qty': q, 'warehouse_id': wh,
                   'description': f"{l['item_name']} ({q:g} x {l['price']/100:,.0f})"})
        matches.append((l['id'], q, amt, l['price']))
        total += amt
    if not jl:
        raise AccountingError("Enter the quantity received on at least one line.")
    jl.append({'account_id': grni, 'credit': total / 100, 'description': f"Barang diterima belum ditagih - {po['number']}"})
    jid = create_journal(conn, company_id, user, {
        'date': date, 'journal_type': 'GR', 'description': f"Penerimaan barang {po['number']} dari {po['partner_name']}",
        'reference': (body.get('reference') or po['number'])[:100], 'counterparty': po['partner_name'],
        'branch_id': po['branch_id'], 'lines': jl}, ip, source='PO')
    for pl_id, q, amt, price in matches:
        conn.execute("INSERT INTO po_matches(po_line_id, journal_id, kind, qty, amount, price) VALUES (?,?, 'GR', ?,?,?)",
                     (pl_id, jid, q, amt, price))
    if body.get('submit', True):
        submit_journal(conn, company_id, user, jid, ip)
    return {'journal_id': jid, 'total': total}


def invoice(conn, company_id, user, po_id, body, ip=None):
    """Supplier invoice matched to the PO and the goods received."""
    po = get_po(conn, company_id, po_id)
    if po['status'] not in ('APPROVED', 'CLOSED'):
        raise AccountingError("Invoices are matched to approved purchase orders.", status=409)
    date = parse_date(body.get('date')).isoformat()
    ref = (body.get('reference') or '').strip()
    if not ref:
        raise AccountingError("Enter the supplier's invoice number.")
    if conn.execute("SELECT 1 FROM journals j WHERE j.company_id=? AND j.partner_id=? AND j.reference=? AND j.journal_type='PJ' "
                    "AND j.status<>'VOID'", (company_id, po['partner_id'], ref[:100])).fetchone():
        raise AccountingError(f"Invoice {ref} from this supplier is already recorded (duplicate).", status=409)
    tol = tolerance(conn, company_id)
    by_id = {l['id']: l for l in po['lines']}
    grni = _acct(conn, company_id, 'GRNI', 'goods received not invoiced')
    ap = _acct(conn, company_id, 'AP', 'accounts payable')
    jl, matches, dpp, var_total, notes = [], [], 0, 0, []
    for r in body.get('lines') or []:
        l = by_id.get(int(r.get('po_line_id') or 0))
        q = _q(r.get('qty'))
        if not l or q <= 0:
            continue
        if q > l['to_invoice'] + QTY_EPS:
            raise AccountingError(f"{l['item_code']}: invoiced quantity {q:g} exceeds the {l['to_invoice']:g} {l['unit']} "
                                  f"received and not yet invoiced (three-way match).",
                                  details={'item': l['item_code'], 'to_invoice': l['to_invoice']})
        price = to_minor(r.get('price')) if r.get('price') not in (None, '') else l['price']
        if price <= 0:
            raise AccountingError(f"{l['item_code']}: unit price must be positive.")
        dev = (price - l['price']) / l['price'] * 100
        if abs(dev) > tol + 1e-9:
            raise AccountingError(f"{l['item_code']}: invoice price {price/100:,.2f} differs {dev:+.2f}% from the PO price "
                                  f"{l['price']/100:,.2f}; the tolerance is {tol:g}%. Amend the PO or ask the supplier for a "
                                  f"corrected invoice.", details={'item': l['item_code'], 'deviation_pct': round(dev, 2)})
        at_po, at_inv = round(q * l['price']), round(q * price)
        jl.append({'account_id': grni, 'debit': at_po / 100, 'description': f"{l['item_code']} {q:g} x {l['price']/100:,.0f} ({po['number']})"})
        if at_inv != at_po:
            var_total += at_inv - at_po
            notes.append(f"{l['item_code']} {dev:+.2f}%")
        matches.append((l['id'], q, at_inv, price))
        dpp += at_inv
    if not jl:
        raise AccountingError("Enter the quantity invoiced on at least one line.")
    if var_total:
        ppv = _acct(conn, company_id, 'PURCHASE_VARIANCE', 'purchase price variance')
        jl.append({'account_id': ppv, 'debit' if var_total > 0 else 'credit': abs(var_total) / 100,
                   'description': f"Selisih harga pembelian ({', '.join(notes)})"})
    vat_code = body.get('vat_code', po['vat_code'])
    vat = 0
    if vat_code:
        t = one(conn.execute("SELECT rate, dpp_factor, account_id FROM tax_codes WHERE company_id=? AND code=? AND tax_type='PPN_IN'",
                             (company_id, vat_code)))
        if not t:
            raise AccountingError("Invalid PPN Masukan code.")
        vat = to_minor(body['vat']) if body.get('vat') not in (None, '') else round(dpp * t['dpp_factor'] * t['rate'] / 100)
        if vat:
            jl.append({'account_id': t['account_id'], 'debit': vat / 100, 'description': f"PPN Masukan {vat_code}", 'tax_code': vat_code})
    jl.append({'account_id': ap, 'credit': (dpp + vat) / 100, 'partner_id': po['partner_id'], 'description': f"Faktur {ref}"})
    due = body.get('due_date') or (parse_date(date) + dt.timedelta(days=po['terms_days'] or 0)).isoformat()
    jid = create_journal(conn, company_id, user, {
        'date': date, 'journal_type': 'PJ', 'description': f"Faktur pembelian {ref} - {po['partner_name']} ({po['number']})",
        'reference': ref[:100], 'partner_id': po['partner_id'], 'due_date': due, 'branch_id': po['branch_id'], 'lines': jl}, ip, source='PO')
    for pl_id, q, amt, price in matches:
        conn.execute("INSERT INTO po_matches(po_line_id, journal_id, kind, qty, amount, price) VALUES (?,?, 'INV', ?,?,?)",
                     (pl_id, jid, q, amt, price))
    if body.get('submit', True):
        submit_journal(conn, company_id, user, jid, ip)
    return {'journal_id': jid, 'dpp': dpp, 'vat': vat, 'variance': var_total}


# ------------------------------------------------------------ GRNI report

def grni_report(conn, company_id, as_of):
    """Goods received and not yet invoiced at as_of (posted journals), by PO
    line, reconciled to the GRNI account in the General Ledger."""
    lines = rows(conn.execute(
        "SELECT pl.id, pl.qty ordered, pl.price, po.id po_id, po.number, po.date, p.name partner_name, i.code item_code, "
        "i.name item_name, i.unit FROM po_lines pl JOIN purchase_orders po ON po.id=pl.po_id JOIN partners p ON p.id=po.partner_id "
        "JOIN items i ON i.id=pl.item_id WHERE po.company_id=?", (company_id,)))
    if not lines:
        lines = []
    got = {}
    for r in conn.execute(
            f"SELECT m.po_line_id, m.kind, SUM(m.qty) q, MIN(j.date) first_date FROM po_matches m JOIN journals j ON j.id=m.journal_id "
            f"JOIN po_lines pl ON pl.id=m.po_line_id JOIN purchase_orders po ON po.id=pl.po_id WHERE po.company_id=? "
            f"AND j.status='POSTED' AND j.date<=? AND NOT EXISTS (SELECT 1 FROM journals r WHERE r.reversal_of=j.id "
            f"AND r.status='POSTED' AND r.date<=?) GROUP BY m.po_line_id, m.kind", (company_id, as_of, as_of)):
        got.setdefault(r['po_line_id'], {})[r['kind']] = (_q(r['q']), r['first_date'])
    out = []
    for l in lines:
        g = got.get(l['id'], {})
        rq, rd = g.get('GR', (0, None))
        iq = g.get('INV', (0, None))[0]
        open_q = _q(rq - iq)
        if abs(open_q) <= QTY_EPS:
            continue
        out.append({**l, 'received': rq, 'invoiced': iq, 'open_qty': open_q, 'value': round(open_q * l['price']),
                    'received_date': rd, 'days': (parse_date(as_of) - parse_date(rd)).days if rd else None})
    out.sort(key=lambda x: (x['received_date'] or '', x['number']))
    acct = conn.execute("SELECT code, name FROM accounts WHERE company_id=? AND account_type='GRNI' AND is_header=0", (company_id,)).fetchall()
    cum = Book(conn, [company_id]).cumulative(as_of)
    gl = -sum(cum.get(a['code'], 0) for a in acct)
    sub = sum(x['value'] for x in out)
    return {'as_of': as_of, 'lines': out, 'subledger': sub, 'gl_balance': gl, 'difference': gl - sub, 'ok': gl == sub,
            'accounts': [dict(a) for a in acct]}

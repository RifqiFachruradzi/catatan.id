"""Accounting engine: the Book abstraction (balances from the single source of
truth) and the journal service (double-entry validation, approval workflow,
period control, audit trail)."""
import calendar
import datetime as dt
import json
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from db import rows, one

CATEGORIES = ['ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'COGS', 'OPEX',
              'OTHER_INCOME', 'OTHER_EXPENSE', 'TAX_EXPENSE']
BS_CATS = {'ASSET', 'LIABILITY', 'EQUITY'}
IS_CATS = {'REVENUE', 'COGS', 'OPEX', 'OTHER_INCOME', 'OTHER_EXPENSE', 'TAX_EXPENSE'}

JOURNAL_TYPES = {
    'GJ': 'General Journal', 'CR': 'Cash Receipt', 'CD': 'Cash Disbursement',
    'SJ': 'Sales Journal', 'PJ': 'Purchase Journal', 'BK': 'Bank Transaction',
    'AR': 'Accounts Receivable', 'AP': 'Accounts Payable', 'FA': 'Fixed Assets',
    'IV': 'Inventory', 'GR': 'Goods Receipt', 'PY': 'Payroll Journal', 'TX': 'Tax Journal',
    'AJ': 'Adjusting Entry', 'RV': 'FX Revaluation', 'CL': 'Closing Entry', 'EL': 'Elimination Entry',
}
SYSTEM_TYPES = {'CL', 'EL', 'RV'}
# account types whose balances are kept per customer / supplier (subledger control accounts)
CONTROL_TYPES = {'AR': 'AR', 'AP': 'AP'}
INVENTORY_TYPE = 'INVENTORY'
ITEM_CATEGORIES = ('REVENUE', 'COGS')   # item tag allowed for sales/margin analysis (no stock effect)
QTY_EPS = 1e-9


class AccountingError(Exception):
    def __init__(self, message, status=400, details=None):
        super().__init__(message)
        self.status = status
        self.details = details


# --------------------------------------------------------------------- utils

def to_minor(value):
    """Parse a user amount (str/int/float) into integer minor units (x100)."""
    if value is None or value == '':
        return 0
    try:
        d = Decimal(str(value).replace(',', '').strip())
    except InvalidOperation:
        raise AccountingError(f"Invalid amount: {value!r}")
    return int((d * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def parse_date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except ValueError:
        raise AccountingError(f"Invalid date: {s!r}")


def month_end(year, month):
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def day_before(date_str):
    return (parse_date(date_str) - dt.timedelta(days=1)).isoformat()


def audit(conn, user_id, company_id, action, entity, entity_id=None, details=None, ip=None):
    conn.execute(
        "INSERT INTO audit_log(user_id, company_id, action, entity, entity_id, details, ip) VALUES (?,?,?,?,?,?,?)",
        (user_id, company_id, action, entity, str(entity_id) if entity_id is not None else None,
         json.dumps(details, default=str) if details is not None else None, ip))


def get_setting(conn, company_id, key, default=None):
    r = conn.execute("SELECT value FROM settings WHERE company_id=? AND key=?", (company_id, key)).fetchone()
    return r[0] if r else default


# ---------------------------------------------------------------------- Book

class Book:
    """A read model over POSTED journal lines for one company or a
    consolidation group. Balances are keyed by account code and are
    debit-positive (debit minus credit), in minor units."""

    def __init__(self, conn, company_ids, consolidated=False, branch_id=None, cost_center_id=None, branch_ids=None, area=None):
        self.conn = conn
        self.company_ids = list(company_ids)
        self.consolidated = consolidated
        self.branch_id = branch_id
        # branch_ids: only journals of these branches (e.g. every branch of one Business Area / Segment); None = no limit
        self.branch_ids = None if branch_ids is None else sorted(set(branch_ids))
        self.cost_center_id = cost_center_id
        self.area = area     # (business_area, segment) filter behind branch_ids: the opening balance follows it
        ph = ','.join('?' * len(self.company_ids))
        accts = rows(conn.execute(
            f"SELECT a.*, f.statement fs_statement, f.section fs_section, f.label fs_label, f.label_en fs_label_en, "
            f"f.note_no, f.sort fs_sort FROM accounts a LEFT JOIN fs_lines f ON f.key=a.fs_line "
            f"WHERE a.company_id IN ({ph}) ORDER BY a.code", self.company_ids))
        self.accounts = {}
        self._opening = {}
        for a in accts:
            code = a['code']
            if code not in self.accounts or a['company_id'] == self.company_ids[0]:
                self.accounts[code] = a
            ob = a['opening_balance'] if a['normal_balance'] == 'D' else -a['opening_balance']
            self._opening[code] = self._opening.get(code, 0) + ob
        self.go_live = min(r[0] for r in conn.execute(
            f"SELECT go_live_date FROM companies WHERE id IN ({ph})", self.company_ids))
        self._cache = {}

    # -- raw query
    def sums(self, date_from=None, date_to=None, exclude_closing=False, only_types=None):
        key = ('sums', date_from, date_to, exclude_closing, tuple(only_types or ()))
        if key in self._cache:
            return self._cache[key]
        ph = ','.join('?' * len(self.company_ids))
        sql = (f"SELECT a.code, SUM(l.debit) d, SUM(l.credit) c FROM journal_lines l "
               f"JOIN journals j ON j.id=l.journal_id JOIN accounts a ON a.id=l.account_id "
               f"WHERE j.company_id IN ({ph}) AND j.status='POSTED' ")
        params = list(self.company_ids)
        sql += "AND j.scope IN ('ENTITY','CONSOL') " if self.consolidated else "AND j.scope='ENTITY' "
        if date_from:
            sql += "AND j.date >= ? "
            params.append(date_from)
        if date_to:
            sql += "AND j.date <= ? "
            params.append(date_to)
        if exclude_closing:
            sql += "AND j.journal_type <> 'CL' "
        if only_types:
            sql += f"AND j.journal_type IN ({','.join('?' * len(only_types))}) "
            params += list(only_types)
        b_sql, b_par = self.branch_sql()
        sql += b_sql
        params += b_par
        if self.cost_center_id:
            sql += "AND l.cost_center_id = ? "
            params.append(self.cost_center_id)
        sql += "GROUP BY a.code"
        out = {r['code']: (r['d'] or 0, r['c'] or 0) for r in self.conn.execute(sql, params)}
        self._cache[key] = out
        return out

    def branch_sql(self):
        """SQL (on journals j) and parameters for the branch / Business Area / Segment filter."""
        sql, params = '', []
        if self.branch_id:
            sql += "AND j.branch_id = ? "
            params.append(self.branch_id)
        if self.branch_ids is not None:
            sql += f"AND j.branch_id IN ({','.join('?' * len(self.branch_ids))}) " if self.branch_ids else "AND 0 "
            params += self.branch_ids
        return sql, params

    def sums_by_area(self, date_from, date_to, exclude_types=()):
        """Period debit / credit per account and per Business Area + Segment of the journal's branch
        (same filters as sums). {code: [(business_area, segment, debit, credit), ...]}; None = no BA / segment."""
        ph = ','.join('?' * len(self.company_ids))
        sql = (f"SELECT a.code, b.business_area ba, b.segment seg, SUM(l.debit) d, SUM(l.credit) c FROM journal_lines l "
               f"JOIN journals j ON j.id=l.journal_id JOIN accounts a ON a.id=l.account_id LEFT JOIN branches b ON b.id=j.branch_id "
               f"WHERE j.company_id IN ({ph}) AND j.status='POSTED' AND j.date >= ? AND j.date <= ? ")
        params = list(self.company_ids) + [date_from, date_to]
        sql += "AND j.scope IN ('ENTITY','CONSOL') " if self.consolidated else "AND j.scope='ENTITY' "
        if exclude_types:
            sql += f"AND j.journal_type NOT IN ({','.join('?' * len(exclude_types))}) "
            params += list(exclude_types)
        b_sql, b_par = self.branch_sql()
        sql += b_sql
        params += b_par
        if self.cost_center_id:
            sql += "AND l.cost_center_id = ? "
            params.append(self.cost_center_id)
        sql += "GROUP BY a.code, b.business_area, b.segment ORDER BY a.code, b.business_area IS NULL, b.business_area, b.segment IS NULL, b.segment"
        out = {}
        for r in self.conn.execute(sql, params):
            out.setdefault(r['code'], []).append((r['ba'], r['seg'], r['d'] or 0, r['c'] or 0))
        return out

    def consol_sums(self, date_from, date_to):
        """Period debit / credit per account of the elimination entries (scope CONSOL) kept by these companies."""
        ph = ','.join('?' * len(self.company_ids))
        sql = (f"SELECT a.code, SUM(l.debit) d, SUM(l.credit) c FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
               f"JOIN accounts a ON a.id=l.account_id WHERE j.company_id IN ({ph}) AND j.status='POSTED' AND j.scope='CONSOL' "
               f"AND j.date >= ? AND j.date <= ? ")
        params = list(self.company_ids) + [date_from, date_to]
        b_sql, b_par = self.branch_sql()
        sql += b_sql
        params += b_par
        if self.cost_center_id:
            sql += "AND l.cost_center_id = ? "
            params.append(self.cost_center_id)
        return {r['code']: (r['d'] or 0, r['c'] or 0) for r in self.conn.execute(sql + "GROUP BY a.code", params)}

    def _filtered(self):
        return bool(self.branch_id or self.cost_center_id or self.branch_ids is not None)

    def opening_by_area(self):
        """Opening balance split per Business Area / Segment, debit +: {code: {(ba, segment): amount}}. Accounts
        without a split have one entry ('', '') with the whole opening balance."""
        if 'oba' in self._cache:
            return self._cache['oba']
        ph = ','.join('?' * len(self.company_ids))
        out = {}
        for r in self.conn.execute(
                f"SELECT a.code, a.normal_balance, o.business_area ba, o.segment sg, o.amount FROM opening_areas o "
                f"JOIN accounts a ON a.id=o.account_id WHERE o.company_id IN ({ph})", self.company_ids):
            v = r['amount'] if r['normal_balance'] == 'D' else -r['amount']
            d = out.setdefault(r['code'], {})
            d[(r['ba'], r['sg'])] = d.get((r['ba'], r['sg']), 0) + v
        for code, total in self._opening.items():
            if total and code not in out:
                out[code] = {('', ''): total}
        self._cache['oba'] = out
        return out

    def opening(self, code):
        if self.branch_id or self.cost_center_id:
            return 0
        if self.area is not None:   # Business Area / Segment filter: the opening balance of those areas
            ba, sg = self.area
            return sum(v for (a, s_), v in self.opening_by_area().get(code, {}).items()
                       if (not ba or a == ba) and (not sg or s_ == sg))
        return 0 if self._filtered() else self._opening.get(code, 0)

    def net(self, date_from, date_to, exclude_closing=False):
        return {k: d - c for k, (d, c) in self.sums(date_from, date_to, exclude_closing).items()}

    def cumulative(self, date_to, exclude_closing=False):
        """Debit-positive balance of every account as at `date_to` (inclusive),
        including COA opening balances."""
        net = self.net(None, date_to, exclude_closing)
        out = {}
        for code in self.accounts:
            out[code] = self.opening(code) + net.get(code, 0)
        return out

    def monthly(self, year, exclude_closing=True):
        key = ('monthly', year, exclude_closing)
        if key in self._cache:
            return self._cache[key]
        ph = ','.join('?' * len(self.company_ids))
        sql = (f"SELECT a.code, CAST(substr(j.date,6,2) AS INTEGER) m, SUM(l.debit)-SUM(l.credit) n "
               f"FROM journal_lines l JOIN journals j ON j.id=l.journal_id JOIN accounts a ON a.id=l.account_id "
               f"WHERE j.company_id IN ({ph}) AND j.status='POSTED' AND substr(j.date,1,4)=? ")
        params = list(self.company_ids) + [str(year)]
        sql += "AND j.scope IN ('ENTITY','CONSOL') " if self.consolidated else "AND j.scope='ENTITY' "
        if exclude_closing:
            sql += "AND j.journal_type <> 'CL' "
        b_sql, b_par = self.branch_sql()
        sql += b_sql
        params += b_par
        if self.cost_center_id:
            sql += "AND l.cost_center_id = ? "
            params.append(self.cost_center_id)
        sql += "GROUP BY a.code, m"
        out = {}
        for r in self.conn.execute(sql, params):
            out.setdefault(r['code'], [0] * 12)[r['m'] - 1] = r['n']
        self._cache[key] = out
        return out

    def postable(self):
        return [a for a in self.accounts.values() if not a['is_header']]


def signed(account, debit_positive):
    """Convert debit-positive amount into the account's normal-balance sign."""
    return debit_positive if account['normal_balance'] == 'D' else -debit_positive


# ------------------------------------------------------------- journal service

def period_status(conn, company_id, date_str):
    d = parse_date(date_str)
    r = conn.execute("SELECT status FROM periods WHERE company_id=? AND year=? AND month=?",
                     (company_id, d.year, d.month)).fetchone()
    return r[0] if r else 'OPEN'


def ensure_open(conn, company_id, date_str):
    if period_status(conn, company_id, date_str) == 'CLOSED':
        d = parse_date(date_str)
        raise AccountingError(
            f"Period {d.year}-{d.month:02d} is CLOSED. An administrator must reopen it before changes are allowed.",
            status=409)


def next_number(conn, company_id, jtype, date_str):
    d = parse_date(date_str)
    prefix = f"{jtype}-{d.year}{d.month:02d}"
    r = conn.execute("SELECT value FROM sequences WHERE company_id=? AND prefix=?", (company_id, prefix)).fetchone()
    val = (r[0] if r else 0) + 1
    conn.execute("INSERT INTO sequences(company_id,prefix,value) VALUES (?,?,?) "
                 "ON CONFLICT(company_id,prefix) DO UPDATE SET value=excluded.value", (company_id, prefix, val))
    return f"{prefix}-{val:04d}"


def normalize_lines(conn, company_id, raw_lines, rate, currency='IDR', jtype='GJ', default_partner=None):
    """Validate lines and return list of dicts in minor units (IDR + FC).
    Rules: >= 2 lines, each line one-sided and non-zero, postable active
    account of this company, total debit == total credit; AR/AP control
    accounts carry a customer/supplier; a foreign-currency account is posted
    only in its own currency (revaluation entries excepted); inventory
    accounts carry an item and a quantity (signed: + in on debit, - out on
    credit); a settlement line may name the invoice it applies to."""
    if not isinstance(raw_lines, list) or len(raw_lines) < 2:
        raise AccountingError("A journal needs at least two lines (double-entry).")
    accts = {r['id']: dict(r) for r in conn.execute(
        "SELECT id, code, name, is_header, is_active, account_type, currency, category FROM accounts WHERE company_id=?", (company_id,))}
    items = {r[0]: {'account_id': r[1], 'is_active': r[2], 'code': r[3]} for r in conn.execute(
        "SELECT id, account_id, is_active, code FROM items WHERE company_id=?", (company_id,))}
    whs = {r[0]: r[1] for r in conn.execute("SELECT id, is_active FROM warehouses WHERE company_id=?", (company_id,))}
    wh_default = conn.execute("SELECT id FROM warehouses WHERE company_id=? AND is_default=1", (company_id,)).fetchone()
    ccs = {r[0] for r in conn.execute("SELECT id FROM cost_centers WHERE company_id=?", (company_id,))}
    partners = {r[0] for r in conn.execute("SELECT id FROM partners WHERE company_id=?", (company_id,))}
    out = []
    for i, ln in enumerate(raw_lines, start=1):
        try:
            aid = int(ln.get('account_id') or 0)
        except (TypeError, ValueError):
            aid = 0
        a = accts.get(aid)
        if not a:
            raise AccountingError(f"Line {i}: account is required / not found.")
        if a['is_header']:
            raise AccountingError(f"Line {i}: {a['code']} {a['name']} is a header account and cannot be posted to.")
        if not a['is_active']:
            raise AccountingError(f"Line {i}: account {a['code']} is inactive.")
        dfc, cfc = to_minor(ln.get('debit')), to_minor(ln.get('credit'))
        if dfc < 0 or cfc < 0:
            raise AccountingError(f"Line {i}: negative amounts are not allowed; use the opposite column.")
        if dfc and cfc:
            raise AccountingError(f"Line {i}: a line cannot carry both debit and credit.")
        if not dfc and not cfc:
            raise AccountingError(f"Line {i}: amount is zero.")
        cc = ln.get('cost_center_id') or None
        if cc is not None:
            cc = int(cc)
            if cc not in ccs:
                raise AccountingError(f"Line {i}: invalid cost center.")
        acur = a.get('currency') or 'IDR'
        if acur != 'IDR' and acur != currency and jtype != 'RV':
            raise AccountingError(f"Line {i}: account {a['code']} is denominated in {acur}; post it in a {acur} journal.")
        pid = ln.get('partner_id') or None
        if pid is None and a['account_type'] in CONTROL_TYPES:
            pid = default_partner
        if pid is not None:
            try:
                pid = int(pid)
            except (TypeError, ValueError):
                pid = -1
            if pid not in partners:
                raise AccountingError(f"Line {i}: invalid customer/supplier.")
        elif a['account_type'] in CONTROL_TYPES and jtype not in SYSTEM_TYPES:
            who = 'customer' if a['account_type'] == 'AR' else 'supplier'
            raise AccountingError(f"Line {i}: {a['code']} {a['name']} is a subledger control account; choose the {who}.")
        item_id, qty = ln.get('item_id') or None, None
        is_inv = a['account_type'] == INVENTORY_TYPE
        if item_id is not None:
            try:
                item_id = int(item_id)
            except (TypeError, ValueError):
                item_id = -1
            it = items.get(item_id)
            if not it:
                raise AccountingError(f"Line {i}: invalid item.")
            if is_inv and it['account_id'] != aid:
                raise AccountingError(f"Line {i}: item {it['code']} is kept on another inventory account.")
            if not is_inv and a['category'] not in ITEM_CATEGORIES:
                raise AccountingError(f"Line {i}: items can only be tagged on inventory, revenue or cost-of-sales lines.")
            if not it['is_active'] and is_inv and dfc:
                raise AccountingError(f"Line {i}: item {it['code']} is inactive.")
        elif is_inv and jtype not in SYSTEM_TYPES:
            raise AccountingError(f"Line {i}: {a['code']} {a['name']} is an inventory account; choose the item and quantity.")
        if item_id is not None:
            raw_q = ln.get('qty')
            if raw_q in (None, '') and is_inv:
                raise AccountingError(f"Line {i}: enter the quantity (0 for a value-only adjustment).")
            try:
                q = abs(round(float(raw_q or 0), 3))
            except (TypeError, ValueError):
                raise AccountingError(f"Line {i}: quantity must be a number.")
            qty = q if dfc else -q
        wh = None
        if is_inv and item_id is not None:
            wh = ln.get('warehouse_id') or (wh_default[0] if wh_default else None)
            try:
                wh = int(wh) if wh is not None else None
            except (TypeError, ValueError):
                wh = -1
            if wh not in whs:
                raise AccountingError(f"Line {i}: invalid warehouse.")
            if not whs[wh] and dfc:
                raise AccountingError(f"Line {i}: the warehouse is inactive.")
        app_to = ln.get('applies_to') or None
        if app_to is not None:
            if a['account_type'] not in CONTROL_TYPES:
                raise AccountingError(f"Line {i}: only receivable / payable lines can be applied to an invoice.")
            try:
                app_to = int(app_to)
            except (TypeError, ValueError):
                raise AccountingError(f"Line {i}: invalid invoice reference.")
        out.append({
            'item_id': item_id, 'qty': qty, 'applies_to': app_to, 'line_no': i, 'warehouse_id': wh,
            'account_id': aid, 'cost_center_id': cc, 'partner_id': pid, 'description': (ln.get('description') or '')[:300],
            'debit_fc': dfc, 'credit_fc': cfc, 'tax_code': ln.get('tax_code') or None,
            'debit': int((Decimal(dfc) * Decimal(str(rate))).quantize(Decimal('1'), rounding=ROUND_HALF_UP)),
            'credit': int((Decimal(cfc) * Decimal(str(rate))).quantize(Decimal('1'), rounding=ROUND_HALF_UP)),
        })
    tdf, tcf = sum(l['debit_fc'] for l in out), sum(l['credit_fc'] for l in out)
    if tdf != tcf:
        raise AccountingError(
            f"Journal is not balanced: debit {tdf/100:,.2f} vs credit {tcf/100:,.2f} (difference {(tdf-tcf)/100:,.2f}).",
            details={'debit': tdf, 'credit': tcf})
    # absorb FX rounding difference into the largest line of the smaller side
    td, tc = sum(l['debit'] for l in out), sum(l['credit'] for l in out)
    if td != tc:
        diff = td - tc
        side = 'credit' if diff > 0 else 'debit'
        target = max((l for l in out if l[side]), key=lambda l: l[side])
        target[side] += abs(diff)
    return out


def get_journal(conn, company_id, jid):
    j = one(conn.execute(
        "SELECT j.*, b.name branch_name, cu.full_name created_by_name, su.full_name submitted_by_name, "
        "au.full_name approved_by_name FROM journals j LEFT JOIN branches b ON b.id=j.branch_id "
        "LEFT JOIN users cu ON cu.id=j.created_by LEFT JOIN users su ON su.id=j.submitted_by "
        "LEFT JOIN users au ON au.id=j.approved_by WHERE j.id=? AND j.company_id=?", (jid, company_id)))
    if not j:
        raise AccountingError("Journal not found.", status=404)
    j['lines'] = rows(conn.execute(
        "SELECT l.*, a.code account_code, a.name account_name, a.account_type, c.code cost_center_code, "
        "p.code partner_code, p.name partner_name, i.code item_code, i.name item_name, i.unit item_unit, "
        "aj.number applies_to_number, w.code warehouse_code "
        "FROM journal_lines l LEFT JOIN warehouses w ON w.id=l.warehouse_id JOIN accounts a ON a.id=l.account_id LEFT JOIN cost_centers c ON c.id=l.cost_center_id "
        "LEFT JOIN partners p ON p.id=l.partner_id LEFT JOIN items i ON i.id=l.item_id "
        "LEFT JOIN journals aj ON aj.id=l.applies_to WHERE l.journal_id=? ORDER BY l.line_no", (jid,)))
    p = conn.execute("SELECT code, name FROM partners WHERE id=?", (j['partner_id'],)).fetchone() if j.get('partner_id') else None
    j['partner_code'], j['partner_name'] = (p[0], p[1]) if p else (None, None)
    j['attachments'] = rows(conn.execute(
        "SELECT id, filename, mime, size, uploaded_at FROM attachments WHERE journal_id=? ORDER BY id", (jid,)))
    j['history'] = rows(conn.execute(
        "SELECT a.ts, a.action, a.details, u.full_name user FROM audit_log a LEFT JOIN users u ON u.id=a.user_id "
        "WHERE a.entity='journal' AND a.entity_id=? AND a.company_id=? ORDER BY a.id", (str(jid), company_id)))
    return j


def _write_lines(conn, jid, lines):
    conn.execute("DELETE FROM journal_lines WHERE journal_id=?", (jid,))
    for n, l in enumerate(lines, start=1):
        conn.execute(
            "INSERT INTO journal_lines(journal_id,line_no,account_id,cost_center_id,description,debit,credit,"
            "debit_fc,credit_fc,tax_code,partner_id,item_id,qty,applies_to,warehouse_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (jid, n, l['account_id'], l['cost_center_id'], l['description'], l['debit'], l['credit'],
             l['debit_fc'], l['credit_fc'], l['tax_code'], l.get('partner_id'), l.get('item_id'), l.get('qty'),
             l.get('applies_to'), l.get('warehouse_id')))
    return sum(l['debit'] for l in lines)


def _header(conn, company_id, data):
    date = parse_date(data.get('date')).isoformat()
    go_live = conn.execute("SELECT go_live_date FROM companies WHERE id=?", (company_id,)).fetchone()[0]
    if date < go_live:
        raise AccountingError(f"Date is before the company's go-live date ({go_live}); use COA opening balances.")
    jtype = (data.get('journal_type') or 'GJ').upper()
    if jtype not in JOURNAL_TYPES:
        raise AccountingError("Unknown journal type.")
    desc = (data.get('description') or '').strip()
    if not desc:
        raise AccountingError("Description is required.")
    currency = (data.get('currency') or 'IDR').upper()
    if not conn.execute("SELECT 1 FROM currencies WHERE code=?", (currency,)).fetchone():
        raise AccountingError("Unknown currency.")
    rate = 1.0 if currency == 'IDR' else float(data.get('rate') or 0)
    if rate <= 0:
        raise AccountingError("Exchange rate must be positive.")
    branch_id = data.get('branch_id') or None
    if branch_id and not conn.execute("SELECT 1 FROM branches WHERE id=? AND company_id=?",
                                      (branch_id, company_id)).fetchone():
        raise AccountingError("Invalid branch.")
    partner_id = data.get('partner_id') or None
    counterparty = (data.get('counterparty') or '').strip()
    if partner_id:
        p = conn.execute("SELECT id, name FROM partners WHERE id=? AND company_id=?", (partner_id, company_id)).fetchone()
        if not p:
            raise AccountingError("Invalid customer/supplier.")
        partner_id = p[0]
        counterparty = counterparty or p[1]
    due = data.get('due_date') or None
    if due:
        due = parse_date(due).isoformat()
        if due < date:
            raise AccountingError("Due date cannot be before the journal date.")
    return {'date': date, 'journal_type': jtype, 'description': desc[:500], 'currency': currency, 'rate': rate,
            'branch_id': branch_id, 'reference': (data.get('reference') or '')[:100],
            'counterparty': counterparty[:150], 'partner_id': partner_id, 'due_date': due,
            'counterparty_company_id': data.get('counterparty_company_id') or None}


def check_subledgers(conn, company_id, lines, date, jid=None, trusted=False):
    """Cross-journal rules: stock availability and moving-average cost of
    issues (inventory), and invoice applications (AR/AP). Reversals are
    trusted for cost and application, not for stock availability."""
    import inventory
    import subledger
    inventory.check_lines(conn, company_id, lines, date, jid, trusted)
    if not trusted:
        subledger.check_applications(conn, company_id, lines, jid)


def group_parent_check(conn, company_id):
    """Consolidation (elimination) journals are kept by the group parent: a company with subsidiaries."""
    if not conn.execute("SELECT 1 FROM companies WHERE parent_id=? AND is_active=1 AND COALESCE(entity_status,'SUBSIDIARY_DIRECT') "
                        "IN ('SUBSIDIARY_DIRECT','SUBSIDIARY_INDIRECT')", (company_id,)).fetchone():
        raise AccountingError("Jurnal eliminasi dicatat di perusahaan induk grup konsolidasi (perusahaan yang punya entitas anak).")


def _scope(conn, company_id, data, jtype, system):
    """ENTITY = the company's own books (incl. Adjustment, type AJ); CONSOL = consolidation only (Eliminasi, type EL)."""
    scope = (data.get('scope') or 'ENTITY').upper()
    if scope not in ('ENTITY', 'CONSOL'):
        raise AccountingError("Unknown journal scope.")
    if scope == 'CONSOL':
        if jtype != 'EL':
            raise AccountingError("Jurnal level konsolidasi harus bertipe EL (Eliminasi).")
        group_parent_check(conn, company_id)
    elif jtype in SYSTEM_TYPES and not system:
        raise AccountingError("Closing and FX revaluation entries are generated by the system; "
                              "elimination entries are entered on the Eliminasi page (consolidation level).")
    return scope


def create_journal(conn, company_id, user, data, ip=None, system=False, trusted=False, source=None):
    h = _header(conn, company_id, data)
    scope = _scope(conn, company_id, data, h['journal_type'], system)
    if h['journal_type'] == 'GR' and source != 'PO' and not trusted:
        raise AccountingError("Goods receipts are recorded from Purchasing, against an approved purchase order.")
    ensure_open(conn, company_id, h['date'])
    lines = normalize_lines(conn, company_id, data.get('lines'), h['rate'], h['currency'], h['journal_type'], h['partner_id'])
    check_subledgers(conn, company_id, lines, h['date'], None, trusted or system)
    number = next_number(conn, company_id, h['journal_type'], h['date'])
    cur = conn.execute(
        "INSERT INTO journals(company_id,branch_id,number,date,journal_type,scope,description,reference,counterparty,"
        "counterparty_company_id,currency,rate,status,created_by,partner_id,due_date) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'DRAFT', ?,?,?)",
        (company_id, h['branch_id'], number, h['date'], h['journal_type'], 'ENTITY',
         h['description'], h['reference'], h['counterparty'], h['counterparty_company_id'], h['currency'], h['rate'],
         user['id'], h['partner_id'], h['due_date']))
    jid = cur.lastrowid
    if scope != 'ENTITY':
        conn.execute("UPDATE journals SET scope=? WHERE id=?", (scope, jid))
    total = _write_lines(conn, jid, lines)
    conn.execute("UPDATE journals SET total=? WHERE id=?", (total, jid))
    audit(conn, user['id'], company_id, 'CREATE', 'journal', jid, {'number': number, 'total': total}, ip)
    return jid


def update_journal(conn, company_id, user, jid, data, ip=None):
    j = get_journal(conn, company_id, jid)
    if j['status'] not in ('DRAFT', 'REJECTED'):
        raise AccountingError(f"A {j['status']} journal cannot be edited. Posted journals are corrected by reversal.",
                              status=409)
    ensure_open(conn, company_id, j['date'])
    po = conn.execute("SELECT po.number FROM po_matches m JOIN po_lines pl ON pl.id=m.po_line_id JOIN purchase_orders po ON po.id=pl.po_id "
                      "WHERE m.journal_id=? LIMIT 1", (jid,)).fetchone()
    if po:
        raise AccountingError(f"This journal was generated from purchase order {po[0]}: void it and record the receipt or invoice "
                              f"again from Purchasing, so the order, the stock and the ledger stay matched.", status=409)
    h = _header(conn, company_id, data)
    if j['scope'] == 'CONSOL':   # an elimination stays an elimination
        if h['journal_type'] != 'EL':
            raise AccountingError("Jurnal level konsolidasi harus bertipe EL (Eliminasi).")
    elif h['journal_type'] in SYSTEM_TYPES or (h['journal_type'] == 'GR' and j['journal_type'] != 'GR'):
        raise AccountingError("System journal types cannot be set manually.")
    ensure_open(conn, company_id, h['date'])
    lines = normalize_lines(conn, company_id, data.get('lines'), h['rate'], h['currency'], h['journal_type'], h['partner_id'])
    check_subledgers(conn, company_id, lines, h['date'], jid, bool(j.get('reversal_of')))
    conn.execute(
        "UPDATE journals SET branch_id=?, date=?, journal_type=?, description=?, reference=?, counterparty=?, "
        "counterparty_company_id=?, currency=?, rate=?, partner_id=?, due_date=?, status='DRAFT', reject_reason=NULL "
        "WHERE id=?",
        (h['branch_id'], h['date'], h['journal_type'], h['description'], h['reference'], h['counterparty'],
         h['counterparty_company_id'], h['currency'], h['rate'], h['partner_id'], h['due_date'], jid))
    total = _write_lines(conn, jid, lines)
    conn.execute("UPDATE journals SET total=? WHERE id=?", (total, jid))
    before = {'total': j['total'], 'date': j['date'], 'description': j['description'],
              'lines': [(l['account_code'], l['debit'], l['credit']) for l in j['lines']]}
    audit(conn, user['id'], company_id, 'UPDATE', 'journal', jid, {'before': before, 'total': total}, ip)


def _assert_balanced_in_db(conn, jid):
    d, c, n = conn.execute("SELECT COALESCE(SUM(debit),0), COALESCE(SUM(credit),0), COUNT(*) FROM journal_lines "
                           "WHERE journal_id=?", (jid,)).fetchone()
    if n < 2 or d != c or d == 0:
        raise AccountingError("Journal failed the balance check (debit must equal credit).", status=409)


def submit_journal(conn, company_id, user, jid, ip=None):
    j = get_journal(conn, company_id, jid)
    if j['status'] not in ('DRAFT', 'REJECTED'):
        raise AccountingError(f"Only draft journals can be submitted (current: {j['status']}).", status=409)
    ensure_open(conn, company_id, j['date'])
    _assert_balanced_in_db(conn, jid)
    conn.execute("UPDATE journals SET status='SUBMITTED', submitted_by=?, submitted_at=datetime('now') WHERE id=?",
                 (user['id'], jid))
    audit(conn, user['id'], company_id, 'SUBMIT', 'journal', jid, {'number': j['number']}, ip)
    if get_setting(conn, company_id, 'approval_required', '1') != '1':
        _post(conn, company_id, user, jid, ip, auto=True)


def _post(conn, company_id, user, jid, ip, auto=False):
    conn.execute("UPDATE journals SET status='POSTED', approved_by=?, posted_at=datetime('now') WHERE id=?",
                 (user['id'], jid))
    audit(conn, user['id'], company_id, 'AUTO_POST' if auto else 'APPROVE_POST', 'journal', jid, None, ip)


def approve_journal(conn, company_id, user, jid, ip=None):
    if user['role'] not in ('admin', 'approver'):
        raise AccountingError("Only approvers can approve journals.", status=403)
    j = get_journal(conn, company_id, jid)
    if j['status'] != 'SUBMITTED':
        raise AccountingError("Only submitted journals can be approved.", status=409)
    if get_setting(conn, company_id, 'segregation_of_duties', '1') == '1' and j['created_by'] == user['id']:
        raise AccountingError("Segregation of duties: you cannot approve a journal you created.", status=403)
    ensure_open(conn, company_id, j['date'])
    _assert_balanced_in_db(conn, jid)
    _post(conn, company_id, user, jid, ip)


def reject_journal(conn, company_id, user, jid, reason, ip=None):
    if user['role'] not in ('admin', 'approver'):
        raise AccountingError("Only approvers can reject journals.", status=403)
    j = get_journal(conn, company_id, jid)
    if j['status'] != 'SUBMITTED':
        raise AccountingError("Only submitted journals can be rejected.", status=409)
    if not (reason or '').strip():
        raise AccountingError("A rejection reason is required.")
    conn.execute("UPDATE journals SET status='REJECTED', reject_reason=? WHERE id=?", (reason[:300], jid))
    audit(conn, user['id'], company_id, 'REJECT', 'journal', jid, {'reason': reason}, ip)


def delete_journal(conn, company_id, user, jid, ip=None):
    j = get_journal(conn, company_id, jid)
    if j['status'] not in ('DRAFT', 'REJECTED'):
        raise AccountingError("Only draft or rejected journals can be deleted; void posted ones by reversal.",
                              status=409)
    conn.execute("UPDATE journals SET status='VOID' WHERE id=?", (jid,))
    audit(conn, user['id'], company_id, 'VOID', 'journal', jid, {'number': j['number']}, ip)


def reverse_journal(conn, company_id, user, jid, date, ip=None):
    j = get_journal(conn, company_id, jid)
    if j['status'] != 'POSTED':
        raise AccountingError("Only posted journals can be reversed.", status=409)
    if j['journal_type'] in SYSTEM_TYPES and j['scope'] != 'CONSOL':
        raise AccountingError("System journals cannot be reversed manually.", status=409)
    if conn.execute("SELECT 1 FROM journals WHERE reversal_of=? AND status<>'VOID'", (jid,)).fetchone():
        raise AccountingError("This journal has already been reversed.", status=409)
    data = {
        'date': date or j['date'], 'journal_type': j['journal_type'], 'branch_id': j['branch_id'],
        'description': f"Reversal of {j['number']}: {j['description']}"[:500], 'reference': j['number'],
        'counterparty': j['counterparty'], 'currency': j['currency'], 'rate': j['rate'], 'partner_id': j['partner_id'],
        'scope': j['scope'],
        'lines': [{'account_id': l['account_id'], 'cost_center_id': l['cost_center_id'], 'partner_id': l['partner_id'],
                   'description': l['description'], 'debit': l['credit_fc'] / 100, 'credit': l['debit_fc'] / 100,
                   'item_id': l['item_id'], 'qty': abs(l['qty']) if l['qty'] is not None else None,
                   'warehouse_id': l['warehouse_id'],
                   # a reversed invoice closes itself; a reversed settlement reopens the invoice it paid
                   'applies_to': l['applies_to'] or (jid if l['account_type'] in CONTROL_TYPES else None)}
                  for l in j['lines']],
    }
    new_id = create_journal(conn, company_id, user, data, ip, trusted=True)
    conn.execute("UPDATE journals SET reversal_of=? WHERE id=?", (jid, new_id))
    audit(conn, user['id'], company_id, 'REVERSE', 'journal', jid, {'reversal_id': new_id}, ip)
    return new_id


# ---------------------------------------------------------------- closing

def close_period(conn, company_id, user, year, month, ip=None):
    if user['role'] not in ('admin', 'approver'):
        raise AccountingError("Only approvers or administrators can close periods.", status=403)
    start, end = f"{year}-{month:02d}-01", month_end(year, month).isoformat()
    pending = conn.execute(
        "SELECT COUNT(*) FROM journals WHERE company_id=? AND date BETWEEN ? AND ? AND status IN ('DRAFT','SUBMITTED')",
        (company_id, start, end)).fetchone()[0]
    if pending:
        raise AccountingError(f"{pending} draft/submitted journal(s) exist in {year}-{month:02d}. "
                              "Post, reject or void them before closing.", status=409)
    prev_open = conn.execute(
        "SELECT COUNT(*) FROM periods WHERE company_id=? AND (year*100+month) < ? AND status='OPEN'",
        (company_id, year * 100 + month)).fetchone()[0]
    if prev_open:
        raise AccountingError("Earlier periods are still open. Close periods in chronological order.", status=409)
    conn.execute("INSERT INTO periods(company_id,year,month,status,closed_by,closed_at) VALUES (?,?,?, 'CLOSED',?,datetime('now')) "
                 "ON CONFLICT(company_id,year,month) DO UPDATE SET status='CLOSED', closed_by=excluded.closed_by, "
                 "closed_at=excluded.closed_at", (company_id, year, month, user['id']))
    audit(conn, user['id'], company_id, 'CLOSE_PERIOD', 'period', f"{year}-{month:02d}", None, ip)


def reopen_period(conn, company_id, user, year, month, reason, ip=None):
    if user['role'] != 'admin':
        raise AccountingError("Only administrators can reopen a closed period.", status=403)
    if not (reason or '').strip():
        raise AccountingError("A reason is required to reopen a period (recorded in the audit trail).")
    later = conn.execute(
        "SELECT COUNT(*) FROM periods WHERE company_id=? AND (year*100+month) > ? AND status='CLOSED'",
        (company_id, year * 100 + month)).fetchone()[0]
    if later:
        raise AccountingError("Later periods are closed. Reopen in reverse chronological order.", status=409)
    conn.execute("UPDATE periods SET status='OPEN' WHERE company_id=? AND year=? AND month=?", (company_id, year, month))
    audit(conn, user['id'], company_id, 'REOPEN_PERIOD', 'period', f"{year}-{month:02d}", {'reason': reason}, ip)


def annual_closing(conn, company_id, user, year, ip=None):
    """Generate & post the closing entry: zero all P&L accounts for the year
    into Retained Earnings. Requires all 12 months closed except December
    (December is closed by this routine)."""
    if user['role'] not in ('admin', 'approver'):
        raise AccountingError("Only approvers or administrators can run annual closing.", status=403)
    if conn.execute("SELECT 1 FROM journals WHERE company_id=? AND journal_type='CL' AND status='POSTED' "
                    "AND substr(date,1,4)=?", (company_id, str(year))).fetchone():
        raise AccountingError(f"Fiscal year {year} has already been closed.", status=409)
    open_months = [m for (m,) in conn.execute(
        "SELECT month FROM periods WHERE company_id=? AND year=? AND status='OPEN' AND month<12", (company_id, year))]
    closed = {m for (m,) in conn.execute("SELECT month FROM periods WHERE company_id=? AND year=? AND status='CLOSED'",
                                         (company_id, year))}
    missing = [m for m in range(1, 12) if m not in closed]
    if open_months or missing:
        raise AccountingError(f"Close January–November {year} first (open: {sorted(set(open_months + missing))}).",
                              status=409)
    re_acct = conn.execute("SELECT id FROM accounts WHERE company_id=? AND account_type='RETAINED_EARNINGS' "
                           "AND is_header=0 ORDER BY code LIMIT 1", (company_id,)).fetchone()
    if not re_acct:
        raise AccountingError("No Retained Earnings account (type RETAINED_EARNINGS) configured.")
    pending = conn.execute(
        "SELECT COUNT(*) FROM journals WHERE company_id=? AND substr(date,1,4)=? AND status IN ('DRAFT','SUBMITTED')",
        (company_id, str(year))).fetchone()[0]
    if pending:
        raise AccountingError(f"{pending} unposted journal(s) in {year}.", status=409)
    bal = rows(conn.execute(
        "SELECT a.id, SUM(l.debit)-SUM(l.credit) n FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
        "JOIN accounts a ON a.id=l.account_id WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' "
        "AND substr(j.date,1,4)=? AND a.category IN ('REVENUE','COGS','OPEX','OTHER_INCOME','OTHER_EXPENSE','TAX_EXPENSE') "
        "GROUP BY a.id HAVING n<>0", (company_id, str(year))))
    lines, total = [], 0
    for b in bal:
        n = b['n']
        lines.append({'account_id': b['id'], 'debit': (-n / 100) if n < 0 else 0, 'credit': (n / 100) if n > 0 else 0,
                      'description': f'Closing {year}'})
        total += n
    if total:
        lines.append({'account_id': re_acct[0], 'debit': (total / 100) if total > 0 else 0,
                      'credit': (-total / 100) if total < 0 else 0, 'description': f'Net result {year} to retained earnings'})
    if len(lines) < 2:
        raise AccountingError("Nothing to close.")
    # December must be open to post, then it is closed.
    jid = create_journal(conn, company_id, user, {
        'date': f"{year}-12-31", 'journal_type': 'CL', 'description': f"Annual closing entry FY{year}",
        'reference': f"FY{year}", 'lines': lines}, ip, system=True)
    conn.execute("UPDATE journals SET status='POSTED', submitted_by=?, approved_by=?, submitted_at=datetime('now'), "
                 "posted_at=datetime('now') WHERE id=?", (user['id'], user['id'], jid))
    close_period(conn, company_id, user, year, 12, ip)
    audit(conn, user['id'], company_id, 'ANNUAL_CLOSING', 'fiscal_year', year, {'journal_id': jid, 'net': -total}, ip)
    return jid

"""Database layer: schema, connection helpers.

All monetary amounts are stored as INTEGER in minor units (sen, x100) to avoid
floating point drift. The `journal_lines` table of POSTED journals is the single
source of truth for every report in the system.
"""
import json
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.environ.get("CATATAN_DB", os.path.join(DATA_DIR, "catatan.db"))

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    legal_form TEXT DEFAULT 'PT',
    npwp TEXT,
    address TEXT,
    industry TEXT,
    functional_currency TEXT NOT NULL DEFAULT 'IDR',
    sak_framework TEXT NOT NULL DEFAULT 'SAK Indonesia',
    parent_id INTEGER REFERENCES companies(id),
    go_live_date TEXT NOT NULL DEFAULT '2025-01-01',
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS branches (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    UNIQUE(company_id, code)
);

CREATE TABLE IF NOT EXISTS cost_centers (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    UNIQUE(company_id, code)
);

CREATE TABLE IF NOT EXISTS currencies (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    rate REAL NOT NULL DEFAULT 1        -- default rate to IDR (editable per journal)
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','accountant','approver','viewer')),
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL
);

-- Financial-statement line definitions (the mapping target for accounts)
CREATE TABLE IF NOT EXISTS fs_lines (
    key TEXT PRIMARY KEY,
    statement TEXT NOT NULL CHECK (statement IN ('BS','IS')),
    section TEXT NOT NULL,      -- CA, NCA, CL, NCL, EQ, REV, COGS, OPEX, OI, OE, TAX
    label TEXT NOT NULL,
    label_en TEXT NOT NULL,
    note_no INTEGER,            -- CaLK cross reference
    sort INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN
        ('ASSET','LIABILITY','EQUITY','REVENUE','COGS','OPEX','OTHER_INCOME','OTHER_EXPENSE','TAX_EXPENSE')),
    account_type TEXT NOT NULL DEFAULT 'GENERAL',
    parent_id INTEGER REFERENCES accounts(id),
    is_header INTEGER NOT NULL DEFAULT 0,
    normal_balance TEXT NOT NULL CHECK (normal_balance IN ('D','C')),
    fs_line TEXT REFERENCES fs_lines(key),
    cf_line TEXT NOT NULL DEFAULT 'NONE',   -- CASH, OPERATING, NONCASH, INVESTING, FINANCING, NONE
    fiscal_treatment TEXT NOT NULL DEFAULT 'DEDUCTIBLE', -- DEDUCTIBLE, NON_DEDUCTIBLE, FINAL_TAXED, NON_TAXABLE, TEMPORARY
    is_related_party INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    opening_balance INTEGER NOT NULL DEFAULT 0, -- in normal-balance direction, minor units
    description TEXT,
    UNIQUE(company_id, code)
);

CREATE TABLE IF NOT EXISTS periods (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    year INTEGER NOT NULL,
    month INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','CLOSED')),
    closed_by INTEGER REFERENCES users(id),
    closed_at TEXT,
    UNIQUE(company_id, year, month)
);

CREATE TABLE IF NOT EXISTS journals (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    branch_id INTEGER REFERENCES branches(id),
    number TEXT NOT NULL,
    date TEXT NOT NULL,
    journal_type TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'ENTITY' CHECK (scope IN ('ENTITY','CONSOL')),
    description TEXT NOT NULL,
    reference TEXT,
    counterparty TEXT,
    counterparty_company_id INTEGER REFERENCES companies(id),
    currency TEXT NOT NULL DEFAULT 'IDR' REFERENCES currencies(code),
    rate REAL NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','SUBMITTED','POSTED','REJECTED','VOID')),
    total INTEGER NOT NULL DEFAULT 0,
    reversal_of INTEGER REFERENCES journals(id),
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    submitted_by INTEGER REFERENCES users(id),
    submitted_at TEXT,
    approved_by INTEGER REFERENCES users(id),
    posted_at TEXT,
    reject_reason TEXT,
    UNIQUE(company_id, number)
);
CREATE INDEX IF NOT EXISTS ix_journals_company_date ON journals(company_id, status, date);

CREATE TABLE IF NOT EXISTS journal_lines (
    id INTEGER PRIMARY KEY,
    journal_id INTEGER NOT NULL REFERENCES journals(id) ON DELETE CASCADE,
    line_no INTEGER NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    cost_center_id INTEGER REFERENCES cost_centers(id),
    description TEXT,
    debit INTEGER NOT NULL DEFAULT 0 CHECK (debit >= 0),
    credit INTEGER NOT NULL DEFAULT 0 CHECK (credit >= 0),
    debit_fc INTEGER NOT NULL DEFAULT 0,
    credit_fc INTEGER NOT NULL DEFAULT 0,
    tax_code TEXT,
    CHECK (NOT (debit > 0 AND credit > 0))
);
CREATE INDEX IF NOT EXISTS ix_lines_account ON journal_lines(account_id);
CREATE INDEX IF NOT EXISTS ix_lines_journal ON journal_lines(journal_id);

CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY,
    journal_id INTEGER NOT NULL REFERENCES journals(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    size INTEGER NOT NULL,
    data BLOB NOT NULL,
    uploaded_by INTEGER REFERENCES users(id),
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL DEFAULT (datetime('now')),
    user_id INTEGER REFERENCES users(id),
    company_id INTEGER,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT,
    details TEXT,
    ip TEXT
);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit_log(ts);

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    year INTEGER NOT NULL,
    month INTEGER NOT NULL,
    amount INTEGER NOT NULL DEFAULT 0,  -- normal-balance direction
    UNIQUE(company_id, account_id, year, month)
);

CREATE TABLE IF NOT EXISTS tax_codes (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    tax_type TEXT NOT NULL,          -- PPN_OUT, PPN_IN, PPH21, PPH23, PPH4_2, PPH22, PPH25, PPH_BADAN
    rate REAL NOT NULL,              -- percent
    dpp_factor REAL NOT NULL DEFAULT 1, -- e.g. 11/12 for DPP Nilai Lain
    account_id INTEGER REFERENCES accounts(id),
    legal_basis TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    UNIQUE(company_id, code)
);

CREATE TABLE IF NOT EXISTS ratio_config (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    formula TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT '%',
    direction TEXT NOT NULL DEFAULT 'HIGHER' CHECK (direction IN ('HIGHER','LOWER')),
    healthy REAL NOT NULL,
    attention REAL NOT NULL,
    description TEXT,
    sort INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    year INTEGER NOT NULL,
    note_no INTEGER NOT NULL,
    narrative TEXT NOT NULL,
    updated_by INTEGER REFERENCES users(id),
    updated_at TEXT,
    UNIQUE(company_id, year, note_no)
);

CREATE TABLE IF NOT EXISTS settings (
    company_id INTEGER NOT NULL REFERENCES companies(id),
    key TEXT NOT NULL,
    value TEXT,
    PRIMARY KEY (company_id, key)
);

CREATE TABLE IF NOT EXISTS sequences (
    company_id INTEGER NOT NULL,
    prefix TEXT NOT NULL,
    value INTEGER NOT NULL,
    PRIMARY KEY (company_id, prefix)
);

CREATE TABLE IF NOT EXISTS partners (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'CUSTOMER' CHECK (kind IN ('CUSTOMER','SUPPLIER','BOTH')),
    npwp TEXT,
    address TEXT,
    email TEXT,
    phone TEXT,
    terms_days INTEGER NOT NULL DEFAULT 30,
    credit_limit INTEGER NOT NULL DEFAULT 0,
    related_company_id INTEGER REFERENCES companies(id),
    is_active INTEGER NOT NULL DEFAULT 1,
    UNIQUE(company_id, code)
);

-- open items brought forward at go-live (debit-positive amounts, minor units)
CREATE TABLE IF NOT EXISTS partner_openings (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    partner_id INTEGER NOT NULL REFERENCES partners(id),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    doc_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    reference TEXT,
    amount INTEGER NOT NULL
);

-- inventory items (perpetual, moving-average cost). Stock movements are the
-- journal lines on the item's inventory account that carry item_id and qty.
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT 'PCS',
    category TEXT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    cogs_account_id INTEGER REFERENCES accounts(id),
    revenue_account_id INTEGER REFERENCES accounts(id),
    sale_price INTEGER NOT NULL DEFAULT 0,
    reorder_level REAL NOT NULL DEFAULT 0,
    opening_qty REAL NOT NULL DEFAULT 0,
    opening_value INTEGER NOT NULL DEFAULT 0,
    tax_item_code TEXT NOT NULL DEFAULT '000000',
    tax_unit_code TEXT NOT NULL DEFAULT 'UM.0018',
    is_active INTEGER NOT NULL DEFAULT 1,
    UNIQUE(company_id, code)
);

-- stock locations; go-live openings of items sit in the default warehouse
CREATE TABLE IF NOT EXISTS warehouses (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    branch_id INTEGER REFERENCES branches(id),
    is_default INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    UNIQUE(company_id, code)
);

-- purchase orders are commitments (no GL effect); receipts and supplier
-- invoices are journals linked to PO lines through po_matches
CREATE TABLE IF NOT EXISTS purchase_orders (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    number TEXT NOT NULL,
    date TEXT NOT NULL,
    partner_id INTEGER NOT NULL REFERENCES partners(id),
    warehouse_id INTEGER REFERENCES warehouses(id),
    branch_id INTEGER REFERENCES branches(id),
    expected_date TEXT,
    vat_code TEXT,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    notes TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    approved_by INTEGER REFERENCES users(id),
    approved_at TEXT,
    UNIQUE(company_id, number)
);

CREATE TABLE IF NOT EXISTS po_lines (
    id INTEGER PRIMARY KEY,
    po_id INTEGER NOT NULL REFERENCES purchase_orders(id),
    line_no INTEGER NOT NULL,
    item_id INTEGER NOT NULL REFERENCES items(id),
    description TEXT,
    qty REAL NOT NULL,
    price INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS po_matches (
    id INTEGER PRIMARY KEY,
    po_line_id INTEGER NOT NULL REFERENCES po_lines(id),
    journal_id INTEGER NOT NULL REFERENCES journals(id),
    kind TEXT NOT NULL,            -- GR (goods receipt) / INV (supplier invoice)
    qty REAL NOT NULL,
    amount INTEGER NOT NULL,       -- at PO price for GR; at invoice price for INV
    price INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS nrv_reviews (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    as_of TEXT NOT NULL,
    journal_id INTEGER REFERENCES journals(id),
    target INTEGER NOT NULL,
    details TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS fx_rates (
    currency TEXT NOT NULL REFERENCES currencies(code),
    date TEXT NOT NULL,
    rate REAL NOT NULL CHECK (rate > 0),
    source TEXT,
    PRIMARY KEY (currency, date)
);

CREATE TABLE IF NOT EXISTS fixed_assets (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    asset_account_id INTEGER NOT NULL REFERENCES accounts(id),
    accum_account_id INTEGER REFERENCES accounts(id),
    expense_account_id INTEGER REFERENCES accounts(id),
    branch_id INTEGER REFERENCES branches(id),
    cost_center_id INTEGER REFERENCES cost_centers(id),
    location TEXT,
    acquisition_date TEXT NOT NULL,
    depr_start TEXT NOT NULL,              -- YYYY-MM, first month of commercial depreciation
    cost INTEGER NOT NULL CHECK (cost > 0),
    residual INTEGER NOT NULL DEFAULT 0 CHECK (residual >= 0),
    useful_life_months INTEGER NOT NULL DEFAULT 0 CHECK (useful_life_months >= 0),
    method TEXT NOT NULL DEFAULT 'SL' CHECK (method IN ('SL','DDB','NONE')),
    opening_accum INTEGER NOT NULL DEFAULT 0,        -- accumulated depreciation at go-live (migrated assets)
    fiscal_group TEXT NOT NULL DEFAULT 'K1',
    fiscal_method TEXT NOT NULL DEFAULT 'SL' CHECK (fiscal_method IN ('SL','DDB')),
    fiscal_opening_accum INTEGER NOT NULL DEFAULT 0,
    acquisition_journal_id INTEGER REFERENCES journals(id),
    disposal_date TEXT,
    disposal_proceeds INTEGER,
    disposal_journal_id INTEGER REFERENCES journals(id),
    notes TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(company_id, code)
);

CREATE TABLE IF NOT EXISTS depreciation_runs (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    year INTEGER NOT NULL,
    month INTEGER NOT NULL,
    journal_id INTEGER NOT NULL REFERENCES journals(id),
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- per-asset depreciation booked by a journal (monthly run or disposal catch-up)
CREATE TABLE IF NOT EXISTS depreciation_entries (
    id INTEGER PRIMARY KEY,
    asset_id INTEGER NOT NULL REFERENCES fixed_assets(id),
    journal_id INTEGER NOT NULL REFERENCES journals(id),
    year INTEGER NOT NULL,
    month INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'RUN'
);
CREATE INDEX IF NOT EXISTS ix_depr_asset ON depreciation_entries(asset_id);
"""

# Columns added after the first release. Applied idempotently so existing
# databases are upgraded in place.
MIGRATIONS = [
    ('accounts', 'currency', "TEXT NOT NULL DEFAULT 'IDR'"),
    ('accounts', 'opening_balance_fc', "INTEGER NOT NULL DEFAULT 0"),
    ('journals', 'partner_id', "INTEGER REFERENCES partners(id)"),
    ('journals', 'due_date', "TEXT"),
    ('journal_lines', 'partner_id', "INTEGER REFERENCES partners(id)"),
    ('journal_lines', 'item_id', "INTEGER REFERENCES items(id)"),
    ('journal_lines', 'qty', "REAL"),
    ('journal_lines', 'applies_to', "INTEGER REFERENCES journals(id)"),
    ('journal_lines', 'warehouse_id', "INTEGER REFERENCES warehouses(id)"),
    ('companies', 'entity_status', "TEXT"),
    ('companies', 'rt', "TEXT"),
    ('companies', 'rw', "TEXT"),
    ('companies', 'kelurahan', "TEXT"),
    ('companies', 'kecamatan', "TEXT"),
    ('companies', 'address_2', "TEXT"),
    ('companies', 'founding_date', "TEXT"),
    ('companies', 'provinsi', "TEXT"),
    ('companies', 'kode_pos', "TEXT"),
    ('companies', 'akta_notaris', "TEXT"),
    ('companies', 'akta_nomor', "TEXT"),
    ('companies', 'akta_tanggal', "TEXT"),
    ('companies', 'sk_menteri_nomor', "TEXT"),
    ('companies', 'sk_menteri_tanggal', "TEXT"),
    ('companies', 'kbli_code', "TEXT"),
    ('companies', 'klu_code', "TEXT"),   # = KBLI of the main activity (PER-12/PJ/2022)
    ('companies', 'business_activities', "TEXT"),   # JSON list [{uraian, kbli}], first = main activity
    ('companies', 'company_code', "TEXT"),   # 4 digits, first digit = group level (1 parent, 2 direct, 3 indirect, 4 associate)
]


def connect(path=None):
    conn = sqlite3.connect(path or DB_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_schema(conn):
    conn.executescript(SCHEMA)
    migrate(conn)


def migrate(conn):
    for table, col, ddl in MIGRATIONS:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_lines_partner ON journal_lines(partner_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_lines_item ON journal_lines(item_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_lines_applies ON journal_lines(applies_to)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_po_matches ON po_matches(po_line_id)")
    # group status: parent, direct / indirect subsidiary, associate (backfilled from the parent link)
    conn.execute("UPDATE companies SET entity_status = CASE WHEN parent_id IS NULL THEN 'PARENT' ELSE 'SUBSIDIARY_DIRECT' END "
                 "WHERE entity_status IS NULL")
    # company code: 1000.. parent, 2000.. direct subsidiary, 3000.. indirect subsidiary, 4000.. associate (in id order)
    level = {'PARENT': 1, 'SUBSIDIARY_DIRECT': 2, 'SUBSIDIARY_INDIRECT': 3, 'ASSOCIATE': 4}
    for cid, st in conn.execute("SELECT id, COALESCE(entity_status,'PARENT') FROM companies WHERE company_code IS NULL ORDER BY id").fetchall():
        base = level.get(st, 1) * 1000
        used = {r[0] for r in conn.execute("SELECT company_code FROM companies WHERE company_code BETWEEN ? AND ?",
                                           (str(base), str(base + 999)))}
        code = next(str(n) for n in range(base, base + 1000) if str(n) not in used)
        conn.execute("UPDATE companies SET company_code=? WHERE id=?", (code, cid))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_companies_company_code ON companies(company_code)")
    # business activities (KBLI) as a list: start it from the single main-activity fields
    for r in conn.execute("SELECT id, industry, kbli_code FROM companies WHERE business_activities IS NULL "
                          "AND COALESCE(industry, kbli_code) IS NOT NULL").fetchall():
        conn.execute("UPDATE companies SET business_activities=? WHERE id=?",
                     (json.dumps([{'uraian': r[1], 'kbli': r[2]}], ensure_ascii=False), r[0]))
    # the KLU is the KBLI (PER-12/PJ/2022): drop the separate KLU kept by earlier versions
    for cid, acts in conn.execute("SELECT id, business_activities FROM companies WHERE business_activities LIKE '%\"klu%'").fetchall():
        try:
            lst = [{'uraian': a.get('uraian'), 'kbli': a.get('kbli')} for a in json.loads(acts)]
        except (ValueError, AttributeError):
            continue
        conn.execute("UPDATE companies SET business_activities=? WHERE id=?", (json.dumps(lst, ensure_ascii=False), cid))
    conn.execute("UPDATE companies SET klu_code=kbli_code WHERE klu_code IS NOT kbli_code")
    # every company has a default warehouse; stock lines without one belong to it
    for (cid,) in conn.execute("SELECT id FROM companies WHERE id NOT IN (SELECT company_id FROM warehouses)").fetchall():
        conn.execute("INSERT INTO warehouses(company_id, code, name, is_default) VALUES (?, 'WH-MAIN', 'Gudang Utama', 1)", (cid,))
    conn.execute(
        "UPDATE journal_lines SET warehouse_id=(SELECT w.id FROM warehouses w JOIN journals j ON j.company_id=w.company_id "
        "WHERE j.id=journal_lines.journal_id AND w.is_default=1) WHERE item_id IS NOT NULL AND warehouse_id IS NULL "
        "AND account_id IN (SELECT id FROM accounts WHERE account_type='INVENTORY')")


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def one(cur):
    r = cur.fetchone()
    return dict(r) if r else None


class Tx:
    """`with Tx(conn):` -> BEGIN IMMEDIATE / COMMIT / ROLLBACK."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.conn.execute("COMMIT")
        else:
            self.conn.execute("ROLLBACK")
        return False

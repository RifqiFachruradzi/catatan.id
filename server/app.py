"""catatan.id — HTTP API + static file server (Python stdlib only).

Run:  python3 server/app.py  [--port 8080] [--host 127.0.0.1]
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import assets
import psak
import calk
import exporters
import fx
import inventory
import procurement
import reports
import subledger
import taxdocs
from db import connect, init_schema, sync_fs_lines, install_coa_for_empty_companies, rows, one, Tx, BASE_DIR, DB_PATH
from ledger import (Book, AccountingError, JOURNAL_TYPES, CATEGORIES, audit, create_journal, update_journal,
                    submit_journal, approve_journal, reject_journal, delete_journal, reverse_journal, get_journal,
                    close_period, reopen_period, annual_closing, day_before, to_minor, month_end, parse_date,
                    get_setting)
from seed import seed, hash_password

WEB_DIR = os.path.join(BASE_DIR, 'web')
SESSION_HOURS = 10
MAX_BODY = 8 * 1024 * 1024
MAX_ATTACHMENT = 5 * 1024 * 1024
ALLOWED_MIME = {'application/pdf', 'image/png', 'image/jpeg', 'image/webp', 'text/csv',
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/vnd.ms-excel'}
ROLE_WRITE = ('admin', 'accountant')
ROLE_APPROVE = ('admin', 'approver')
ROLE_ADMIN = ('admin',)
ROLE_ANY = ('admin', 'accountant', 'approver', 'viewer')

# Development mode: sign in with a username only (empty password). Enabled by CATATAN_DEV=1 or --dev,
# and only ever on a loopback host (main() refuses otherwise). Never enable it in production.
DEV_MODE = os.environ.get('CATATAN_DEV') == '1'
# In development mode a request without a session is treated as this user, so the login screen is skipped.
DEV_USER = (os.environ.get('CATATAN_DEV_USER') or 'admin').strip().lower()

_login_failures = {}
_lock = threading.Lock()


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


ROUTES = []


def route(method, pattern, roles=ROLE_ANY, raw=False):
    def deco(fn):
        ROUTES.append((method, re.compile('^' + pattern + '$'), fn, roles, raw))
        return fn
    return deco


# ------------------------------------------------------------------ helpers

def q1(q, key, default=None, cast=str):
    v = q.get(key, [None])[0]
    if v in (None, ''):
        return default
    try:
        return cast(v)
    except (TypeError, ValueError):
        raise HttpError(400, f"Invalid parameter {key}")


def company_guard(conn, cid):
    c = one(conn.execute("SELECT * FROM companies WHERE id=? AND is_active=1", (cid,)))
    if not c:
        raise HttpError(404, "Company not found")
    return c


def book_for(conn, cid, q):
    # ba / seg: Business Area / Segment of the branch (Master Data Perusahaan) -> journals of all those branches
    ba, seg = (q1(q, 'ba') or '').strip(), (q1(q, 'seg') or '').strip()
    ids = None
    if ba or seg:
        sql, par = "SELECT id FROM branches WHERE company_id=?", [cid]
        if ba:
            sql += " AND business_area=?"; par.append(ba)
        if seg:
            sql += " AND segment=?"; par.append(seg)
        ids = [r[0] for r in conn.execute(sql, par)]
    return Book(conn, [cid], branch_id=q1(q, 'branch', None, int), cost_center_id=q1(q, 'cc', None, int), branch_ids=ids,
                area=(ba, seg) if ba or seg else None)


def today():
    return dt.date.today().isoformat()


def default_asof(conn, cid):
    return today()


def date_param(q, key, default):
    v = q1(q, key, default)
    return parse_date(v).isoformat()


# ------------------------------------------------------------------- auth

@route('POST', '/api/login', roles=None)
def login(ctx, body):
    username = (body.get('username') or '').strip().lower()
    password = body.get('password') or ''
    key = (username, ctx.ip)
    with _lock:
        fails = [t for t in _login_failures.get(key, []) if t > time.time() - 300]
        _login_failures[key] = fails
        if len(fails) >= 5:
            raise HttpError(429, "Too many failed attempts. Try again in 5 minutes.")
    u = one(ctx.conn.execute("SELECT * FROM users WHERE username=? AND is_active=1", (username,)))
    ok = False
    dev_login = DEV_MODE  # development mode: the password is ignored, the username alone signs in
    if u and dev_login:
        ok = True
    elif u:
        h, _ = hash_password(password, u['salt'])
        ok = hmac.compare_digest(h, u['password_hash'])
    if not ok:
        with _lock:
            _login_failures.setdefault(key, []).append(time.time())
        audit(ctx.conn, u['id'] if u else None, None, 'LOGIN_FAILED', 'user', username, None, ctx.ip)
        raise HttpError(401, "Invalid username or password.")
    token = secrets.token_urlsafe(32)
    exp = (dt.datetime.utcnow() + dt.timedelta(hours=SESSION_HOURS)).isoformat()
    ctx.conn.execute("DELETE FROM sessions WHERE expires_at < ?", (dt.datetime.utcnow().isoformat(),))
    ctx.conn.execute("INSERT INTO sessions(token,user_id,expires_at) VALUES (?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), u['id'], exp))
    audit(ctx.conn, u['id'], None, 'LOGIN_DEV' if dev_login else 'LOGIN', 'user', u['id'],
          {'dev_mode': True} if dev_login else None, ctx.ip)
    ctx.set_cookie = f"sid={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_HOURS * 3600}"
    return {'ok': True}


@route('GET', '/api/config', roles=None)
def public_config(ctx, q):
    return {'dev_mode': DEV_MODE}


@route('POST', '/api/logout')
def logout(ctx, body):
    ctx.conn.execute("DELETE FROM sessions WHERE token=?", (ctx.token_hash,))
    ctx.set_cookie = "sid=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"
    return {'ok': True}


@route('GET', '/api/me')
def me(ctx, q):
    companies = rows(ctx.conn.execute("SELECT id, code, company_code, name, parent_id, entity_status, sak_framework, functional_currency, go_live_date "
                                      "FROM companies WHERE is_active=1 ORDER BY id"))
    u = {k: ctx.user[k] for k in ('id', 'username', 'full_name', 'role')}
    return {'user': u, 'companies': companies, 'journal_types': JOURNAL_TYPES, 'categories': CATEGORIES,
            'today': today()}


@route('POST', '/api/me/password')
def change_password(ctx, body):
    old, new = body.get('old_password') or '', body.get('new_password') or ''
    h, _ = hash_password(old, ctx.user['salt'])
    if not hmac.compare_digest(h, ctx.user['password_hash']):
        raise HttpError(400, "Current password is incorrect.")
    if len(new) < 8 or not re.search(r'\d', new) or not re.search(r'[A-Za-z]', new):
        raise HttpError(400, "Password must be at least 8 characters and contain letters and digits.")
    h, s = hash_password(new)
    ctx.conn.execute("UPDATE users SET password_hash=?, salt=? WHERE id=?", (h, s, ctx.user['id']))
    audit(ctx.conn, ctx.user['id'], None, 'CHANGE_PASSWORD', 'user', ctx.user['id'], None, ctx.ip)
    return {'ok': True}


# ------------------------------------------------------------ master data

@route('GET', r'/api/c/(\d+)/lookups')
def lookups(ctx, q, cid):
    c = company_guard(ctx.conn, cid)
    conn = ctx.conn
    c = dict(c, business_activities=company_activities(c))
    return {
        'company': c,
        'branches': rows(conn.execute("SELECT * FROM branches WHERE company_id=? ORDER BY code", (cid,))),
        'cost_centers': rows(conn.execute("SELECT * FROM cost_centers WHERE company_id=? ORDER BY code", (cid,))),
        'currencies': rows(conn.execute("SELECT * FROM currencies ORDER BY code<>'IDR', code")),
        'accounts': rows(conn.execute("SELECT id, code, name, category, account_type, is_header, is_active, normal_balance, parent_id, "
                                      "currency FROM accounts WHERE company_id=? ORDER BY code", (cid,))),
        'partners': rows(conn.execute("SELECT id, code, name, kind, terms_days, credit_limit, is_active FROM partners "
                                      "WHERE company_id=? ORDER BY name", (cid,))),
        'fiscal_groups': [{'key': k, **v} for k, v in assets.FISCAL_GROUPS.items()],
        'warehouses': rows(conn.execute("SELECT id, code, name, branch_id, is_default, is_active FROM warehouses WHERE company_id=? "
                                        "ORDER BY is_default DESC, code", (cid,))),
        'items': rows(conn.execute("SELECT id, code, name, unit, category, account_id, cogs_account_id, revenue_account_id, "
                                   "sale_price, is_active FROM items WHERE company_id=? ORDER BY code", (cid,))),
        'fs_lines': rows(conn.execute("SELECT * FROM fs_lines ORDER BY sort")),
        'parent_groups': [{k: v for k, v in x.items() if k != 'root'} for x in PARENT_GROUPS],
        'tax_codes': rows(conn.execute("SELECT t.*, a.code account_code FROM tax_codes t LEFT JOIN accounts a ON a.id=t.account_id "
                                       "WHERE t.company_id=? AND t.is_active=1 ORDER BY t.code", (cid,))),
        'settings': {r['key']: r['value'] for r in conn.execute("SELECT key, value FROM settings WHERE company_id=?", (cid,))},
    }


FRAMEWORKS = ('SAK Indonesia (PSAK)', 'SAK EP (Entitas Privat)', 'SAK EMKM', 'SAK Syariah')
LEGAL_FORMS = ('PT', 'PT Tbk', 'CV', 'Firma', 'Koperasi', 'Yayasan', 'Perorangan')
COMPANY_FIELDS = ('company_code', 'name', 'legal_form', 'code', 'npwp', 'sak_framework', 'functional_currency', 'go_live_date', 'founding_date',
                  'akta_notaris', 'akta_nomor', 'akta_tanggal', 'sk_menteri_nomor', 'sk_menteri_tanggal',
                  'address', 'rt', 'rw', 'kelurahan', 'kecamatan', 'provinsi', 'kode_pos', 'address_2', 'industry', 'kbli_code',
                  'business_activities', 'entity_status', 'parent_id')
MAX_ACTIVITIES = 50
PROVINCES = ('Aceh', 'Sumatera Utara', 'Sumatera Barat', 'Riau', 'Kepulauan Riau', 'Jambi', 'Sumatera Selatan', 'Kepulauan Bangka Belitung', 'Bengkulu', 'Lampung', 'DKI Jakarta', 'Jawa Barat', 'Banten', 'Jawa Tengah', 'DI Yogyakarta', 'Jawa Timur', 'Bali', 'Nusa Tenggara Barat', 'Nusa Tenggara Timur', 'Kalimantan Barat', 'Kalimantan Tengah', 'Kalimantan Selatan', 'Kalimantan Timur', 'Kalimantan Utara', 'Sulawesi Utara', 'Gorontalo', 'Sulawesi Tengah', 'Sulawesi Barat', 'Sulawesi Selatan', 'Sulawesi Tenggara', 'Maluku', 'Maluku Utara', 'Papua', 'Papua Barat', 'Papua Barat Daya', 'Papua Tengah', 'Papua Pegunungan', 'Papua Selatan')
# KBLI 2025 (Peraturan BPS No. 7 Tahun 2025), shared with the UI as web/data/kbli2025.json. Under PER-12/PJ/2022 the tax KLU
# of a corporate taxpayer is its KBLI, so there is no separate KLU input: klu_code mirrors the KBLI of the main activity.
with open(os.path.join(WEB_DIR, 'data', 'kbli2025.json'), encoding='utf-8') as _f:
    KBLI = dict(json.load(_f)['codes'])
COMPANY_TEXT_MAX = {'address': 300, 'address_2': 300, 'kelurahan': 100, 'kecamatan': 100, 'industry': 300, 'legal_form': 30,
                    'akta_notaris': 150, 'akta_nomor': 50, 'sk_menteri_nomor': 100}
COMPANY_DATES = {'founding_date': 'Founding date', 'akta_tanggal': 'Deed of establishment date',
                 'sk_menteri_tanggal': 'Ministerial decree date'}
ENTITY_STATUS = {'PARENT': 'Induk Perusahaan', 'SUBSIDIARY_DIRECT': 'Entitas Anak Langsung (Direct Ownership)',
                 'SUBSIDIARY_INDIRECT': 'Entitas Anak Tidak Langsung (Indirect Ownership)', 'ASSOCIATE': 'Entitas Asosiasi'}
SUBSIDIARY = ('SUBSIDIARY_DIRECT', 'SUBSIDIARY_INDIRECT')
# Company Code: 4 digits whose first digit is the level of the company status in the group
CODE_LEVEL = {'PARENT': 1, 'SUBSIDIARY_DIRECT': 2, 'SUBSIDIARY_INDIRECT': 3, 'ASSOCIATE': 4}


def next_company_code(conn, status, exclude_id=None):
    """Lowest free code in the series of the status (archived companies keep theirs: codes are never reused)."""
    base = CODE_LEVEL[status] * 1000
    used = {r[0] for r in conn.execute("SELECT company_code FROM companies WHERE company_code BETWEEN ? AND ? AND id<>?",
                                       (str(base), str(base + 999), exclude_id or 0))}
    for n in range(base, base + 1000):
        if str(n) not in used:
            return str(n)
    raise HttpError(409, f"No free company code left in the {base}–{base + 999} series.")


def group_members(conn, parent):
    """Parent plus its direct and indirect subsidiaries (associates are not consolidated)."""
    ids, frontier = [parent], [parent]
    while frontier:
        ph = ','.join('?' * len(frontier))
        frontier = [r[0] for r in conn.execute(
            f"SELECT id FROM companies WHERE parent_id IN ({ph}) AND is_active=1 AND COALESCE(entity_status,'SUBSIDIARY_DIRECT') "
            f"IN ('SUBSIDIARY_DIRECT','SUBSIDIARY_INDIRECT')", frontier) if r[0] not in ids]
        ids += frontier
    return ids
def company_activities(c):
    try:
        return json.loads(c.get('business_activities') or '[]')
    except ValueError:
        return []


def _clean_activities(v):
    """Validate a list of business activities [{uraian, kbli}]; the first one is the main activity.
    KLU fields sent by older clients (klu, klu_ref) are ignored: the KLU is the KBLI."""
    if v in (None, ''):
        return []
    if not isinstance(v, list) or len(v) > MAX_ACTIVITIES:
        raise HttpError(400, f"Business activities must be a list of at most {MAX_ACTIVITIES} entries.")
    out, seen = [], set()
    for i, a in enumerate(v, 1):
        if not isinstance(a, dict) or set(a) - {'uraian', 'kbli', 'klu', 'klu_ref'}:
            raise HttpError(400, f"Business activity {i}: expected the fields uraian and kbli.")
        a = {k: (str(a.get(k)).strip() if a.get(k) not in (None, '') else None) for k in ('uraian', 'kbli')}
        if not any(a.values()):
            continue
        if a['uraian'] and len(a['uraian']) > 300:
            raise HttpError(400, f"Business activity {i}: description at most 300 characters.")
        if a['kbli'] and a['kbli'] not in KBLI:
            raise HttpError(400, f"Business activity {i}: KBLI code {a['kbli']} is not a 5-digit KBLI 2025 code (Peraturan BPS No. 7/2025).")
        if not a['kbli'] and not a['uraian']:
            raise HttpError(400, f"Business activity {i}: fill in the description or the KBLI code.")
        if a['kbli']:
            if a['kbli'] in seen:
                raise HttpError(400, f"KBLI {a['kbli']} is listed more than once.")
            seen.add(a['kbli'])
        out.append(a)
    return out


COMPANY_REQUIRED = {'company_code': 'Company code (number)', 'name': 'Legal name', 'code': 'Company code', 'sak_framework': 'Accounting framework',
                    'functional_currency': 'Functional currency', 'go_live_date': 'Go-live date', 'entity_status': 'Company status'}


@route('GET', r'/api/companies/(\d+)/next-code', roles=ROLE_ADMIN)
def suggest_company_code(ctx, q, cid):
    company_guard(ctx.conn, cid)
    status = q1(q, 'status', '')
    if status not in CODE_LEVEL:
        raise HttpError(400, "Unknown company status.")
    return {'company_code': next_company_code(ctx.conn, status, int(cid))}


@route('PUT', r'/api/companies/(\d+)', roles=ROLE_ADMIN)
def update_company(ctx, body, cid):
    """Partial update: only the fields sent change; an empty value clears an optional field."""
    conn = ctx.conn
    c = company_guard(conn, cid)
    unknown = sorted(set(body) - set(COMPANY_FIELDS))
    if unknown:   # never drop a field silently: the client and the server must agree on the profile fields
        raise HttpError(400, f"Unknown company field(s): {', '.join(unknown)}.")
    new = {}
    for f in COMPANY_FIELDS:
        if f not in body:
            continue
        v = body[f]
        v = v.strip() if isinstance(v, str) else v
        if v in (None, ''):
            if f in COMPANY_REQUIRED:
                raise HttpError(400, f"{COMPANY_REQUIRED[f]} is required and cannot be deleted.")
            v = None
        new[f] = v
    if not new:
        raise HttpError(400, "Nothing to change.")
    for f, n in COMPANY_TEXT_MAX.items():
        if new.get(f) and len(new[f]) > n:
            raise HttpError(400, f"{f.replace('_', ' ').capitalize()}: at most {n} characters.")
    for f in ('rt', 'rw'):
        if new.get(f) is not None:
            if not re.fullmatch(r'\d{1,3}', str(new[f])):
                raise HttpError(400, f"{f.upper()} must be 1–3 digits (e.g. 005).")
            new[f] = str(new[f]).zfill(3)
    if new.get('provinsi') and new['provinsi'] not in PROVINCES:
        raise HttpError(400, "Choose one of the 38 provinces of Indonesia.")
    if new.get('kode_pos') is not None and not re.fullmatch(r'\d{5}', str(new['kode_pos'])):
        raise HttpError(400, "Postal code (kode pos) must be 5 digits.")
    if new.get('kbli_code') is not None:
        new['kbli_code'] = str(new['kbli_code']).strip()
    # business activities: a list whose first entry is the main activity, mirrored in industry / kbli_code (and klu_code = KBLI)
    legacy = {'industry': 'uraian', 'kbli_code': 'kbli'}
    if 'business_activities' in new or any(f in new for f in legacy):
        if 'business_activities' in new:
            acts = _clean_activities(new['business_activities'])
        else:   # an older client sets the main activity only
            acts = company_activities(c)
            first = dict(acts[0]) if acts else {'uraian': None, 'kbli': None}
            for f, k in legacy.items():
                if f in new:
                    first[k] = new[f]
            acts = _clean_activities([first] + acts[1:])
        new['business_activities'] = json.dumps(acts, ensure_ascii=False) if acts else None
        for f, k in legacy.items():
            new[f] = acts[0][k] if acts else None
        new['klu_code'] = new['kbli_code']   # KLU = KBLI (PER-12/PJ/2022)
    for f, label in COMPANY_DATES.items():
        if new.get(f):
            try:
                d_ = dt.date.fromisoformat(new[f])
            except ValueError:
                raise HttpError(400, f"{label} must be a valid date.")
            if d_.isoformat() > today():
                raise HttpError(400, f"{label} cannot be in the future.")
            new[f] = d_.isoformat()
    akta = new.get('akta_tanggal', c.get('akta_tanggal'))
    sk = new.get('sk_menteri_tanggal', c.get('sk_menteri_tanggal'))
    if akta and sk and sk < akta:
        raise HttpError(400, "The ministerial decree (pengesahan) cannot be dated before the deed of establishment it approves.")
    n_journals = conn.execute("SELECT COUNT(*) FROM journals WHERE company_id=?", (cid,)).fetchone()[0]
    if 'name' in new:
        new['name'] = new['name'][:160]
    if new.get('legal_form') and new['legal_form'] not in LEGAL_FORMS:
        raise HttpError(400, f"Legal form must be one of: {', '.join(LEGAL_FORMS)}.")
    if 'code' in new:
        new['code'] = new['code'].upper()
        if not re.fullmatch(r'[A-Z0-9]{2,10}', new['code']):
            raise HttpError(400, "Company code: 2–10 letters or digits.")
        if conn.execute("SELECT 1 FROM companies WHERE code=? AND id<>?", (new['code'], cid)).fetchone():
            raise HttpError(409, f"Company code {new['code']} is already used by another company.")
    if new.get('npwp'):
        digits = re.sub(r'\D', '', new['npwp'])
        if len(digits) not in (15, 16):
            raise HttpError(400, "NPWP must have 15 digits (old format) or 16 digits (NIK / new format).")
    if 'sak_framework' in new and new['sak_framework'] not in FRAMEWORKS:
        raise HttpError(400, "Unknown SAK framework.")
    if 'functional_currency' in new and new['functional_currency'] != c['functional_currency']:
        if not conn.execute("SELECT 1 FROM currencies WHERE code=?", (new['functional_currency'],)).fetchone():
            raise HttpError(400, "Unknown currency.")
        if n_journals:
            raise HttpError(409, f"The functional currency cannot change: the company already has {n_journals} journals "
                                 f"recorded in {c['functional_currency']}. Changing it would restate every balance.")
    if 'go_live_date' in new and new['go_live_date'] != c['go_live_date']:
        try:
            new['go_live_date'] = dt.date.fromisoformat(new['go_live_date']).isoformat()
        except ValueError:
            raise HttpError(400, "Go-live date must be a valid date.")
        if n_journals:
            raise HttpError(409, f"The go-live date cannot change: opening balances are stated at {c['go_live_date']} and "
                                 f"{n_journals} journals are recorded after it.")
    if 'entity_status' in new and new['entity_status'] not in ENTITY_STATUS:
        raise HttpError(400, "Unknown company status.")
    status = new.get('entity_status', c.get('entity_status') or ('PARENT' if not c['parent_id'] else 'SUBSIDIARY_DIRECT'))
    parent_id = new['parent_id'] if 'parent_id' in new else c['parent_id']
    if status == 'PARENT':
        parent_id = None
    elif parent_id in (None, ''):
        raise HttpError(400, f"{ENTITY_STATUS[status]}: choose its {'investor' if status == 'ASSOCIATE' else 'parent company'}.")
    if parent_id is not None:
        try:
            parent_id = int(parent_id)
        except (TypeError, ValueError):
            raise HttpError(400, "Invalid parent company.")
        par = one(conn.execute("SELECT id, code, parent_id, entity_status FROM companies WHERE id=? AND is_active=1", (parent_id,)))
        if not par or parent_id == cid:
            raise HttpError(400, "Choose another existing company as parent.")
        pst = par['entity_status'] or ('PARENT' if not par['parent_id'] else 'SUBSIDIARY_DIRECT')
        if status == 'SUBSIDIARY_DIRECT' and pst != 'PARENT':
            raise HttpError(400, f"A direct subsidiary is owned by the parent company; {par['code']} is not a parent.")
        if status == 'SUBSIDIARY_INDIRECT' and pst != 'SUBSIDIARY_DIRECT':
            raise HttpError(400, f"An indirect subsidiary is owned through a direct subsidiary; {par['code']} is not one.")
        if status == 'ASSOCIATE' and pst == 'ASSOCIATE':
            raise HttpError(400, "The investor of an associate cannot itself be an associate.")
    old_status = c.get('entity_status') or ('PARENT' if not c['parent_id'] else 'SUBSIDIARY_DIRECT')
    subs = conn.execute("SELECT code, entity_status FROM companies WHERE parent_id=? AND is_active=1 AND id<>? AND "
                        "COALESCE(entity_status,'SUBSIDIARY_DIRECT') IN ('SUBSIDIARY_DIRECT','SUBSIDIARY_INDIRECT')", (cid, cid)).fetchall()
    if subs and status != old_status:
        raise HttpError(409, f"{c['code']} owns subsidiaries ({', '.join(r[0] for r in subs)}); reassign them before changing its status.")
    if status != old_status or 'entity_status' in new:
        new['entity_status'] = status
    lvl = CODE_LEVEL[status]
    if 'company_code' in new:
        cc = str(new['company_code']).strip()
        if not re.fullmatch(r'[1-9]\d{3}', cc):
            raise HttpError(400, "Company Code must be 4 digits (e.g. 1000).")
        if int(cc[0]) != lvl:
            raise HttpError(400, f"Company Code for status {ENTITY_STATUS[status]} must be in the {lvl}000–{lvl}999 series "
                                 f"(1xxx parent, 2xxx direct subsidiary, 3xxx indirect subsidiary, 4xxx associate).")
        if conn.execute("SELECT 1 FROM companies WHERE company_code=? AND id<>?", (cc, cid)).fetchone():
            raise HttpError(409, f"Company Code {cc} is already used by another company (archived companies keep their code).")
        new['company_code'] = cc
    elif not (c.get('company_code') or '').startswith(str(lvl)):
        new['company_code'] = next_company_code(conn, status, cid)   # status changed level: take the next code of the new series
    if parent_id != c['parent_id'] or 'parent_id' in new:
        new['parent_id'] = parent_id
    before = {f: c.get(f) for f in new}
    conn.execute(f"UPDATE companies SET {', '.join(f + '=?' for f in new)} WHERE id=?", (*new.values(), cid))
    audit(conn, ctx.user['id'], cid, 'UPDATE', 'company', cid, {'before': before, 'after': new}, ctx.ip)
    return {'ok': True, 'changed': list(new)}


@route('DELETE', r'/api/companies/(\d+)', roles=ROLE_ADMIN)
def delete_company(ctx, body, cid):
    """Archive the company (soft delete). Its books are kept: accounting records must be retained (UU KUP: 10 years),
    and the audit trail must stay readable. It disappears from every menu and from consolidation."""
    conn = ctx.conn
    c = company_guard(conn, cid)
    if ((body or {}).get('confirm') or '').strip().upper() != c['code']:
        raise HttpError(400, f"Type the company code {c['code']} to confirm.")
    if conn.execute("SELECT COUNT(*) FROM companies WHERE is_active=1").fetchone()[0] <= 1:
        raise HttpError(409, "This is the only active company; it cannot be deleted.")
    subs = [r[0] for r in conn.execute("SELECT code FROM companies WHERE parent_id=? AND is_active=1", (cid,))]
    if subs:
        raise HttpError(409, f"{c['code']} is the parent or investor of {', '.join(subs)}; change their status or delete them first.")
    pending = conn.execute("SELECT COUNT(*) FROM journals WHERE company_id=? AND status IN ('DRAFT','SUBMITTED')", (cid,)).fetchone()[0]
    if pending:
        raise HttpError(409, f"{pending} journals are still in draft or awaiting approval; post, reject or void them first.")
    n = conn.execute("SELECT COUNT(*) FROM journals WHERE company_id=?", (cid,)).fetchone()[0]
    conn.execute("UPDATE companies SET is_active=0 WHERE id=?", (cid,))
    audit(conn, ctx.user['id'], cid, 'DELETE', 'company', cid, {'code': c['code'], 'name': c['name'], 'journals_kept': n,
                                                                'mode': 'archived'}, ctx.ip)
    return {'ok': True, 'archived': True, 'journals_kept': n}


@route('POST', r'/api/c/(\d+)/(branches|cost_centers)', roles=ROLE_ADMIN)
def add_dimension(ctx, body, cid, table):
    company_guard(ctx.conn, cid)
    code, name = (body.get('code') or '').strip().upper(), (body.get('name') or '').strip()
    if not code or not name or len(code) > 12:
        raise HttpError(400, "Code (max 12) and name are required.")
    if ctx.conn.execute(f"SELECT 1 FROM {table} WHERE company_id=? AND code=?", (cid, code)).fetchone():
        raise HttpError(409, f"Code {code} already exists.")
    new = ctx.conn.execute(f"INSERT INTO {table}(company_id,code,name) VALUES (?,?,?)", (cid, code, name[:120])).lastrowid
    extra = _branch_extra(body) if table == 'branches' else {}
    if extra:
        ctx.conn.execute("UPDATE branches SET business_area=?, segment=? WHERE id=?", (extra['business_area'], extra['segment'], new))
    audit(ctx.conn, ctx.user['id'], cid, 'CREATE', table, new, {'code': code, 'name': name, **extra}, ctx.ip)
    return {'id': new}


def _branch_extra(body, old=None):
    """Business Area (BA, e.g. 1100) and Segment (e.g. Rental) of a branch; both optional."""
    def g(k, n):
        v = body.get(k) if k in body else (old[k] if old else None)
        v = (str(v).strip() if v is not None else '')[:n]
        return v or None
    ba, seg = g('business_area', 12), g('segment', 60)
    if ba:
        ba = ba.upper()
    return {'business_area': ba, 'segment': seg}


DIM_LABEL = {'branches': 'branch', 'cost_centers': 'cost center'}
DIM_USES = {   # where a branch / cost center may be referenced: (table, column, what)
    'branches': [('journals', 'branch_id', 'journals'), ('warehouses', 'branch_id', 'warehouses'),
                 ('purchase_orders', 'branch_id', 'purchase orders'), ('fixed_assets', 'branch_id', 'fixed assets')],
    'cost_centers': [('journal_lines', 'cost_center_id', 'journal lines'), ('fixed_assets', 'cost_center_id', 'fixed assets')],
}


def _dimension(conn, cid, table, did):
    r = one(conn.execute(f"SELECT * FROM {table} WHERE id=? AND company_id=?", (did, cid)))
    if not r:
        raise HttpError(404, f"{DIM_LABEL[table].capitalize()} not found.")
    return r


@route('PUT', r'/api/c/(\d+)/(branches|cost_centers)/(\d+)', roles=ROLE_ADMIN)
def update_dimension(ctx, body, cid, table, did):
    company_guard(ctx.conn, cid)
    old = _dimension(ctx.conn, cid, table, did)
    code = (body.get('code') if body.get('code') is not None else old['code']).strip().upper()
    name = (body.get('name') if body.get('name') is not None else old['name']).strip()
    if not code or not name or len(code) > 12:
        raise HttpError(400, "Code (max 12) and name are required.")
    if ctx.conn.execute(f"SELECT 1 FROM {table} WHERE company_id=? AND code=? AND id<>?", (cid, code, did)).fetchone():
        raise HttpError(409, f"Code {code} already exists.")
    ctx.conn.execute(f"UPDATE {table} SET code=?, name=? WHERE id=?", (code, name[:120], did))
    before, after = {'code': old['code'], 'name': old['name']}, {'code': code, 'name': name}
    if table == 'branches':
        extra = _branch_extra(body, old)
        ctx.conn.execute("UPDATE branches SET business_area=?, segment=? WHERE id=?", (extra['business_area'], extra['segment'], did))
        before.update(business_area=old['business_area'], segment=old['segment'])
        after.update(extra)
    audit(ctx.conn, ctx.user['id'], cid, 'UPDATE', table, did, {'before': before, 'after': after}, ctx.ip)
    return {'ok': True}


@route('DELETE', r'/api/c/(\d+)/(branches|cost_centers)/(\d+)', roles=ROLE_ADMIN)
def delete_dimension(ctx, q, cid, table, did):
    company_guard(ctx.conn, cid)
    old = _dimension(ctx.conn, cid, table, did)
    used = []
    for t, col, what in DIM_USES[table]:
        n = ctx.conn.execute(f"SELECT COUNT(*) FROM {t} WHERE {col}=?", (did,)).fetchone()[0]
        if n:
            used.append(f"{n} {what}")
    if used:
        raise HttpError(409, f"{DIM_LABEL[table].capitalize()} {old['code']} is in use ({', '.join(used)}) and cannot be deleted. "
                             f"The audit trail needs it; rename it instead.")
    ctx.conn.execute(f"DELETE FROM {table} WHERE id=?", (did,))
    audit(ctx.conn, ctx.user['id'], cid, 'DELETE', table, did, {'code': old['code'], 'name': old['name']}, ctx.ip)
    return {'ok': True}


def _rate(v):
    try:
        rate = float(v)
    except (TypeError, ValueError):
        rate = 0
    if rate <= 0:
        raise HttpError(400, "Rate must be positive.")
    return rate


@route('POST', r'/api/currencies', roles=ROLE_ADMIN)
def add_currency(ctx, body):
    code = (body.get('code') or '').strip().upper()
    name = (body.get('name') or '').strip()
    if not re.fullmatch(r'[A-Z]{3}', code) or not name:
        raise HttpError(400, "Enter a 3-letter ISO code (e.g. SGD) and a name.")
    rate = _rate(body.get('rate'))
    if ctx.conn.execute("SELECT 1 FROM currencies WHERE code=?", (code,)).fetchone():
        raise HttpError(409, f"Currency {code} already exists.")
    ctx.conn.execute("INSERT INTO currencies(code, name, rate) VALUES (?,?,?)", (code, name[:60], rate))
    audit(ctx.conn, ctx.user['id'], None, 'CREATE', 'currency', code, {'name': name, 'rate': rate}, ctx.ip)
    return {'code': code}


@route('PUT', r'/api/currencies/([A-Z]{3})', roles=ROLE_ADMIN)
def update_currency(ctx, body, code):
    old = one(ctx.conn.execute("SELECT * FROM currencies WHERE code=?", (code,)))
    if not old:
        raise HttpError(404, "Currency not found.")
    name = (body.get('name') if body.get('name') is not None else old['name']).strip()
    rate = _rate(body.get('rate')) if body.get('rate') not in (None, '') else old['rate']
    if not name:
        raise HttpError(400, "Name is required.")
    if code == 'IDR' and rate != 1:
        raise HttpError(400, "IDR is the functional currency; its rate is always 1.")
    ctx.conn.execute("UPDATE currencies SET name=?, rate=? WHERE code=?", (name[:60], rate, code))
    audit(ctx.conn, ctx.user['id'], None, 'UPDATE', 'currency', code,
          {'before': {'name': old['name'], 'rate': old['rate']}, 'after': {'name': name, 'rate': rate}}, ctx.ip)
    return {'ok': True}


@route('DELETE', r'/api/currencies/([A-Z]{3})', roles=ROLE_ADMIN)
def delete_currency(ctx, q, code):
    old = one(ctx.conn.execute("SELECT * FROM currencies WHERE code=?", (code,)))
    if not old:
        raise HttpError(404, "Currency not found.")
    if code == 'IDR' or ctx.conn.execute("SELECT 1 FROM companies WHERE functional_currency=?", (code,)).fetchone():
        raise HttpError(409, f"{code} is a functional currency and cannot be deleted.")
    used = [f"{n} {what}" for n, what in (
        (ctx.conn.execute("SELECT COUNT(*) FROM journals WHERE currency=?", (code,)).fetchone()[0], 'journals'),
        (ctx.conn.execute("SELECT COUNT(*) FROM accounts WHERE currency=?", (code,)).fetchone()[0], 'accounts')) if n]
    if used:
        raise HttpError(409, f"Currency {code} is in use ({', '.join(used)}) and cannot be deleted.")
    ctx.conn.execute("DELETE FROM fx_rates WHERE currency=?", (code,))
    ctx.conn.execute("DELETE FROM currencies WHERE code=?", (code,))
    audit(ctx.conn, ctx.user['id'], None, 'DELETE', 'currency', code, {'name': old['name'], 'rate': old['rate']}, ctx.ip)
    return {'ok': True}


# ---------------------------------------------------------------- COA

@route('GET', r'/api/c/(\d+)/accounts')
def list_accounts(ctx, q, cid):
    company_guard(ctx.conn, cid)
    as_of = date_param(q, 'as_of', today())
    book = Book(ctx.conn, [cid])
    bal = book.cumulative(as_of)
    accts = rows(ctx.conn.execute(
        "SELECT a.*, p.code parent_code, f.label fs_label, f.label_en fs_label_en, f.statement fs_statement, "
        "(SELECT COUNT(*) FROM journal_lines l WHERE l.account_id=a.id) usage "
        "FROM accounts a LEFT JOIN accounts p ON p.id=a.parent_id LEFT JOIN fs_lines f ON f.key=a.fs_line "
        "WHERE a.company_id=? ORDER BY a.code", (cid,)))
    by_id = {a['id']: a for a in accts}
    for a in accts:
        a['balance'] = bal.get(a['code'], 0) if not a['is_header'] else 0
    # roll-up header balances and levels
    for a in sorted(accts, key=lambda x: -len(x['code'])):
        pass
    def level(a):
        n, p = 0, a['parent_id']
        while p and n < 10:
            n += 1
            p = by_id[p]['parent_id'] if p in by_id else None
        return n
    for a in accts:
        a['level'] = level(a)
    for a in accts:
        if not a['is_header']:
            p = a['parent_id']
            while p and p in by_id:
                by_id[p]['balance'] += a['balance']
                p = by_id[p]['parent_id']
    ob_total = sum((a['opening_balance'] if a['normal_balance'] == 'D' else -a['opening_balance']) for a in accts if not a['is_header'])
    from ledger import period_status
    go_live = ctx.conn.execute("SELECT go_live_date FROM companies WHERE id=?", (cid,)).fetchone()[0]
    return {'as_of': as_of, 'accounts': accts, 'opening_difference': ob_total, 'go_live_date': go_live,
            'opening_locked': period_status(ctx.conn, cid, go_live) == 'CLOSED'}


# Standard parent groups offered in the COA form. Choosing one that the company does not have yet creates its
# header account (and, for assets and liabilities, the top-level header above it) on save.
PARENT_GROUPS = [
    {'key': 'A', 'code': '100-000-000-0000', 'name': 'Aset', 'category': 'ASSET', 'root': None},
    {'key': 'CA', 'code': '100-100-000-0000', 'name': 'Aset Lancar', 'category': 'ASSET', 'root': ('100-000-000-0000', 'Aset')},
    {'key': 'NCA', 'code': '100-200-000-0000', 'name': 'Aset Tidak Lancar', 'category': 'ASSET', 'root': ('100-000-000-0000', 'Aset')},
    {'key': 'L', 'code': '200-000-000-0000', 'name': 'Liabilitas', 'category': 'LIABILITY', 'root': None},
    {'key': 'CL', 'code': '200-100-000-0000', 'name': 'Liabilitas Jangka Pendek', 'category': 'LIABILITY', 'root': ('200-000-000-0000', 'Liabilitas')},
    {'key': 'NCL', 'code': '200-200-000-0000', 'name': 'Liabilitas Jangka Panjang', 'category': 'LIABILITY', 'root': ('200-000-000-0000', 'Liabilitas')},
    {'key': 'EQ', 'code': '300-000-000-0000', 'name': 'Ekuitas', 'category': 'EQUITY', 'root': None},
    {'key': 'REV', 'code': '400-000-000-0000', 'name': 'Pendapatan', 'category': 'REVENUE', 'root': None},
    {'key': 'COGS', 'code': '500-000-000-0000', 'name': 'Beban Pokok Pendapatan', 'category': 'COGS', 'root': None},
    {'key': 'OPEX', 'code': '600-000-000-0000', 'name': 'Beban Usaha', 'category': 'OPEX', 'root': None},
    {'key': 'OI', 'code': '700-000-000-0000', 'name': 'Pendapatan Lain-lain', 'category': 'OTHER_INCOME', 'root': None},
    {'key': 'OE', 'code': '800-000-000-0000', 'name': 'Beban Lain-lain', 'category': 'OTHER_EXPENSE', 'root': None},
    {'key': 'TAX', 'code': '900-000-000-0000', 'name': 'Beban Pajak Penghasilan', 'category': 'TAX_EXPENSE', 'root': None},
]


# Group Akun: the five groups the COA form offers, each covering one or more categories.
ACCOUNT_GROUP = {'ASSET': 'Aset', 'LIABILITY': 'Liabilitas', 'EQUITY': 'Ekuitas', 'REVENUE': 'Pendapatan', 'OTHER_INCOME': 'Pendapatan',
                 'COGS': 'Beban', 'OPEX': 'Beban', 'OTHER_EXPENSE': 'Beban', 'TAX_EXPENSE': 'Beban'}


def _header_account(conn, cid, code, name, category, parent_id=None):
    """Return the id of header account `code`, creating it when the company does not have it yet."""
    r = conn.execute("SELECT id, is_header, category FROM accounts WHERE company_id=? AND code=?", (cid, code)).fetchone()
    if r:
        if not r['is_header'] or r['category'] != category:
            raise HttpError(400, f"Account {code} already exists and is not a {category} header account.")
        return r['id']
    nb = 'D' if category in ('ASSET', 'COGS', 'OPEX', 'OTHER_EXPENSE', 'TAX_EXPENSE') else 'C'
    return conn.execute("INSERT INTO accounts(company_id, code, name, category, parent_id, is_header, normal_balance, cf_line, fiscal_treatment) "
                        "VALUES (?,?,?,?,?,1,?,'NONE','NONE')", (cid, code, name, category, parent_id, nb)).lastrowid


def _resolve_parent_group(conn, cid, key, category):
    grp = next((x for x in PARENT_GROUPS if x['key'] == key), None)
    if not grp:
        raise HttpError(400, "Unknown parent group.")
    # The account must sit in the same Group Akun as the parent (e.g. an Other Expenses account under Beban Usaha is fine).
    if ACCOUNT_GROUP[grp['category']] != ACCOUNT_GROUP.get(category):
        raise HttpError(400, f"Parent {grp['name']} belongs to Group Akun {ACCOUNT_GROUP[grp['category']]}, "
                             f"but the account is {ACCOUNT_GROUP.get(category, category)}.")
    root = _header_account(conn, cid, *grp['root'], grp['category']) if grp['root'] else None
    return _header_account(conn, cid, grp['code'], grp['name'], grp['category'], root)


def _account_payload(conn, cid, body, existing=None):
    def g(k, default=None):
        return body.get(k) if k in body else (existing[k] if existing else default)
    # Account numbers are 13 digits, formatted 000-000-000-0000; the digits alone are accepted and get the dashes added.
    # An existing account keeps an older-format code as long as the code is not changed.
    raw = str(g('code') or '').strip()
    digits = re.sub(r'\D', '', raw)
    if existing and raw == existing['code']:
        code = raw
    elif len(digits) == 13 and re.match(r'^[\d\-\s]*$', raw):
        code = f"{digits[:3]}-{digits[3:6]}-{digits[6:9]}-{digits[9:]}"
    else:
        raise HttpError(400, "Account code must be 13 digits, formatted 000-000-000-0000.")
    name = (g('name') or '').strip()
    if not name:
        raise HttpError(400, "Account name is required.")
    cat = g('category')
    if cat not in CATEGORIES:
        raise HttpError(400, "Invalid category.")
    nb = g('normal_balance') or ('D' if cat in ('ASSET', 'COGS', 'OPEX', 'OTHER_EXPENSE', 'TAX_EXPENSE') else 'C')
    if nb not in ('D', 'C'):
        raise HttpError(400, "Normal balance must be D or C.")
    parent = g('parent_id') or None
    if isinstance(parent, str) and parent.startswith('grp:'):
        parent = _resolve_parent_group(conn, cid, parent[4:], cat)
    if parent:
        p = conn.execute("SELECT id, is_header FROM accounts WHERE id=? AND company_id=?", (parent, cid)).fetchone()
        if not p or not p['is_header']:
            raise HttpError(400, "Parent must be a header account of this company.")
        if existing and int(parent) == existing['id']:
            raise HttpError(400, "An account cannot be its own parent.")
    is_header = 1 if g('is_header') else 0
    fs_line = g('fs_line') or None
    if fs_line:
        f = conn.execute("SELECT statement, section FROM fs_lines WHERE key=?", (fs_line,)).fetchone()
        if not f:
            raise HttpError(400, "Unknown financial statement line.")
        bs = cat in ('ASSET', 'LIABILITY', 'EQUITY')
        if (f['statement'] == 'BS') != bs:
            raise HttpError(400, "Financial statement mapping does not match the account category.")
    elif not is_header:
        raise HttpError(400, "Postable accounts must be mapped to a financial statement line. "
                             "For a header (summary) account, tick 'Header (summary) account'.")
    cf = g('cf_line') or 'NONE'
    if cf not in ('CASH', 'OPERATING', 'NONCASH', 'INVESTING', 'FINANCING', 'NONE'):
        raise HttpError(400, "Invalid cash flow mapping.")
    fis = g('fiscal_treatment') or 'DEDUCTIBLE'
    if fis not in ('NONE', 'DEDUCTIBLE', 'NON_DEDUCTIBLE', 'FINAL_TAXED', 'NON_TAXABLE', 'TEMPORARY'):
        raise HttpError(400, "Invalid fiscal treatment.")
    ob = to_minor(body['opening_balance']) if 'opening_balance' in body else (existing['opening_balance'] if existing else 0)
    if is_header and ob:
        raise HttpError(400, "Header accounts cannot carry an opening balance.")
    currency = (g('currency') or 'IDR').upper()
    if not conn.execute("SELECT 1 FROM currencies WHERE code=?", (currency,)).fetchone():
        raise HttpError(400, "Unknown currency.")
    if currency != 'IDR' and (is_header or cat not in ('ASSET', 'LIABILITY')):
        raise HttpError(400, "Only postable asset or liability (monetary) accounts can be denominated in a foreign currency.")
    obfc = to_minor(body['opening_balance_fc']) if 'opening_balance_fc' in body else (existing['opening_balance_fc'] if existing else 0)
    if currency == 'IDR':
        obfc = 0
    elif bool(obfc) != bool(ob):
        raise HttpError(400, "A foreign-currency account needs both the FC and the IDR opening balance (or neither).")
    return {'code': code, 'name': name[:150], 'category': cat, 'account_type': (g('account_type') or 'GENERAL').upper()[:40],
            'parent_id': parent, 'is_header': is_header, 'normal_balance': nb, 'fs_line': fs_line, 'cf_line': cf,
            'fiscal_treatment': fis, 'is_related_party': 1 if g('is_related_party') else 0,
            'is_active': 0 if g('is_active', 1) in (0, False, '0') else 1, 'opening_balance': ob,
            'currency': currency, 'opening_balance_fc': obfc, 'description': (g('description') or '')[:500],
            'kelompok': (g('kelompok') or '').strip()[:100] or None,
            'sub_akun': (g('sub_akun') or '').strip()[:100] or None,
            'account_no': (g('account_no') or '').strip()[:50] or None}


@route('POST', r'/api/c/(\d+)/accounts', roles=ROLE_WRITE)
def create_account(ctx, body, cid):
    company_guard(ctx.conn, cid)
    p = _account_payload(ctx.conn, cid, body)
    if ctx.conn.execute("SELECT 1 FROM accounts WHERE company_id=? AND code=?", (cid, p['code'])).fetchone():
        raise HttpError(409, "Account code already exists.")
    cols = list(p)
    new = ctx.conn.execute(f"INSERT INTO accounts(company_id,{','.join(cols)}) VALUES (?,{','.join('?' * len(cols))})",
                           (cid, *p.values())).lastrowid
    audit(ctx.conn, ctx.user['id'], cid, 'CREATE', 'account', new, p, ctx.ip)
    return {'id': new}


@route('PUT', r'/api/c/(\d+)/accounts/(\d+)', roles=ROLE_WRITE)
def update_account(ctx, body, cid, aid):
    ex = one(ctx.conn.execute("SELECT * FROM accounts WHERE id=? AND company_id=?", (aid, cid)))
    if not ex:
        raise HttpError(404, "Account not found.")
    p = _account_payload(ctx.conn, cid, body, ex)
    used = ctx.conn.execute("SELECT COUNT(*) FROM journal_lines WHERE account_id=?", (aid,)).fetchone()[0]
    if used and (p['category'] != ex['category'] or p['normal_balance'] != ex['normal_balance'] or p['is_header'] != ex['is_header']
                 or p['currency'] != ex['currency']):
        raise HttpError(409, "Category, normal balance, currency and header flag cannot change once an account has transactions.")
    if used and (p['account_type'] in ('AR', 'AP')) != (ex['account_type'] in ('AR', 'AP')):
        raise HttpError(409, "An account with transactions cannot be made (or stop being) a receivable/payable control account.")
    if ex['account_type'] == 'INVENTORY' and p['account_type'] != 'INVENTORY' and ctx.conn.execute(
            "SELECT 1 FROM items WHERE account_id=?", (aid,)).fetchone():
        raise HttpError(409, "Items are kept on this inventory account; move them before changing its type.")
    if p['is_header'] and not ex['is_header'] and used:
        raise HttpError(409, "An account with transactions cannot become a header.")
    if p['opening_balance'] != ex['opening_balance']:
        go_live = ctx.conn.execute("SELECT go_live_date FROM companies WHERE id=?", (cid,)).fetchone()[0]
        from ledger import period_status
        if period_status(ctx.conn, cid, go_live) == 'CLOSED':
            raise HttpError(409, "Opening balances are locked because the first period is closed.")
    if p['code'] != ex['code'] and ctx.conn.execute("SELECT 1 FROM accounts WHERE company_id=? AND code=? AND id<>?",
                                                    (cid, p['code'], aid)).fetchone():
        raise HttpError(409, "Account code already exists.")
    sets = ', '.join(f"{k}=?" for k in p)
    ctx.conn.execute(f"UPDATE accounts SET {sets} WHERE id=?", (*p.values(), aid))
    changed = {k: [ex[k], v] for k, v in p.items() if ex[k] != v}
    if p['opening_balance'] != ex['opening_balance'] or p['opening_balance_fc'] != ex['opening_balance_fc']:
        # remember where the opening balance came from (shown as "Sumber" on the Trial Balance)
        excel = str(body.get('opening_source') or '').upper() == 'EXCEL'
        src = None if not (p['opening_balance'] or p['opening_balance_fc']) else 'EXCEL' if excel else 'MANUAL'
        ref = f"{str(body.get('opening_source_ref') or '')[:150]} · {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}" if src == 'EXCEL' else None
        ctx.conn.execute("UPDATE accounts SET opening_source=?, opening_source_ref=? WHERE id=?", (src, ref, aid))
        changed['opening_source'] = [ex['opening_source'], src]
    areas_changed = _save_opening_areas(ctx.conn, cid, aid, body, p['opening_balance'], ex['opening_balance'])
    if areas_changed is not None:
        changed['opening_areas'] = areas_changed
    audit(ctx.conn, ctx.user['id'], cid, 'UPDATE', 'account', aid, changed, ctx.ip)
    return {'ok': True}


def _save_opening_areas(conn, cid, aid, body, total, old_total):
    """Opening balance per Business Area / Segment. body['opening_areas'] = [{business_area, segment, amount}] replaces
    the split (its sum must equal the opening balance). Without it, a changed total keeps the split rows and puts the
    difference on the row without BA / Segment."""
    if isinstance(body.get('opening_areas'), list):
        out, seen = [], set()
        for x in body['opening_areas']:
            ba, sg = str(x.get('business_area') or '').strip().upper()[:12], str(x.get('segment') or '').strip()[:60]
            if (ba, sg) in seen:
                raise HttpError(400, f"Business Area {ba or '—'} / Segment {sg or '—'} muncul dua kali.")
            seen.add((ba, sg))
            try:
                amt = to_minor(x.get('amount') or 0)
            except Exception:
                raise HttpError(400, "Saldo awal per Business Area / Segment tidak valid.")
            if amt:
                out.append((ba, sg, amt))
        if sum(a for *_, a in out) != total:
            raise HttpError(400, "Jumlah saldo awal per Business Area / Segment harus sama dengan saldo awal akun.")
        if len(out) == 1 and out[0][:2] == ('', ''):
            out = []      # no split at all
        conn.execute("DELETE FROM opening_areas WHERE account_id=?", (aid,))
        conn.executemany("INSERT INTO opening_areas(company_id, account_id, business_area, segment, amount) VALUES (?,?,?,?,?)",
                         [(cid, aid, ba, sg, a) for ba, sg, a in out])
        return [{'business_area': ba, 'segment': sg, 'amount': a} for ba, sg, a in out]
    if total == old_total:
        return None
    rows_ = conn.execute("SELECT business_area, segment, amount FROM opening_areas WHERE account_id=?", (aid,)).fetchall()
    if not rows_:
        return None
    rest = sum(r['amount'] for r in rows_ if (r['business_area'], r['segment']) != ('', ''))
    conn.execute("DELETE FROM opening_areas WHERE account_id=? AND business_area='' AND segment=''", (aid,))
    if total - rest:
        conn.execute("INSERT INTO opening_areas(company_id, account_id, business_area, segment, amount) VALUES (?,?,'','',?)",
                     (cid, aid, total - rest))
    return {'unassigned': total - rest}


# accounts the system looks up by type (posting rules); the last active one of each type cannot be deleted
SYSTEM_ACCOUNT_TYPES = ('AR', 'AP', 'VAT_IN', 'VAT_OUT', 'RETAINED_EARNINGS', 'INVENTORY', 'GRNI', 'PURCHASE_VARIANCE', 'FX_GAIN', 'FX_LOSS')
ACCOUNT_USES = (('journal_lines', 'account_id', 'journal line(s)'), ('accounts', 'parent_id', 'sub-account(s)'),
                ('budgets', 'account_id', 'budget line(s)'), ('tax_codes', 'account_id', 'tax code(s)'),
                ('partner_openings', 'account_id', 'customer/supplier opening balance(s)'),
                ('items', 'account_id', 'inventory item(s)'), ('items', 'cogs_account_id', 'inventory item(s) (COGS)'),
                ('items', 'revenue_account_id', 'inventory item(s) (revenue)'), ('fixed_assets', 'asset_account_id', 'fixed asset(s)'),
                ('fixed_assets', 'accum_account_id', 'fixed asset(s) (accumulated depreciation)'),
                ('fixed_assets', 'expense_account_id', 'fixed asset(s) (depreciation expense)'))


@route('DELETE', r'/api/c/(\d+)/accounts/(\d+)', roles=ROLE_WRITE)
def delete_account(ctx, body, cid, aid):
    """Delete an account that was never used. Anything with history is kept (audit trail): deactivate it instead."""
    conn = ctx.conn
    company_guard(conn, cid)
    ex = one(conn.execute("SELECT * FROM accounts WHERE id=? AND company_id=?", (aid, cid)))
    if not ex:
        raise HttpError(404, "Account not found.")
    uses = []
    for table, col, label in ACCOUNT_USES:
        n = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (aid,)).fetchone()[0]
        if n:
            uses.append(f"{n} {label}")
    if uses:
        raise HttpError(409, f"Account {ex['code']} cannot be deleted: it is used by {', '.join(uses)}. "
                             f"Set it to Inactive instead to stop new postings.")
    if ex['opening_balance'] or ex['opening_balance_fc']:
        raise HttpError(409, f"Account {ex['code']} has an opening balance. Set its opening balance to zero first (Trial Balance → Saldo Awal).")
    if ex['account_type'] in SYSTEM_ACCOUNT_TYPES and ex['is_active'] and not conn.execute(
            "SELECT 1 FROM accounts WHERE company_id=? AND account_type=? AND is_active=1 AND is_header=0 AND id<>?",
            (cid, ex['account_type'], aid)).fetchone():
        raise HttpError(409, f"Account {ex['code']} is the only active {ex['account_type']} account, which the posting rules need.")
    conn.execute("DELETE FROM accounts WHERE id=?", (aid,))
    audit(conn, ctx.user['id'], cid, 'DELETE', 'account', aid, dict(ex), ctx.ip)
    return {'ok': True}


# ------------------------------------------------------------ journals

@route('GET', r'/api/c/(\d+)/journals')
def list_journals(ctx, q, cid):
    company_guard(ctx.conn, cid)
    # scope=CONSOL lists the elimination entries (consolidation level); default = the company's own books
    scope = 'CONSOL' if q1(q, 'scope') == 'CONSOL' else 'ENTITY'
    where, params = ["j.company_id=?", "j.scope=?"], [cid, scope]
    st = q1(q, 'status')
    if st and st != 'ALL':
        where.append("j.status=?"); params.append(st)
    elif not st:
        where.append("j.status<>'VOID'")
    for key, col in (('type', 'j.journal_type'), ('branch', 'j.branch_id')):
        v = q1(q, key)
        if v:
            where.append(f"{col}=?"); params.append(v)
    f, t = q1(q, 'from'), q1(q, 'to')
    if f:
        where.append("j.date>=?"); params.append(f)
    if t:
        where.append("j.date<=?"); params.append(t)
    acct = q1(q, 'account')
    if acct:
        where.append("EXISTS (SELECT 1 FROM journal_lines l JOIN accounts a ON a.id=l.account_id WHERE l.journal_id=j.id AND a.code=?)")
        params.append(acct)
    s = q1(q, 'q')
    if s:
        where.append("(j.number LIKE ? OR j.description LIKE ? OR j.reference LIKE ? OR j.counterparty LIKE ?)")
        params += [f"%{s}%"] * 4
    sort = q1(q, 'sort', 'date')
    sort_col = {'date': 'j.date', 'number': 'j.number', 'total': 'j.total', 'status': 'j.status', 'type': 'j.journal_type',
                'description': 'j.description'}.get(sort, 'j.date')
    direction = 'ASC' if q1(q, 'dir', 'desc') == 'asc' else 'DESC'
    page, size = max(1, q1(q, 'page', 1, int)), min(500, max(5, q1(q, 'size', 25, int)))
    w = ' AND '.join(where)
    total = ctx.conn.execute(f"SELECT COUNT(*), COALESCE(SUM(j.total),0) FROM journals j WHERE {w}", params).fetchone()
    items = rows(ctx.conn.execute(
        f"SELECT j.id, j.number, j.date, j.journal_type, j.description, j.reference, j.counterparty, j.status, j.total, "
        f"j.currency, b.code branch, u.full_name created_by_name, (SELECT COUNT(*) FROM attachments x WHERE x.journal_id=j.id) attachments "
        f"FROM journals j LEFT JOIN branches b ON b.id=j.branch_id LEFT JOIN users u ON u.id=j.created_by "
        f"WHERE {w} ORDER BY {sort_col} {direction}, j.id {direction} LIMIT ? OFFSET ?", params + [size, (page - 1) * size]))
    counts = {r[0]: r[1] for r in ctx.conn.execute(
        "SELECT status, COUNT(*) FROM journals WHERE company_id=? AND scope=? GROUP BY status", (cid, scope))}
    return {'items': items, 'total': total[0], 'sum': total[1], 'page': page, 'size': size, 'status_counts': counts}


@route('GET', r'/api/c/(\d+)/journals/(\d+)')
def journal_detail(ctx, q, cid, jid):
    j = get_journal(ctx.conn, cid, jid)
    from ledger import period_status
    j['period_status'] = period_status(ctx.conn, cid, j['date'])
    j['reversed_by'] = [dict(r) for r in ctx.conn.execute("SELECT id, number FROM journals WHERE reversal_of=? AND status<>'VOID'", (jid,))]
    return j


@route('POST', r'/api/c/(\d+)/journals', roles=ROLE_WRITE)
def journal_create(ctx, body, cid):
    company_guard(ctx.conn, cid)
    jid = create_journal(ctx.conn, cid, ctx.user, body, ctx.ip)
    if body.get('submit'):
        submit_journal(ctx.conn, cid, ctx.user, jid, ctx.ip)
    return {'id': jid}


@route('PUT', r'/api/c/(\d+)/journals/(\d+)', roles=ROLE_WRITE)
def journal_update(ctx, body, cid, jid):
    update_journal(ctx.conn, cid, ctx.user, jid, body, ctx.ip)
    if body.get('submit'):
        submit_journal(ctx.conn, cid, ctx.user, jid, ctx.ip)
    return {'id': jid}


@route('POST', r'/api/c/(\d+)/journals/(\d+)/(submit|approve|reject|void|reverse)')
def journal_action(ctx, body, cid, jid, action):
    role = ctx.user['role']
    if action in ('submit', 'void', 'reverse') and role not in ROLE_WRITE:
        raise HttpError(403, "Your role cannot perform this action.")
    if action in ('approve', 'reject') and role not in ROLE_APPROVE:
        raise HttpError(403, "Only approvers can approve or reject.")
    if action == 'submit':
        submit_journal(ctx.conn, cid, ctx.user, jid, ctx.ip)
    elif action == 'approve':
        approve_journal(ctx.conn, cid, ctx.user, jid, ctx.ip)
    elif action == 'reject':
        reject_journal(ctx.conn, cid, ctx.user, jid, body.get('reason'), ctx.ip)
    elif action == 'void':
        delete_journal(ctx.conn, cid, ctx.user, jid, ctx.ip)
    elif action == 'reverse':
        return {'id': reverse_journal(ctx.conn, cid, ctx.user, jid, body.get('date'), ctx.ip)}
    return {'ok': True}


@route('POST', r'/api/c/(\d+)/journals/bulk-approve', roles=ROLE_APPROVE)
def bulk_approve(ctx, body, cid):
    done, errors = [], []
    for jid in body.get('ids', [])[:200]:
        try:
            ctx.conn.execute("SAVEPOINT sp")
            approve_journal(ctx.conn, cid, ctx.user, int(jid), ctx.ip)
            ctx.conn.execute("RELEASE sp")
            done.append(jid)
        except AccountingError as e:
            ctx.conn.execute("ROLLBACK TO sp")
            ctx.conn.execute("RELEASE sp")
            errors.append({'id': jid, 'error': str(e)})
    return {'approved': done, 'errors': errors}


@route('POST', r'/api/c/(\d+)/journals/(\d+)/attachments', roles=ROLE_WRITE)
def upload_attachment(ctx, body, cid, jid):
    j = get_journal(ctx.conn, cid, jid)
    name = os.path.basename((body.get('filename') or 'file').replace('\\', '/'))[:150]
    mime = body.get('mime') or mimetypes.guess_type(name)[0] or 'application/octet-stream'
    if mime not in ALLOWED_MIME:
        raise HttpError(400, "File type not allowed (PDF, images, Excel, Word, CSV).")
    try:
        data = base64.b64decode(body.get('data') or '', validate=True)
    except Exception:
        raise HttpError(400, "Invalid file encoding.")
    if not data or len(data) > MAX_ATTACHMENT:
        raise HttpError(400, "Attachment must be between 1 byte and 5 MB.")
    aid = ctx.conn.execute("INSERT INTO attachments(journal_id,filename,mime,size,data,uploaded_by) VALUES (?,?,?,?,?,?)",
                           (jid, name, mime, len(data), data, ctx.user['id'])).lastrowid
    audit(ctx.conn, ctx.user['id'], cid, 'ATTACH', 'journal', jid, {'file': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}, ctx.ip)
    return {'id': aid}


@route('GET', r'/api/c/(\d+)/attachments/(\d+)', raw=True)
def download_attachment(ctx, q, cid, aid):
    a = one(ctx.conn.execute("SELECT x.* FROM attachments x JOIN journals j ON j.id=x.journal_id WHERE x.id=? AND j.company_id=?", (aid, cid)))
    if not a:
        raise HttpError(404, "Attachment not found.")
    return a['data'], a['mime'], a['filename']


@route('DELETE', r'/api/c/(\d+)/attachments/(\d+)', roles=ROLE_WRITE)
def delete_attachment(ctx, body, cid, aid):
    a = one(ctx.conn.execute("SELECT x.id, x.filename, j.id jid, j.status FROM attachments x JOIN journals j ON j.id=x.journal_id "
                             "WHERE x.id=? AND j.company_id=?", (aid, cid)))
    if not a:
        raise HttpError(404, "Attachment not found.")
    if a['status'] == 'POSTED':
        raise HttpError(409, "Attachments of posted journals are retained as audit evidence.")
    ctx.conn.execute("DELETE FROM attachments WHERE id=?", (aid,))
    audit(ctx.conn, ctx.user['id'], cid, 'DETACH', 'journal', a['jid'], {'file': a['filename']}, ctx.ip)
    return {'ok': True}


IMPORT_COLUMNS = ['journal_ref', 'date', 'journal_type', 'description', 'account_code', 'debit', 'credit',
                  'cost_center', 'line_description', 'reference', 'counterparty', 'partner_code', 'due_date', 'item_code', 'qty']


@route('GET', r'/api/c/(\d+)/journals/import-template', raw=True)
def import_template(ctx, q, cid):
    company_guard(ctx.conn, cid)
    accts = rows(ctx.conn.execute("SELECT code, name, category FROM accounts WHERE company_id=? AND is_header=0 AND is_active=1 ORDER BY code", (cid,)))
    p1 = ctx.conn.execute("SELECT code FROM partners WHERE company_id=? AND kind<>'SUPPLIER' ORDER BY code LIMIT 1", (cid,)).fetchone()
    ar = ctx.conn.execute("SELECT code FROM accounts WHERE company_id=? AND account_type='AR' AND is_header=0 ORDER BY code LIMIT 1",
                          (cid,)).fetchone()
    rev = ctx.conn.execute("SELECT code FROM accounts WHERE company_id=? AND category='REVENUE' AND is_header=0 ORDER BY code LIMIT 1",
                           (cid,)).fetchone()
    sample = [
        ['JV-001', today(), 'GJ', 'Contoh: biaya perlengkapan kantor', '6-2007', 1500000, 0, 'CC-FIN', 'ATK bulan berjalan', 'NOTA-123', 'Toko ATK', '', ''],
        ['JV-001', today(), 'GJ', 'Contoh: biaya perlengkapan kantor', '1-1101', 0, 1500000, '', 'Kas kecil', 'NOTA-123', 'Toko ATK', '', ''],
    ]
    if p1 and ar and rev:
        due = (dt.date.today() + dt.timedelta(days=30)).isoformat()
        sample += [
            ['JV-002', today(), 'SJ', 'Contoh: faktur jasa (piutang per pelanggan)', ar[0], 2500000, 0, '', 'Tagihan', 'INV-001', '', p1[0], due],
            ['JV-002', today(), 'SJ', 'Contoh: faktur jasa (piutang per pelanggan)', rev[0], 0, 2500000, '', 'Pendapatan jasa', 'INV-001', '', '', due],
        ]
    data = exporters.build_xlsx([
        {'name': 'Journal Import', 'columns': [{'label': c, 'width': 18} for c in IMPORT_COLUMNS], 'rows': sample},
        {'name': 'Accounts', 'columns': [{'label': 'account_code'}, {'label': 'account_name', 'width': 40}, {'label': 'category'}],
         'rows': [[a['code'], a['name'], a['category']] for a in accts]},
        {'name': 'Journal Types', 'columns': [{'label': 'code'}, {'label': 'name', 'width': 30}],
         'rows': [[k, v] for k, v in JOURNAL_TYPES.items() if k not in ('CL', 'EL', 'RV')]},
        {'name': 'Partners', 'columns': [{'label': 'partner_code'}, {'label': 'name', 'width': 40}, {'label': 'kind'}],
         'rows': [[r['code'], r['name'], r['kind']] for r in ctx.conn.execute(
             "SELECT code, name, kind FROM partners WHERE company_id=? AND is_active=1 ORDER BY code", (cid,))]},
        {'name': 'Items', 'columns': [{'label': 'item_code'}, {'label': 'name', 'width': 40}, {'label': 'unit'},
                                      {'label': 'inventory_account'}],
         'rows': [[r['code'], r['name'], r['unit'], r['acode']] for r in ctx.conn.execute(
             "SELECT i.code, i.name, i.unit, a.code acode FROM items i JOIN accounts a ON a.id=i.account_id "
             "WHERE i.company_id=? AND i.is_active=1 ORDER BY i.code", (cid,))]},
    ])
    return data, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'journal-import-template.xlsx'


@route('POST', r'/api/c/(\d+)/journals/import', roles=ROLE_WRITE)
def import_journals(ctx, body, cid):
    company_guard(ctx.conn, cid)
    try:
        data = base64.b64decode(body.get('data') or '', validate=True)
        table = exporters.read_table(body.get('filename') or 'x.xlsx', data)
    except Exception as e:
        raise HttpError(400, f"Could not read file: {e}")
    if not table:
        raise HttpError(400, "File is empty.")
    header = [str(h).strip().lower() for h in table[0]]
    missing = [c for c in ('journal_ref', 'date', 'description', 'account_code', 'debit', 'credit') if c not in header]
    if missing:
        raise HttpError(400, f"Missing columns: {', '.join(missing)}")
    idx = {h: i for i, h in enumerate(header)}
    acct = {r['code']: r['id'] for r in ctx.conn.execute("SELECT id, code FROM accounts WHERE company_id=?", (cid,))}
    ccs = {r['code']: r['id'] for r in ctx.conn.execute("SELECT id, code FROM cost_centers WHERE company_id=?", (cid,))}
    pts = {r['code']: r['id'] for r in ctx.conn.execute("SELECT id, code FROM partners WHERE company_id=?", (cid,))}
    its = {r['code']: r['id'] for r in ctx.conn.execute("SELECT id, code FROM items WHERE company_id=?", (cid,))}
    groups, errors = {}, []
    for n, r in enumerate(table[1:], start=2):
        def g(k):
            i = idx.get(k)
            return r[i] if i is not None and i < len(r) else ''
        if not any(str(x).strip() for x in r):
            continue
        ref = str(g('journal_ref')).strip()
        code = str(g('account_code')).strip()
        if not ref:
            errors.append({'row': n, 'error': 'journal_ref is empty'}); continue
        if code not in acct:
            errors.append({'row': n, 'error': f'unknown account {code}'}); continue
        cc = str(g('cost_center')).strip()
        if cc and cc not in ccs:
            errors.append({'row': n, 'error': f'unknown cost center {cc}'}); continue
        pc = str(g('partner_code')).strip().upper()
        if pc and pc not in pts:
            errors.append({'row': n, 'error': f'unknown customer/supplier {pc}'}); continue
        ic = str(g('item_code')).strip().upper()
        if ic and ic not in its:
            errors.append({'row': n, 'error': f'unknown item {ic}'}); continue
        grp = groups.setdefault(ref, {'date': exporters.excel_date(g('date')), 'journal_type': (str(g('journal_type')).strip() or 'GJ').upper(),
                                      'description': str(g('description')).strip(), 'reference': str(g('reference')).strip() or ref,
                                      'counterparty': str(g('counterparty')).strip(), 'lines': [], 'rows': [],
                                      'due_date': exporters.excel_date(g('due_date')) if str(g('due_date')).strip() else None})
        grp['lines'].append({'account_id': acct[code], 'debit': g('debit') or 0, 'credit': g('credit') or 0,
                             'cost_center_id': ccs.get(cc), 'description': str(g('line_description')).strip(),
                             'partner_id': pts.get(pc), 'item_id': its.get(ic),
                             'qty': g('qty') if str(g('qty')).strip() != '' else None})
        grp['rows'].append(n)
    created = []
    if not errors:
        ctx.conn.execute("SAVEPOINT imp")
        for ref, grp in groups.items():
            try:
                created.append(create_journal(ctx.conn, cid, ctx.user, grp, ctx.ip))
            except AccountingError as e:
                errors.append({'row': f"{grp['rows'][0]}-{grp['rows'][-1]}", 'error': f"{ref}: {e}"})
        if errors:
            ctx.conn.execute("ROLLBACK TO imp")
            created = []
        ctx.conn.execute("RELEASE imp")
    if not errors:
        audit(ctx.conn, ctx.user['id'], cid, 'IMPORT', 'journal', None, {'file': body.get('filename'), 'journals': len(created)}, ctx.ip)
    return {'created': len(created), 'errors': errors, 'journals': len(groups)}


# ------------------------------------------------- opening balances from Excel (Trial Balance → Upload Excel)

OB_COLS = {
    'code': ('chart of account', 'coa', 'kode akun', 'nomor akun', 'no akun', 'account code', 'account_code', 'kode', 'code'),
    'open': ('saldo awal', 'opening balance', 'opening_balance', 'beginning balance', 'saldo'),
    'debit': ('debit', 'dr', 'debit transaksi', 'mutasi debit'),
    'credit': ('kredit', 'credit', 'cr', 'kredit transaksi', 'mutasi kredit'),
    # Trial Balance file: Saldo Awal + Debit + Kredit (+ Saldo Akhir). Mutasi is worked out from Debit and Kredit.
    'close': ('saldo akhir', 'closing balance', 'ending balance', 'saldo akhir sebelum adj', 'saldo akhir sebelum adjustment'),
    'ba': ('business area', 'bisnis area', 'business_area', 'ba'),
    'seg': ('segment', 'segmen'),
}


def _ob_head(v):
    t = re.sub(r'\((rp|idr)\)', ' ', str(v or '').lower())
    return re.sub(r'[^a-z0-9_]+', ' ', t).strip()


def parse_amount(v):
    """Amount from an Excel cell into minor units: numbers as they are; text in Indonesian (1.500.000,50) or
    English (1,500,000.50) style, with Rp, spaces and (negative) brackets allowed. Empty = 0."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return 0
    if isinstance(v, (int, float)):
        return to_minor(repr(float(v)) if isinstance(v, float) else v)
    s = re.sub(r'(?i)rp|idr|\s', '', str(v))
    neg = s.startswith('(') and s.endswith(')')
    s = s.strip('()')
    if s.startswith('-'):
        neg, s = not neg, s[1:]
    if not s or s == '-':
        return 0
    if ',' in s and '.' in s:
        s = s.replace('.', '').replace(',', '.') if s.rfind(',') > s.rfind('.') else s.replace(',', '')
    elif ',' in s:
        s = s.replace(',', '') if re.fullmatch(r'\d{1,3}(,\d{3})+', s) else s.replace(',', '.')
    elif re.fullmatch(r'\d{1,3}(\.\d{3})+', s):
        s = s.replace('.', '')                   # 1.500.000 (Indonesian thousands)
    if not re.fullmatch(r'\d+(\.\d+)?', s):
        raise ValueError(str(v))
    m = to_minor(s)
    return -m if neg else m


@route('GET', r'/api/c/(\d+)/opening/import-template', raw=True)
def opening_template(ctx, q, cid):
    company_guard(ctx.conn, cid)
    accts = rows(ctx.conn.execute("SELECT id, code, name, sub_akun, normal_balance, opening_balance, currency FROM accounts "
                                  "WHERE company_id=? AND is_header=0 AND is_active=1 ORDER BY code", (cid,)))
    split = {}
    for r in ctx.conn.execute("SELECT account_id, business_area, segment, amount FROM opening_areas WHERE company_id=? "
                              "ORDER BY business_area, segment", (cid,)):
        split.setdefault(r['account_id'], []).append(r)
    tpl_rows = []
    for a in accts:
        nb = 'Debit' if a['normal_balance'] == 'D' else 'Kredit'
        for x in split.get(a['id']) or [{'business_area': '', 'segment': '', 'amount': a['opening_balance']}]:
            n = len(tpl_rows) + 2           # Excel row (row 1 = headings)
            tpl_rows.append([a['code'], a['name'], a['sub_akun'] or '', nb, x['business_area'], x['segment'],
                             x['amount'] / 100 if x['amount'] else '', '', '',
                             {'f': f'IF(D{n}="Kredit",I{n}-H{n},H{n}-I{n})'}, ''])
    co = ctx.conn.execute("SELECT name, go_live_date FROM companies WHERE id=?", (cid,)).fetchone()
    data = exporters.build_xlsx([
        {'name': 'Saldo Awal', 'columns': [{'label': 'Chart of Account', 'width': 20}, {'label': 'Akun', 'width': 40},
                                           {'label': 'Sub Akun', 'width': 34}, {'label': 'Normal Balance', 'width': 14},
                                           {'label': 'Business Area', 'width': 14}, {'label': 'Segment', 'width': 18},
                                           {'label': 'Saldo Awal (Rp)', 'width': 20, 'type': 'money'},
                                           {'label': 'Debit (Rp)', 'width': 18, 'type': 'money'}, {'label': 'Kredit (Rp)', 'width': 18, 'type': 'money'},
                                           {'label': 'Mutasi (Rp)', 'width': 18, 'type': 'money'}, {'label': 'Saldo Akhir (Rp)', 'width': 20, 'type': 'money'}],
         'rows': tpl_rows},
        {'name': 'Petunjuk', 'columns': [{'label': 'Petunjuk', 'width': 110}], 'rows': [[x] for x in (
            f"Saldo awal go-live {co['name']} per {co['go_live_date']}.",
            "Isi kolom 'Saldo Awal (Rp)' di sisi Normal Balance akun. Angka negatif = saldo di sisi sebaliknya.",
            "Tanpa kolom Saldo Awal, dua kolom 'Debit (Rp)' dan 'Kredit (Rp)' dibaca sebagai saldo awal.",
            "Kolom yang wajib: 'Chart of Account' (kode akun 000-000-000-0000) dan Saldo Awal (atau Debit/Kredit). Kolom lain hanya keterangan.",
            "Baris dengan Saldo Awal kosong tidak mengubah akun tersebut. Isi 0 untuk mengosongkan saldo.",
            "Business Area dan Segment (opsional): akun yang sama boleh muncul di beberapa baris dengan Business Area / Segment "
            "berbeda; saldo awal akun = jumlah barisnya dan rinciannya tampil per BA / Segment di Trial Balance.",
            "Business Area dan Segment harus sudah ada di Master Data Perusahaan (kolom Branch).",
            "Setelah upload, angka masuk ke Trial Balance untuk diperiksa; klik Save untuk menyimpan.",
            "Debit, Kredit dan Saldo Akhir (opsional) = Trial Balance periode From – To dari sistem lama. Angka ini hanya DICEK: "
            "dibandingkan dengan Debit, Kredit, Mutasi dan Saldo Akhir di catatan.id per akun, tidak dibukukan.",
            "Mutasi dihitung otomatis dari Debit dan Kredit di sisi Normal Balance (kolom Mutasi di file ini berisi rumus).",
            "Saldo Akhir di file dicek = Saldo Awal + Mutasi; bila berbeda muncul peringatan (file tetap diproses).",
            "Akun valas (mis. Bank - FC) diisi manual karena butuh saldo valas dan saldo rupiah.",
        )]},
    ])
    return data, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'template-saldo-awal.xlsx'


@route('POST', r'/api/c/(\d+)/opening/import', roles=ROLE_WRITE)
def opening_import(ctx, body, cid):
    """Read an uploaded Excel / CSV of opening balances and return them per account. Nothing is saved here:
    the Trial Balance page fills the Saldo Awal inputs and the user saves them (with Sumber = Excel)."""
    company_guard(ctx.conn, cid)
    try:
        table = exporters.read_table(body.get('filename') or 'x.xlsx', base64.b64decode(body.get('data') or '', validate=True))
    except Exception as e:
        raise HttpError(400, f"File tidak bisa dibaca: {e}")
    hrow, idx = None, {}
    for n, r in enumerate(table[:15]):
        heads = [_ob_head(x) for x in r]
        found = {k: heads.index(a) for k, alts in OB_COLS.items() for a in alts if a in heads}
        if 'code' in found and ('open' in found or 'debit' in found or 'credit' in found):
            hrow, idx = n, found
            break
    if hrow is None:
        raise HttpError(400, "Kolom tidak ditemukan. Wajib ada kolom 'Chart of Account' dan 'Saldo Awal (Rp)' "
                             "(atau 'Debit (Rp)' dan 'Kredit (Rp)'). Gunakan template.")
    accts = {r['code']: r for r in rows(ctx.conn.execute(
        "SELECT id, code, name, is_header, normal_balance, currency FROM accounts WHERE company_id=?", (cid,)))}
    # Trial Balance file (Saldo Awal with Debit / Kredit): Debit and Kredit are the movement of the period, only checked
    # against the books; without a Saldo Awal column they are the opening balance on the debit / credit side
    tb_mode = 'open' in idx and ('debit' in idx or 'credit' in idx)
    out, errors, seen, by_acct, warnings, check = [], [], {}, {}, [], {}
    known_ba = {r[0] for r in ctx.conn.execute("SELECT DISTINCT business_area FROM branches WHERE company_id=? AND business_area<>''",
                                              (cid,)) if r[0]}
    known_seg = {r[0].lower(): r[0] for r in ctx.conn.execute(
        "SELECT DISTINCT segment FROM branches WHERE company_id=? AND segment<>''", (cid,)) if r[0]}
    for n, r in enumerate(table[hrow + 1:], start=hrow + 2):
        def g(k):
            i = idx.get(k)
            return r[i] if i is not None and i < len(r) else ''
        code = str(g('code')).strip()
        if re.fullmatch(r'\d{13}', code):
            code = f"{code[:3]}-{code[3:6]}-{code[6:9]}-{code[9:]}"
        vals = [g(k) for k in ('open', 'debit', 'credit', 'close') if k in idx]
        if not code and not any(str(v).strip() for v in vals):
            continue
        if not any(str(v).strip() for v in vals):
            continue                                   # no amount on this row: leave the account as it is
        a = accts.get(code)
        if not code:
            errors.append({'row': n, 'error': 'Chart of Account kosong'}); continue
        if not a:
            errors.append({'row': n, 'error': f'Akun {code} tidak ada di Chart of Account'}); continue
        sgn = 1 if a['normal_balance'] == 'D' else -1
        try:
            if tb_mode:
                has_open = bool(str(g('open')).strip())
                amt = parse_amount(g('open'))
                mv_d, mv_c = parse_amount(g('debit')), parse_amount(g('credit'))
                close = parse_amount(g('close')) if str(g('close')).strip() else None
            elif 'open' in idx and str(g('open')).strip():
                amt = parse_amount(g('open'))
            else:
                sd = parse_amount(g('debit')) - parse_amount(g('credit'))
                amt = sgn * sd
        except (ValueError, AccountingError):
            errors.append({'row': n, 'error': f'{code}: angka tidak valid'}); continue
        if tb_mode and a['is_header']:
            continue                                   # a Trial Balance's header rows are subtotals: not read
        if a['is_header']:
            if amt:
                errors.append({'row': n, 'error': f'{code} adalah akun header; saldo awal diisi di akun di bawahnya'})
            continue
        if (a['currency'] or 'IDR') != 'IDR' and tb_mode:
            has_open = False        # foreign-currency account: checked in rupiah, its opening is entered by hand
        elif (a['currency'] or 'IDR') != 'IDR':
            if amt:
                errors.append({'row': n, 'error': f'{code} akun valas ({a["currency"]}): isi saldo awal manual di Trial Balance'})
            continue
        ba = str(g('ba') or '').strip().upper()[:12]
        sgm = str(g('seg') or '').strip()[:60]
        if ba and known_ba and ba not in known_ba:
            errors.append({'row': n, 'error': f'Business Area {ba} tidak ada di Master Data Perusahaan (Branch)'}); continue
        if sgm and known_seg and sgm.lower() not in known_seg:
            errors.append({'row': n, 'error': f'Segment {sgm} tidak ada di Master Data Perusahaan (Branch)'}); continue
        sgm = known_seg.get(sgm.lower(), sgm)
        key = (code, ba, sgm)
        if key in seen:
            errors.append({'row': n, 'error': f"{code}{f' / BA {ba}' if ba else ''}{f' / Segment {sgm}' if sgm else ''} muncul dua kali "
                                              f"(baris {seen[key]} dan {n})"}); continue
        seen[key] = n
        if tb_mode:
            calc = amt + sgn * (mv_d - mv_c)
            if close is not None and close != calc:
                warnings.append({'row': n, 'error': f"{code}: Saldo Akhir di file {_rp(close)} ≠ Saldo Awal + Mutasi {_rp(calc)} "
                                                    f"(selisih {_rp(close - calc)})"})
            c_ = check.setdefault(a['id'], {'account_id': a['id'], 'code': code, 'row': n, 'opening': 0, 'debit': 0, 'credit': 0,
                                            'closing': 0, 'closing_given': False})
            c_['opening'] += amt
            c_['debit'] += mv_d
            c_['credit'] += mv_c
            c_['closing'] += calc if close is None else close
            c_['closing_given'] = c_['closing_given'] or close is not None
            if not has_open:
                continue                               # no Saldo Awal on this row: the account's opening stays as it is
        r_ = by_acct.get(a['id'])
        if r_ is None:
            r_ = by_acct[a['id']] = {'row': n, 'account_id': a['id'], 'code': code, 'opening_balance': 0, 'areas': []}
            out.append(r_)
        r_['opening_balance'] += amt
        r_['areas'].append({'business_area': ba, 'segment': sgm, 'amount': amt})
    for r_ in out:   # one line without BA / Segment = no split
        if len(r_['areas']) == 1 and not r_['areas'][0]['business_area'] and not r_['areas'][0]['segment']:
            r_['areas'] = []
    for c_ in check.values():
        c_['mutation'] = (1 if accts[c_['code']]['normal_balance'] == 'D' else -1) * (c_['debit'] - c_['credit'])
    return {'rows': out, 'errors': errors, 'filename': body.get('filename') or '', 'mode': 'tb' if tb_mode else 'opening',
            'check': list(check.values()), 'warnings': warnings}


def _rp(minor):
    """1.500.000 / -2.500,50 (Indonesian style) for messages."""
    t = f"{abs(minor) / 100:,.2f}".replace(',', 'x').replace('.', ',').replace('x', '.')
    return ('-' if minor < 0 else '') + (t[:-3] if t.endswith(',00') else t)


# ------------------------------------------------- receivables & payables

@route('GET', r'/api/c/(\d+)/partners')
def r_partners(ctx, q, cid):
    company_guard(ctx.conn, cid)
    as_of = date_param(q, 'as_of', today())
    bal = subledger.partner_balances(ctx.conn, cid, as_of)
    out = rows(ctx.conn.execute("SELECT p.*, c.name related_company_name FROM partners p LEFT JOIN companies c "
                                "ON c.id=p.related_company_id WHERE p.company_id=? ORDER BY p.code", (cid,)))
    for p in out:
        b = bal.get(p['id'], {'AR': 0, 'AP': 0})
        p['receivable'], p['payable'] = b['AR'], b['AP']
        p['usage'] = ctx.conn.execute("SELECT COUNT(*) FROM journal_lines WHERE partner_id=?", (p['id'],)).fetchone()[0]
    return {'as_of': as_of, 'partners': out}


@route('POST', r'/api/c/(\d+)/partners', roles=ROLE_WRITE)
def r_partner_create(ctx, body, cid):
    company_guard(ctx.conn, cid)
    p = subledger.partner_payload(ctx.conn, cid, body)
    if ctx.conn.execute("SELECT 1 FROM partners WHERE company_id=? AND code=?", (cid, p['code'])).fetchone():
        raise HttpError(409, "Partner code already exists.")
    cols = list(p)
    pid = ctx.conn.execute(f"INSERT INTO partners(company_id,{','.join(cols)}) VALUES (?,{','.join('?' * len(cols))})",
                           (cid, *p.values())).lastrowid
    audit(ctx.conn, ctx.user['id'], cid, 'CREATE', 'partner', pid, p, ctx.ip)
    return {'id': pid}


@route('PUT', r'/api/c/(\d+)/partners/(\d+)', roles=ROLE_WRITE)
def r_partner_update(ctx, body, cid, pid):
    ex = one(ctx.conn.execute("SELECT * FROM partners WHERE id=? AND company_id=?", (pid, cid)))
    if not ex:
        raise HttpError(404, "Partner not found.")
    p = subledger.partner_payload(ctx.conn, cid, body, ex)
    if p['code'] != ex['code'] and ctx.conn.execute("SELECT 1 FROM partners WHERE company_id=? AND code=? AND id<>?",
                                                    (cid, p['code'], pid)).fetchone():
        raise HttpError(409, "Partner code already exists.")
    if ex['is_active'] and not p['is_active']:
        b = subledger.partner_balances(ctx.conn, cid, '9999-12-31').get(pid, {'AR': 0, 'AP': 0})
        if b['AR'] or b['AP']:
            raise HttpError(409, "This customer/supplier still has an outstanding balance and cannot be deactivated.")
        if ctx.conn.execute("SELECT 1 FROM journal_lines l JOIN journals j ON j.id=l.journal_id WHERE l.partner_id=? "
                            "AND j.status IN ('DRAFT','SUBMITTED')", (pid,)).fetchone():
            raise HttpError(409, "There are unposted journals for this customer/supplier.")
    ctx.conn.execute(f"UPDATE partners SET {', '.join(f'{k}=?' for k in p)} WHERE id=?", (*p.values(), pid))
    audit(ctx.conn, ctx.user['id'], cid, 'UPDATE', 'partner', pid, {k: [ex[k], v] for k, v in p.items() if ex[k] != v}, ctx.ip)
    return {'ok': True}


@route('GET', r'/api/c/(\d+)/aging')
def r_aging(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return subledger.aging(ctx.conn, cid, (q1(q, 'kind', 'AR') or 'AR').upper(), date_param(q, 'as_of', today()))


@route('GET', r'/api/c/(\d+)/partners/(\d+)/statement')
def r_partner_statement(ctx, q, cid, pid):
    company_guard(ctx.conn, cid)
    to = date_param(q, 'to', today())
    return subledger.statement(ctx.conn, cid, pid, date_param(q, 'from', to[:4] + '-01-01'), to)


@route('GET', r'/api/c/(\d+)/partners/(\d+)/open-items')
def r_partner_open_items(ctx, q, cid, pid):
    company_guard(ctx.conn, cid)
    return subledger.open_invoices(ctx.conn, cid, pid, (q1(q, 'kind', 'AR') or 'AR').upper(), date_param(q, 'as_of', today()))


# --------------------------------------------------------------- inventory

@route('GET', r'/api/c/(\d+)/items')
def r_items(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return inventory.items_report(ctx.conn, cid, date_param(q, 'as_of', today()))


@route('POST', r'/api/c/(\d+)/items', roles=ROLE_WRITE)
def r_item_create(ctx, body, cid):
    company_guard(ctx.conn, cid)
    iid = inventory.save_item(ctx.conn, cid, body)
    audit(ctx.conn, ctx.user['id'], cid, 'CREATE', 'item', iid, {k: body.get(k) for k in ('code', 'name', 'account_id')}, ctx.ip)
    return {'id': iid}


@route('PUT', r'/api/c/(\d+)/items/(\d+)', roles=ROLE_WRITE)
def r_item_update(ctx, body, cid, iid):
    company_guard(ctx.conn, cid)
    ex = one(ctx.conn.execute("SELECT * FROM items WHERE id=? AND company_id=?", (iid, cid)))
    inventory.save_item(ctx.conn, cid, body, iid)
    new = one(ctx.conn.execute("SELECT * FROM items WHERE id=?", (iid,)))
    audit(ctx.conn, ctx.user['id'], cid, 'UPDATE', 'item', iid,
          {k: [ex[k], v] for k, v in new.items() if ex and ex[k] != v}, ctx.ip)
    return {'ok': True}


@route('GET', r'/api/c/(\d+)/items/(\d+)/card')
def r_stock_card(ctx, q, cid, iid):
    company_guard(ctx.conn, cid)
    to = date_param(q, 'to', today())
    return inventory.stock_card(ctx.conn, cid, iid, date_param(q, 'from', to[:4] + '-01-01'), to)


@route('GET', r'/api/c/(\d+)/items/(\d+)/cost')
def r_item_cost(ctx, q, cid, iid):
    company_guard(ctx.conn, cid)
    return inventory.cost_quote(ctx.conn, cid, iid, date_param(q, 'date', today()), q1(q, 'qty', 0, float),
                                q1(q, 'exclude', None, int), q1(q, 'warehouse', None, int))


@route('POST', r'/api/c/(\d+)/warehouses', roles=ROLE_WRITE)
def r_wh_create(ctx, body, cid):
    company_guard(ctx.conn, cid)
    wid = inventory.save_warehouse(ctx.conn, cid, body)
    audit(ctx.conn, ctx.user['id'], cid, 'CREATE', 'warehouse', wid, {'code': body.get('code')}, ctx.ip)
    return {'id': wid}


@route('PUT', r'/api/c/(\d+)/warehouses/(\d+)', roles=ROLE_WRITE)
def r_wh_update(ctx, body, cid, wid):
    company_guard(ctx.conn, cid)
    inventory.save_warehouse(ctx.conn, cid, body, wid)
    audit(ctx.conn, ctx.user['id'], cid, 'UPDATE', 'warehouse', wid, {k: body.get(k) for k in ('code', 'name', 'is_active')}, ctx.ip)
    return {'ok': True}


@route('POST', r'/api/c/(\d+)/nrv-review')
def r_nrv_review(ctx, body, cid):
    company_guard(ctx.conn, cid)
    return inventory.nrv_review(ctx.conn, cid, parse_date(body.get('as_of') or today()).isoformat(), body.get('overrides'),
                                body.get('cost_to_sell_pct'))


@route('POST', r'/api/c/(\d+)/nrv-review/book', roles=ROLE_WRITE)
def r_nrv_book(ctx, body, cid):
    company_guard(ctx.conn, cid)
    return inventory.book_nrv(ctx.conn, cid, ctx.user, parse_date(body.get('as_of') or today()).isoformat(), body.get('overrides'),
                              body.get('cost_to_sell_pct'), body.get('submit', True), ctx.ip)


# --------------------------------------------------------------- purchasing

@route('GET', r'/api/c/(\d+)/purchase-orders')
def r_pos(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return {'orders': procurement.list_pos(ctx.conn, cid, q1(q, 'state')), 'tolerance_pct': procurement.tolerance(ctx.conn, cid)}


@route('GET', r'/api/c/(\d+)/purchase-orders/(\d+)')
def r_po(ctx, q, cid, po_id):
    company_guard(ctx.conn, cid)
    return procurement.get_po(ctx.conn, cid, po_id)


@route('POST', r'/api/c/(\d+)/purchase-orders', roles=ROLE_WRITE)
def r_po_create(ctx, body, cid):
    company_guard(ctx.conn, cid)
    return {'id': procurement.create_po(ctx.conn, cid, ctx.user, body, ctx.ip)}


@route('PUT', r'/api/c/(\d+)/purchase-orders/(\d+)', roles=ROLE_WRITE)
def r_po_update(ctx, body, cid, po_id):
    company_guard(ctx.conn, cid)
    procurement.update_po(ctx.conn, cid, ctx.user, po_id, body, ctx.ip)
    return {'ok': True}


@route('POST', r'/api/c/(\d+)/purchase-orders/(\d+)/(approve|cancel|close)', roles=ROLE_WRITE + ('approver',))
def r_po_action(ctx, body, cid, po_id, action):
    company_guard(ctx.conn, cid)
    if action != 'approve' and ctx.user['role'] not in ROLE_WRITE:
        raise HttpError(403, "Your role cannot change purchase orders.")
    procurement.set_status(ctx.conn, cid, ctx.user, po_id, action, ctx.ip)
    return {'ok': True}


@route('POST', r'/api/c/(\d+)/purchase-orders/(\d+)/receive', roles=ROLE_WRITE)
def r_po_receive(ctx, body, cid, po_id):
    company_guard(ctx.conn, cid)
    return procurement.receive(ctx.conn, cid, ctx.user, po_id, body, ctx.ip)


@route('POST', r'/api/c/(\d+)/purchase-orders/(\d+)/invoice', roles=ROLE_WRITE)
def r_po_invoice(ctx, body, cid, po_id):
    company_guard(ctx.conn, cid)
    return procurement.invoice(ctx.conn, cid, ctx.user, po_id, body, ctx.ip)


@route('GET', r'/api/c/(\d+)/grni')
def r_grni(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return procurement.grni_report(ctx.conn, cid, date_param(q, 'as_of', today()))


# ------------------------------------------------------------ fixed assets

@route('GET', r'/api/c/(\d+)/assets')
def r_assets(ctx, q, cid):
    company_guard(ctx.conn, cid)
    as_of = date_param(q, 'as_of', today())
    reg = assets.register(ctx.conn, cid, as_of)
    return {'as_of': as_of, 'assets': reg, 'reconciliation': assets.reconciliation(ctx.conn, cid, as_of),
            'methods': assets.METHODS, 'fiscal_groups': [{'key': k, **v} for k, v in assets.FISCAL_GROUPS.items()]}


@route('GET', r'/api/c/(\d+)/assets/(\d+)')
def r_asset(ctx, q, cid, aid):
    company_guard(ctx.conn, cid)
    return assets.asset_detail(ctx.conn, cid, aid, date_param(q, 'as_of', today()))


@route('POST', r'/api/c/(\d+)/assets', roles=ROLE_WRITE)
def r_asset_create(ctx, body, cid):
    company_guard(ctx.conn, cid)
    return assets.create_asset(ctx.conn, cid, ctx.user, body, ctx.ip)


@route('PUT', r'/api/c/(\d+)/assets/(\d+)', roles=ROLE_WRITE)
def r_asset_update(ctx, body, cid, aid):
    assets.update_asset(ctx.conn, cid, ctx.user, aid, body, ctx.ip)
    return {'ok': True}


@route('POST', r'/api/c/(\d+)/assets/(\d+)/dispose', roles=ROLE_WRITE)
def r_asset_dispose(ctx, body, cid, aid):
    return assets.dispose_asset(ctx.conn, cid, ctx.user, aid, body, ctx.ip)


@route('GET', r'/api/c/(\d+)/depreciation')
def r_depreciation_preview(ctx, q, cid):
    company_guard(ctx.conn, cid)
    d = parse_date(q1(q, 'date', today()))
    return assets.depreciation_preview(ctx.conn, cid, q1(q, 'year', d.year, int), q1(q, 'month', d.month, int))


@route('POST', r'/api/c/(\d+)/depreciation/run', roles=ROLE_WRITE)
def r_depreciation_run(ctx, body, cid):
    company_guard(ctx.conn, cid)
    try:
        y, m = int(body.get('year')), int(body.get('month'))
    except (TypeError, ValueError):
        raise HttpError(400, "Year and month are required.")
    return {'journal_id': assets.run_depreciation(ctx.conn, cid, ctx.user, y, m, bool(body.get('submit', True)), ctx.ip)}


@route('GET', r'/api/c/(\d+)/assets-fiscal')
def r_assets_fiscal(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return assets.fiscal_comparison(ctx.conn, cid, q1(q, 'year', dt.date.today().year, int))


# ------------------------------------------ PSAK 71 / PSAK 73 / investments

def _ym_body(body):
    try:
        return int(body.get('year')), int(body.get('month'))
    except (TypeError, ValueError):
        raise HttpError(400, "Year and month are required.")


@route('GET', r'/api/c/(\d+)/ecl')
def r_ecl(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return psak.ecl(ctx.conn, cid, date_param(q, 'as_of', today()), q1(q, 'source', 'auto'))


@route('PUT', r'/api/c/(\d+)/ecl/config', roles=ROLE_WRITE)
def r_ecl_config(ctx, body, cid):
    company_guard(ctx.conn, cid)
    return psak.save_ecl_config(ctx.conn, cid, ctx.user, body, ctx.ip)


@route('POST', r'/api/c/(\d+)/ecl/run', roles=ROLE_WRITE)
def r_ecl_run(ctx, body, cid):
    company_guard(ctx.conn, cid)
    as_of = parse_date(body.get('as_of') or today()).isoformat()
    return {'journal_id': psak.run_ecl(ctx.conn, cid, ctx.user, as_of, bool(body.get('submit', True)), ctx.ip,
                                       body.get('source') or 'auto')}


AR_COLS = {
    'customer_code': ('kode pelanggan', 'customer code', 'kode customer', 'kode'),
    'customer_name': ('nama pelanggan', 'customer name', 'nama customer', 'pelanggan', 'customer', 'nama'),
    'invoice': ('no invoice', 'nomor invoice', 'no faktur', 'nomor faktur', 'invoice', 'faktur', 'no dokumen', 'dokumen'),
    'invoice_date': ('tanggal invoice', 'tgl invoice', 'tanggal faktur', 'invoice date', 'tanggal', 'tgl'),
    'due_date': ('jatuh tempo', 'tanggal jatuh tempo', 'tgl jatuh tempo', 'due date', 'due'),
    'amount': ('sisa piutang', 'saldo piutang', 'outstanding', 'saldo', 'sisa', 'piutang', 'amount', 'nilai'),
    'account_code': ('akun piutang', 'chart of account', 'kode akun', 'account'),
}


def parse_xl_date(v):
    """Date from an Excel cell: serial number, yyyy-mm-dd, dd/mm/yyyy or dd-mm-yyyy. Empty = None."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, (int, float)) or re.fullmatch(r'\d{5}(\.\d+)?', str(v).strip()):
        return (dt.date(1899, 12, 30) + dt.timedelta(days=int(float(v)))).isoformat()
    t = str(v).strip()[:10]
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y', '%Y/%m/%d'):
        try:
            return dt.datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(t)


@route('GET', r'/api/c/(\d+)/ecl/upload-template', raw=True)
def r_ecl_template(ctx, q, cid):
    co = company_guard(ctx.conn, cid)
    cfg = psak.ecl_config(ctx.conn, cid)
    accts = rows(ctx.conn.execute(f"SELECT code, name FROM accounts WHERE id IN ({','.join('?' * len(cfg['receivable_account_ids'])) or 'NULL'})",
                                  cfg['receivable_account_ids']))
    cust = rows(ctx.conn.execute("SELECT code, name FROM partners WHERE company_id=? AND kind<>'SUPPLIER' AND is_active=1 ORDER BY code",
                                 (cid,)))
    data = exporters.build_xlsx([
        {'name': 'Data AR', 'columns': [{'label': 'Kode Pelanggan', 'width': 16}, {'label': 'Nama Pelanggan', 'width': 34},
                                        {'label': 'No. Invoice', 'width': 20}, {'label': 'Tanggal Invoice', 'width': 16},
                                        {'label': 'Jatuh Tempo', 'width': 16}, {'label': 'Sisa Piutang (Rp)', 'width': 20},
                                        {'label': 'Akun Piutang', 'width': 22}],
         'rows': [[c['code'], c['name'], '', '', '', '', accts[0]['code'] if len(accts) == 1 else ''] for c in cust[:200]]},
        {'name': 'Petunjuk', 'columns': [{'label': 'Petunjuk', 'width': 110}], 'rows': [[x] for x in (
            f"Data umur piutang (AR aging) {co['name']} untuk perhitungan PSAK 71.",
            "Satu baris per invoice yang masih terbuka. Kolom wajib: Tanggal Invoice (atau Jatuh Tempo) dan Sisa Piutang (Rp).",
            "Jatuh Tempo kosong = Tanggal Invoice + termin standar di Pengaturan PSAK 71.",
            "Tanggal boleh format Excel, 2026-12-31 atau 31/12/2026. Angka boleh 1.500.000 atau 1500000.",
            "Kode Pelanggan dicocokkan dengan Master Data pelanggan; kalau tidak ada, Nama Pelanggan dipakai apa adanya.",
            "Sisa piutang negatif = kelebihan bayar / uang muka pelanggan (tidak dihitung ECL).",
            "Akun Piutang (opsional) = kode akun di Chart of Account, untuk rekonsiliasi per akun.",
            "Upload untuk satu tanggal menggantikan upload sebelumnya di tanggal yang sama.",
            "Akun piutang: " + ', '.join(f"{a['code']} {a['name']}" for a in accts),
        )]},
    ])
    return data, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'template-data-AR-PSAK71.xlsx'


@route('POST', r'/api/c/(\d+)/ecl/upload', roles=ROLE_WRITE)
def r_ecl_upload(ctx, body, cid):
    company_guard(ctx.conn, cid)
    as_of = parse_date(body.get('as_of') or today()).isoformat()
    fname = body.get('filename') or 'x.xlsx'
    try:
        table = exporters.read_table(fname, base64.b64decode(body.get('data') or '', validate=True))
    except Exception as e:
        raise HttpError(400, f"File tidak bisa dibaca: {e}")
    hrow, idx = None, {}
    for n, r in enumerate(table[:15]):
        heads = [_ob_head(x) for x in r]
        found = {}
        for k, alts in AR_COLS.items():
            for a in alts:
                if a in heads and heads.index(a) not in found.values():
                    found[k] = heads.index(a)
                    break
        if 'amount' in found and ('invoice_date' in found or 'due_date' in found):
            hrow, idx = n, found
            break
    if hrow is None:
        raise HttpError(400, "Kolom tidak ditemukan. Wajib ada 'Sisa Piutang (Rp)' dan 'Tanggal Invoice' atau 'Jatuh Tempo'. "
                             "Gunakan template.")
    items, errors = [], []
    for n, r in enumerate(table[hrow + 1:], start=hrow + 2):
        def g(k):
            i = idx.get(k)
            return r[i] if i is not None and i < len(r) else ''
        if not str(g('amount')).strip():
            continue
        try:
            amt = parse_amount(g('amount'))
        except (ValueError, AccountingError):
            errors.append({'row': n, 'error': 'Sisa piutang bukan angka'}); continue
        if not amt:
            continue
        try:
            inv_d, due_d = parse_xl_date(g('invoice_date')), parse_xl_date(g('due_date'))
        except ValueError as e:
            errors.append({'row': n, 'error': f'Tanggal tidak valid: {e}'}); continue
        if not inv_d and not due_d:
            errors.append({'row': n, 'error': 'Tanggal Invoice dan Jatuh Tempo kosong'}); continue
        if (inv_d or due_d) > as_of and amt > 0 and inv_d and inv_d > as_of:
            errors.append({'row': n, 'error': f'Tanggal invoice {inv_d} sesudah tanggal perhitungan {as_of}'}); continue
        code = str(g('account_code')).strip()
        if re.fullmatch(r'\d{13}', code):
            code = f"{code[:3]}-{code[3:6]}-{code[6:9]}-{code[9:]}"
        items.append({'row_no': n, 'customer_code': str(g('customer_code')).strip() or None,
                      'customer_name': str(g('customer_name')).strip() or None, 'invoice': str(g('invoice')).strip() or None,
                      'invoice_date': inv_d or due_d, 'due_date': due_d, 'account_code': code or None, 'amount': amt})
    if errors:
        raise AccountingError(f"File ditolak: {len(errors)} kesalahan. Tidak ada data yang disimpan.", details=errors)
    return psak.save_ecl_upload(ctx.conn, cid, ctx.user, as_of, fname, items, ctx.ip)


@route('DELETE', r'/api/c/(\d+)/ecl/upload', roles=ROLE_WRITE)
def r_ecl_upload_delete(ctx, body, cid):
    company_guard(ctx.conn, cid)
    psak.delete_ecl_upload(ctx.conn, cid, ctx.user, parse_date(body.get('as_of') or today()).isoformat(), ctx.ip)
    return {'ok': True}


@route('GET', r'/api/c/(\d+)/leases')
def r_leases(ctx, q, cid):
    company_guard(ctx.conn, cid)
    as_of = date_param(q, 'as_of', today())
    return {'as_of': as_of, 'leases': psak.lease_register(ctx.conn, cid, as_of)}


@route('GET', r'/api/c/(\d+)/leases/(\d+)')
def r_lease(ctx, q, cid, lid):
    company_guard(ctx.conn, cid)
    return psak.lease_detail(ctx.conn, cid, int(lid))


@route('POST', r'/api/c/(\d+)/leases', roles=ROLE_WRITE)
def r_lease_create(ctx, body, cid):
    company_guard(ctx.conn, cid)
    return psak.create_lease(ctx.conn, cid, ctx.user, body, ctx.ip)


@route('DELETE', r'/api/c/(\d+)/leases/(\d+)', roles=ROLE_WRITE)
def r_lease_delete(ctx, body, cid, lid):
    company_guard(ctx.conn, cid)
    psak.delete_lease(ctx.conn, cid, ctx.user, int(lid), ctx.ip)
    return {'ok': True}


@route('GET', r'/api/c/(\d+)/lease-run')
def r_lease_run_preview(ctx, q, cid):
    company_guard(ctx.conn, cid)
    d = parse_date(q1(q, 'date', today()))
    return psak.lease_run_preview(ctx.conn, cid, q1(q, 'year', d.year, int), q1(q, 'month', d.month, int))


@route('POST', r'/api/c/(\d+)/lease-run', roles=ROLE_WRITE)
def r_lease_run(ctx, body, cid):
    company_guard(ctx.conn, cid)
    y, m = _ym_body(body)
    return {'journal_id': psak.run_leases(ctx.conn, cid, ctx.user, y, m, bool(body.get('submit', True)), ctx.ip)}


@route('GET', r'/api/c/(\d+)/investments')
def r_investments(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return psak.investments(ctx.conn, cid, date_param(q, 'as_of', today()))


@route('GET', r'/api/c/(\d+)/investments/(\d+)')
def r_investment(ctx, q, cid, iid):
    company_guard(ctx.conn, cid)
    return psak.investment_detail(ctx.conn, cid, int(iid))


@route('GET', r'/api/c/(\d+)/investments/(\d+)/investee-profit')
def r_investee_profit(ctx, q, cid, iid):
    company_guard(ctx.conn, cid)
    return psak.investee_profit(ctx.conn, cid, int(iid), date_param(q, 'from', today()[:4] + '-01-01'),
                                date_param(q, 'to', today()))


@route('POST', r'/api/c/(\d+)/investments', roles=ROLE_WRITE)
def r_investment_create(ctx, body, cid):
    company_guard(ctx.conn, cid)
    return psak.create_investment(ctx.conn, cid, ctx.user, body, ctx.ip)


@route('POST', r'/api/c/(\d+)/investments/(\d+)/moves', roles=ROLE_WRITE)
def r_investment_move(ctx, body, cid, iid):
    company_guard(ctx.conn, cid)
    return psak.investment_move(ctx.conn, cid, ctx.user, int(iid), body, ctx.ip)


# ------------------------------------------------------ FX revaluation

def _rates_from(q_or_body, is_query=True):
    if is_query:
        return {k[5:].upper(): v[0] for k, v in q_or_body.items() if k.startswith('rate_') and v and v[0]}
    return {k.upper(): v for k, v in (q_or_body.get('rates') or {}).items()}


@route('GET', r'/api/c/(\d+)/fx-revaluation')
def r_fx_preview(ctx, q, cid):
    company_guard(ctx.conn, cid)
    try:
        return fx.preview(ctx.conn, cid, date_param(q, 'as_of', today()), _rates_from(q))
    except ValueError:
        raise HttpError(400, "Invalid rate.")


@route('POST', r'/api/c/(\d+)/fx-revaluation', roles=ROLE_WRITE)
def r_fx_run(ctx, body, cid):
    company_guard(ctx.conn, cid)
    try:
        rates = {k: float(v) for k, v in _rates_from(body, False).items() if v not in (None, '')}
    except (TypeError, ValueError):
        raise HttpError(400, "Invalid rate.")
    if any(v <= 0 for v in rates.values()):
        raise HttpError(400, "Rates must be positive.")
    return fx.run(ctx.conn, cid, ctx.user, parse_date(body.get('as_of')).isoformat(), rates, bool(body.get('submit', True)), ctx.ip)


# --------------------------------------------------------- general ledger

@route('GET', r'/api/c/(\d+)/ledger')
def general_ledger(ctx, q, cid):
    company_guard(ctx.conn, cid)
    d_from = date_param(q, 'from', today()[:8] + '01')
    d_to = date_param(q, 'to', today())
    book = book_for(ctx.conn, cid, q)
    code, code_to = q1(q, 'account'), q1(q, 'account_to')
    sel = [a for a in book.postable() if (not code or a['code'] >= code) and (not code_to or a['code'] <= code_to)
           and (not code or code_to or a['code'] == code)]
    begin = book.cumulative(day_before(d_from)) if d_from > book.go_live else {c: book.opening(c) for c in book.accounts}
    params = [cid, d_from, d_to]
    extra = ''
    b_sql, b_par = book.branch_sql()
    extra += ' ' + b_sql
    params += b_par
    if book.cost_center_id:
        extra += ' AND l.cost_center_id=?'; params.append(book.cost_center_id)
    codes = {a['code'] for a in sel}
    lines = rows(ctx.conn.execute(
        "SELECT a.code, j.id journal_id, j.number, j.date, j.journal_type, j.description jdesc, j.counterparty, l.description, "
        "l.debit, l.credit, c.code cc FROM journal_lines l JOIN journals j ON j.id=l.journal_id JOIN accounts a ON a.id=l.account_id "
        "LEFT JOIN cost_centers c ON c.id=l.cost_center_id "
        f"WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' AND j.date BETWEEN ? AND ? {extra} "
        "ORDER BY a.code, j.date, j.number, l.line_no", params))
    by = {}
    for l in lines:
        if l['code'] in codes:
            by.setdefault(l['code'], []).append(l)
    out = []
    for a in sel:
        ent = by.get(a['code'], [])
        ob = begin.get(a['code'], 0)
        if not ent and not ob and not code:
            continue
        sign = 1 if a['normal_balance'] == 'D' else -1
        run = ob
        for e in ent:
            run += e['debit'] - e['credit']
            e['balance'] = run * sign
        out.append({'code': a['code'], 'name': a['name'], 'normal_balance': a['normal_balance'], 'category': a['category'],
                    'opening': ob * sign, 'debit': sum(e['debit'] for e in ent), 'credit': sum(e['credit'] for e in ent),
                    'closing': run * sign, 'entries': ent})
    return {'from': d_from, 'to': d_to, 'accounts': out}


@route('GET', r'/api/c/(\d+)/trial-balance')
def trial_balance(ctx, q, cid):
    company_guard(ctx.conn, cid)
    d_from = date_param(q, 'from', today()[:4] + '-01-01')
    d_to = date_param(q, 'to', today())
    book = book_for(ctx.conn, cid, q)
    begin = book.cumulative(day_before(d_from)) if d_from > book.go_live else {c: book.opening(c) for c in book.accounts}
    mv = book.sums(d_from, d_to)
    # debit / credit = every posted entry of the company's books; adj_* = the Adjustment (AJ) part of it;
    # el_* = elimination entries at consolidation level (scope CONSOL, kept by the group parent), outside the books
    adj = book.sums(d_from, d_to, only_types=('AJ',))
    el = book.consol_sums(d_from, d_to)
    accts = rows(ctx.conn.execute("SELECT id, code, name, category, parent_id, is_header, normal_balance FROM accounts "
                                  "WHERE company_id=? ORDER BY code", (cid,)))
    by_id = {a['id']: a for a in accts}
    for a in accts:
        d, c = mv.get(a['code'], (0, 0)) if not a['is_header'] else (0, 0)
        ad, ac = adj.get(a['code'], (0, 0)) if not a['is_header'] else (0, 0)
        ed, ec = el.get(a['code'], (0, 0)) if not a['is_header'] else (0, 0)
        a.update({'opening': begin.get(a['code'], 0) if not a['is_header'] else 0, 'debit': d, 'credit': c,
                  'adj_debit': ad, 'adj_credit': ac, 'el_debit': ed, 'el_credit': ec})
        a['ending'] = a['opening'] + d - c
        a['ending_el'] = a['ending'] + ed - ec
        lvl, p = 0, a['parent_id']
        while p and lvl < 10:
            lvl += 1
            p = by_id[p]['parent_id']
        a['level'] = lvl
    for a in accts:
        if not a['is_header']:
            p = a['parent_id']
            while p:
                h = by_id[p]
                for k in ('opening', 'debit', 'credit', 'ending', 'adj_debit', 'adj_credit', 'el_debit', 'el_credit', 'ending_el'):
                    h[k] += a[k]
                p = h['parent_id']
    post = [a for a in accts if not a['is_header']]
    totals = {k: sum(a[k] for a in post) for k in ('opening', 'debit', 'credit', 'ending', 'adj_debit', 'adj_credit', 'el_debit', 'el_credit', 'ending_el')}
    totals['opening_debit'] = sum(a['opening'] for a in post if a['opening'] > 0)
    totals['opening_credit'] = -sum(a['opening'] for a in post if a['opening'] < 0)
    totals['ending_debit'] = sum(a['ending'] for a in post if a['ending'] > 0)
    totals['ending_credit'] = -sum(a['ending'] for a in post if a['ending'] < 0)
    # per Business Area / Segment, for the split rows on the Trial Balance: balance at From (opening split per area +
    # earlier movements of the area's branches) and the movement of the period (from the journal's branch)
    areas = {}

    def area(code, ba, sg):
        k = (ba or None, sg or None)
        lst = areas.setdefault(code, {})
        return lst.setdefault(k, {'business_area': k[0], 'segment': k[1], 'opening': 0, 'debit': 0, 'credit': 0})
    fba, fsg = book.area or ('', '')
    for code, splits in book.opening_by_area().items():
        for (ba, sg), v in splits.items():
            if (not fba or ba == fba) and (not fsg or sg == fsg) and not (book.branch_id or book.cost_center_id):
                area(code, ba, sg)['opening'] += v
    if d_from > book.go_live:
        for code, v in book.sums_by_area('0001-01-01', day_before(d_from)).items():
            for ba, sg, d, c in v:
                area(code, ba, sg)['opening'] += d - c
    for code, v in book.sums_by_area(d_from, d_to, exclude_types=('AJ',)).items():
        for ba, sg, d, c in v:
            x = area(code, ba, sg)
            x['debit'] += d
            x['credit'] += c
    areas = {k: sorted([x for x in v.values() if x['opening'] or x['debit'] or x['credit']],
                       key=lambda x: (x['business_area'] is None, x['business_area'] or '', x['segment'] is None, x['segment'] or ''))
             for k, v in areas.items()}
    return {'from': d_from, 'to': d_to, 'accounts': accts, 'totals': totals, 'areas': {k: v for k, v in areas.items() if v},
            'balanced': totals['debit'] == totals['credit'] and (book._filtered() or totals['ending'] == 0),
            'filtered': book._filtered()}


# ------------------------------------------------------------ statements

@route('GET', r'/api/c/(\d+)/balance-sheet')
def r_balance_sheet(ctx, q, cid):
    company_guard(ctx.conn, cid)
    as_of = date_param(q, 'as_of', today())
    cmp = q1(q, 'compare_to')
    book = Book(ctx.conn, [cid])
    bs = reports.bs_layout(reports.balance_sheet(book, as_of, parse_date(cmp).isoformat() if cmp else None), ctx.conn)
    bs['tb_check'] = reports.bs_reconcile(book, bs)
    return bs


@route('GET', r'/api/c/(\d+)/income-statement')
def r_income_statement(ctx, q, cid):
    company_guard(ctx.conn, cid)
    book = book_for(ctx.conn, cid, q)
    if q1(q, 'mode') == 'monthly':
        return reports.income_statement_monthly(book, q1(q, 'year', int(today()[:4]), int))
    d_from = date_param(q, 'from', today()[:4] + '-01-01')
    d_to = date_param(q, 'to', today())
    cf, ct = q1(q, 'compare_from'), q1(q, 'compare_to')
    return reports.income_statement(ctx.conn, book, d_from, d_to, cf, ct)


@route('GET', r'/api/c/(\d+)/cash-flow')
def r_cash_flow(ctx, q, cid):
    company_guard(ctx.conn, cid)
    book = Book(ctx.conn, [cid])
    d_from = date_param(q, 'from', today()[:4] + '-01-01')
    d_to = date_param(q, 'to', today())
    cur = reports.cash_flow(book, d_from, d_to)
    cur['compare'] = reports.cash_flow(book, reports.prior_year_same(d_from), reports.prior_year_same(d_to)) \
        if reports.prior_year_same(d_from) >= book.go_live else None
    return cur


@route('GET', r'/api/c/(\d+)/equity')
def r_equity(ctx, q, cid):
    company_guard(ctx.conn, cid)
    d_from = date_param(q, 'from', today()[:4] + '-01-01')
    d_to = date_param(q, 'to', today())
    return reports.equity_changes(Book(ctx.conn, [cid]), d_from, d_to)


@route('GET', r'/api/c/(\d+)/calk')
def r_calk(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return calk.generate(ctx.conn, cid, date_param(q, 'as_of', today()))


@route('PUT', r'/api/c/(\d+)/calk/(\d+)', roles=ROLE_WRITE)
def r_calk_update(ctx, body, cid, no):
    company_guard(ctx.conn, cid)
    year = int(body.get('year') or 0)
    if no < 1 or no > 15 or year < 2000:
        raise HttpError(400, "Invalid note or year.")
    text = (body.get('narrative') or '').strip()
    prev = one(ctx.conn.execute("SELECT narrative FROM notes WHERE company_id=? AND year=? AND note_no=?", (cid, year, no)))
    if body.get('reset'):
        ctx.conn.execute("DELETE FROM notes WHERE company_id=? AND year=? AND note_no=?", (cid, year, no))
    else:
        if not text or len(text) > 20000:
            raise HttpError(400, "Narrative must be 1–20,000 characters.")
        ctx.conn.execute("INSERT INTO notes(company_id,year,note_no,narrative,updated_by,updated_at) VALUES (?,?,?,?,?,datetime('now')) "
                         "ON CONFLICT(company_id,year,note_no) DO UPDATE SET narrative=excluded.narrative, updated_by=excluded.updated_by, "
                         "updated_at=excluded.updated_at", (cid, year, no, text, ctx.user['id']))
    audit(ctx.conn, ctx.user['id'], cid, 'RESET' if body.get('reset') else 'UPDATE', 'calk_note', f"{year}-{no}",
          {'before': prev['narrative'] if prev else None, 'after': None if body.get('reset') else text}, ctx.ip)
    return {'ok': True}


@route('GET', r'/api/c/(\d+)/calk\.docx', raw=True)
def r_calk_docx(ctx, q, cid):
    company_guard(ctx.conn, cid)
    as_of = date_param(q, 'as_of', today())
    d = calk.generate(ctx.conn, cid, as_of)
    blocks = []
    for n in d['notes']:
        blocks.append({'type': 'h1', 'text': f"{n['no']}. {n['title'].upper()}"})
        blocks.append({'type': 'p', 'text': n['narrative']})
        for t in n['tables']:
            conv = lambda r: [v / 100 if isinstance(v, int) and t['types'][i] == 'money' else v for i, v in enumerate(r)]
            blocks.append({'type': 'table', 'title': t.get('title'), 'columns': t['columns'], 'types': t['types'],
                           'rows': [conv(r) for r in t['rows']], 'total': conv(t['total']) if t.get('total') else None})
        if n['xref']:
            blocks.append({'type': 'p', 'text': 'Referensi silang: ' + '; '.join(
                f"{x['line_id']} ({'Laporan Posisi Keuangan' if x['statement'] == 'BS' else 'Laporan Laba Rugi'}) Rp {x['amount'] / 100:,.0f}"
                for x in n['xref'])})
    doc = {'title': d['company']['name'], 'subtitle': f"Catatan atas Laporan Keuangan — untuk periode yang berakhir {d['as_of_label']} "
                                                       f"(dalam Rupiah)", 'blocks': blocks}
    return exporters.build_docx(doc), 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', \
        f"CaLK-{d['company']['code']}-{as_of}.docx"


@route('GET', r'/api/c/(\d+)/validation')
def r_validation(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return reports.validation(ctx.conn, Book(ctx.conn, [cid]), cid, date_param(q, 'as_of', today()))


@route('GET', r'/api/c/(\d+)/dashboard')
def r_dashboard(ctx, q, cid):
    company_guard(ctx.conn, cid)
    year = q1(q, 'year', int(today()[:4]), int)
    m_from, m_to = q1(q, 'from_m', 1, int), q1(q, 'to_m', 12, int)
    if not (1 <= m_from <= m_to <= 12):
        raise HttpError(400, "Invalid month range.")
    book = book_for(ctx.conn, cid, q)
    d = reports.dashboard(ctx.conn, book, year, m_from, m_to)
    d['ratios'] = reports.ratios(ctx.conn, book, d['to'] if d['to'] <= today() else today())['ratios']
    d['pending'] = ctx.conn.execute("SELECT COUNT(*) FROM journals WHERE company_id=? AND status='SUBMITTED'", (cid,)).fetchone()[0]
    return d


@route('GET', r'/api/c/(\d+)/ratios')
def r_ratios(ctx, q, cid):
    company_guard(ctx.conn, cid)
    book = Book(ctx.conn, [cid])
    as_of = date_param(q, 'as_of', today())
    out = reports.ratios(ctx.conn, book, as_of)
    # 12-month trend of each ratio (month ends of the as_of year)
    y = int(as_of[:4])
    trend = {}
    for m in range(1, 13):
        d = month_end(y, m).isoformat()
        if d > as_of:
            d = as_of
        r = reports.ratios(ctx.conn, book, d)['ratios']
        for x in r:
            trend.setdefault(x['key'], []).append(x['value'])
        if d == as_of:
            break
    out['trend'] = trend
    return out


@route('PUT', r'/api/ratios/(\d+)', roles=ROLE_ADMIN + ('approver',))
def r_ratio_update(ctx, body, rid):
    r = one(ctx.conn.execute("SELECT * FROM ratio_config WHERE id=?", (rid,)))
    if not r:
        raise HttpError(404, "Ratio not found.")
    formula = (body.get('formula') or r['formula']).strip()
    # validate the formula against a representative variable set
    reports.safe_eval(formula, {k: 1.0 for k in ['revenue', 'cogs', 'gross_profit', 'opex', 'operating_profit', 'other_income',
                                                 'other_expense', 'pbt', 'tax_expense', 'net_profit', 'depreciation', 'ebitda',
                                                 'current_assets', 'non_current_assets', 'total_assets', 'current_liabilities',
                                                 'non_current_liabilities', 'total_liabilities', 'total_equity', 'cash',
                                                 'receivables', 'inventory', 'avg_total_assets', 'avg_equity', 'annual_factor', 'months']})
    direction = body.get('direction') or r['direction']
    if direction not in ('HIGHER', 'LOWER'):
        raise HttpError(400, "Direction must be HIGHER or LOWER.")
    healthy, attention = float(body.get('healthy', r['healthy'])), float(body.get('attention', r['attention']))
    if direction == 'HIGHER' and healthy < attention or direction == 'LOWER' and healthy > attention:
        raise HttpError(400, "Healthy threshold must be better than the attention threshold.")
    ctx.conn.execute("UPDATE ratio_config SET name=?, formula=?, unit=?, direction=?, healthy=?, attention=? WHERE id=?",
                     ((body.get('name') or r['name'])[:80], formula, (body.get('unit') or r['unit'])[:4], direction, healthy, attention, rid))
    audit(ctx.conn, ctx.user['id'], None, 'UPDATE', 'ratio_config', r['key'], {'before': r, 'after': body}, ctx.ip)
    return {'ok': True}


@route('POST', r'/api/ratios', roles=ROLE_ADMIN + ('approver',))
def r_ratio_create(ctx, body):
    key = re.sub(r'[^a-z0-9_]', '', (body.get('key') or body.get('name') or '').lower().replace(' ', '_'))[:30]
    if not key or ctx.conn.execute("SELECT 1 FROM ratio_config WHERE key=?", (key,)).fetchone():
        raise HttpError(400, "Ratio key is missing or already exists.")
    ctx.conn.execute("INSERT INTO ratio_config(key,name,formula,unit,direction,healthy,attention,description,sort) VALUES (?,?,?,?,?,?,?,?,99)",
                     (key, body.get('name') or key, '1', body.get('unit') or '%', 'HIGHER', 1, 0, body.get('description') or ''))
    rid = ctx.conn.execute("SELECT id FROM ratio_config WHERE key=?", (key,)).fetchone()[0]
    return r_ratio_update(ctx, body, rid)


# -------------------------------------------------------------- budget

@route('GET', r'/api/c/(\d+)/budget')
def r_budget(ctx, q, cid):
    company_guard(ctx.conn, cid)
    year = q1(q, 'year', int(today()[:4]), int)
    book = Book(ctx.conn, [cid])
    act = book.monthly(year)
    accts = [a for a in book.postable() if a['category'] in ('REVENUE', 'COGS', 'OPEX', 'OTHER_INCOME', 'OTHER_EXPENSE', 'TAX_EXPENSE')]
    bud = {}
    for r in ctx.conn.execute("SELECT a.code, b.month, b.amount FROM budgets b JOIN accounts a ON a.id=b.account_id "
                              "WHERE b.company_id=? AND b.year=?", (cid, year)):
        bud.setdefault(r['code'], [0] * 12)[r['month'] - 1] = r['amount']
    out = []
    for a in accts:
        sign = -1 if a['category'] in ('REVENUE', 'OTHER_INCOME') else 1  # presentation sign, same as budgets
        out.append({'id': a['id'], 'code': a['code'], 'name': a['name'], 'category': a['category'], 'normal_balance': a['normal_balance'],
                    'budget': bud.get(a['code'], [0] * 12), 'actual': [v * sign for v in act.get(a['code'], [0] * 12)]})
    # simple forecast: YTD actual + remaining months at budget x YTD achievement ratio
    last_m = 12 if str(year) < today()[:4] else (int(today()[5:7]) - 1 if str(year) == today()[:4] else 0)
    return {'year': year, 'accounts': out, 'closed_months': last_m}


@route('PUT', r'/api/c/(\d+)/budget', roles=ROLE_WRITE)
def r_budget_save(ctx, body, cid):
    company_guard(ctx.conn, cid)
    year = int(body.get('year') or 0)
    cells = body.get('cells') or []
    valid = {r[0] for r in ctx.conn.execute("SELECT id FROM accounts WHERE company_id=? AND is_header=0", (cid,))}
    n = 0
    for c in cells[:5000]:
        aid, m = int(c.get('account_id')), int(c.get('month'))
        if aid not in valid or not 1 <= m <= 12:
            raise HttpError(400, "Invalid budget cell.")
        ctx.conn.execute("INSERT INTO budgets(company_id,account_id,year,month,amount) VALUES (?,?,?,?,?) "
                         "ON CONFLICT(company_id,account_id,year,month) DO UPDATE SET amount=excluded.amount",
                         (cid, aid, year, m, to_minor(c.get('amount'))))
        n += 1
    audit(ctx.conn, ctx.user['id'], cid, 'UPDATE', 'budget', year, {'cells': n}, ctx.ip)
    return {'saved': n}


# ---------------------------------------------------------------- tax

@route('GET', r'/api/c/(\d+)/tax')
def r_tax(ctx, q, cid):
    company_guard(ctx.conn, cid)
    year = q1(q, 'year', int(today()[:4]), int)
    return reports.tax_summary(ctx.conn, Book(ctx.conn, [cid]), cid, year)


def _tax_period(q):
    y, m = q1(q, 'year', int(today()[:4]), int), q1(q, 'month', int(today()[5:7]), int)
    if not 1 <= m <= 12 or not 2000 <= y <= 2100:
        raise HttpError(400, "Invalid tax period.")
    return y, m


@route('GET', r'/api/c/(\d+)/tax/efaktur')
def r_efaktur(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return taxdocs.output_invoices(ctx.conn, cid, *_tax_period(q))


@route('GET', r'/api/c/(\d+)/tax/efaktur\.xml', raw=True)
def r_efaktur_xml(ctx, q, cid):
    c = company_guard(ctx.conn, cid)
    y, m = _tax_period(q)
    data = taxdocs.efaktur_xml(taxdocs.output_invoices(ctx.conn, cid, y, m))
    audit(ctx.conn, ctx.user['id'], cid, 'EXPORT', 'tax', f'efaktur-{y}-{m:02d}', {'format': 'xml'}, ctx.ip)
    return data, 'application/xml', f"efaktur-{c['code']}-{y}{m:02d}.xml"


@route('GET', r'/api/c/(\d+)/tax/withholding')
def r_withholding(ctx, q, cid):
    company_guard(ctx.conn, cid)
    return taxdocs.withholding_slips(ctx.conn, cid, *_tax_period(q))


@route('PUT', r'/api/c/(\d+)/tax-codes/(\d+)', roles=ROLE_ADMIN + ('approver',))
def r_tax_code_update(ctx, body, cid, tid):
    t = one(ctx.conn.execute("SELECT * FROM tax_codes WHERE id=? AND company_id=?", (tid, cid)))
    if not t:
        raise HttpError(404, "Tax code not found.")
    rate, dpp = float(body.get('rate', t['rate'])), float(body.get('dpp_factor', t['dpp_factor']))
    if not (0 <= rate <= 100) or not (0 < dpp <= 1):
        raise HttpError(400, "Rate must be 0–100% and DPP factor in (0, 1].")
    acct = body.get('account_id', t['account_id'])
    if acct and not ctx.conn.execute("SELECT 1 FROM accounts WHERE id=? AND company_id=? AND is_header=0", (acct, cid)).fetchone():
        raise HttpError(400, "Invalid account.")
    ctx.conn.execute("UPDATE tax_codes SET name=?, rate=?, dpp_factor=?, account_id=?, legal_basis=?, is_active=? WHERE id=?",
                     ((body.get('name') or t['name'])[:120], rate, dpp, acct, (body.get('legal_basis') or t['legal_basis'] or '')[:200],
                      0 if body.get('is_active') in (0, False) else 1, tid))
    audit(ctx.conn, ctx.user['id'], cid, 'UPDATE', 'tax_code', t['code'], {'before': {k: t[k] for k in ('rate', 'dpp_factor', 'account_id')}, 'after': body}, ctx.ip)
    return {'ok': True}


@route('POST', r'/api/c/(\d+)/tax-codes', roles=ROLE_ADMIN + ('approver',))
def r_tax_code_create(ctx, body, cid):
    code = (body.get('code') or '').strip().upper()[:20]
    tt = body.get('tax_type')
    if not code or tt not in ('PPN_OUT', 'PPN_IN', 'PPH21', 'PPH22', 'PPH23', 'PPH4_2', 'PPH15', 'PPH26', 'PPH25', 'PPH_BADAN'):
        raise HttpError(400, "Code and a valid tax type are required.")
    try:
        tid = ctx.conn.execute("INSERT INTO tax_codes(company_id,code,name,tax_type,rate) VALUES (?,?,?,?,0)",
                               (cid, code, body.get('name') or code, tt)).lastrowid
    except Exception:
        raise HttpError(409, "Tax code exists.")
    return r_tax_code_update(ctx, body, cid, tid)


SETTING_RULES = {
    'approval_required': ('0', '1'), 'segregation_of_duties': ('0', '1'),
    'pph_badan_scheme': ('NORMAL', 'PASAL_31E', 'PP55_FINAL'),
}


@route('PUT', r'/api/c/(\d+)/settings', roles=ROLE_ADMIN)
def r_settings(ctx, body, cid):
    company_guard(ctx.conn, cid)
    changes = {}
    for k, v in body.items():
        v = str(v)
        if k in SETTING_RULES:
            if v not in SETTING_RULES[k]:
                raise HttpError(400, f"Invalid value for {k}.")
        elif k in ('pph_badan_rate', 'pp55_rate'):
            if not (0 <= float(v) <= 100):
                raise HttpError(400, f"Invalid rate for {k}.")
        else:
            raise HttpError(400, f"Unknown setting {k}.")
        old = get_setting(ctx.conn, cid, k)
        ctx.conn.execute("INSERT INTO settings(company_id,key,value) VALUES (?,?,?) ON CONFLICT(company_id,key) DO UPDATE SET value=excluded.value",
                         (cid, k, v))
        changes[k] = [old, v]
    audit(ctx.conn, ctx.user['id'], cid, 'UPDATE', 'settings', cid, changes, ctx.ip)
    return {'ok': True}


# ------------------------------------------------------- consolidation

def _group_parent(conn, q):
    parent = q1(q, 'parent', None, int)
    if parent is None:
        r = conn.execute(
            "SELECT id FROM companies p WHERE is_active=1 AND parent_id IS NULL AND EXISTS (SELECT 1 FROM companies s WHERE "
            "s.parent_id=p.id AND s.is_active=1 AND COALESCE(s.entity_status,'SUBSIDIARY_DIRECT')='SUBSIDIARY_DIRECT') ORDER BY id LIMIT 1").fetchone()
        if not r:
            raise HttpError(404, "No consolidation group configured: set a company's status to subsidiary of a parent.")
        parent = r[0]
    return parent


@route('GET', r'/api/consolidation/group')
def r_consolidation_group(ctx, q):
    """The consolidation group: its parent (where elimination entries are kept) and members."""
    parent = _group_parent(ctx.conn, q)
    ids = group_members(ctx.conn, parent)
    ents = rows(ctx.conn.execute(f"SELECT id, code, name, company_code FROM companies WHERE id IN ({','.join('?' * len(ids))}) "
                                 "ORDER BY parent_id IS NOT NULL, id", ids))
    return {'parent_id': parent, 'entities': ents}


@route('GET', r'/api/consolidation')
def r_consolidation(ctx, q):
    parent = _group_parent(ctx.conn, q)
    ids = group_members(ctx.conn, parent)
    out = reports.consolidation(ctx.conn, ids, date_param(q, 'as_of', today()))
    out['parent_id'] = parent
    out['associates'] = rows(ctx.conn.execute(
        f"SELECT code, name FROM companies WHERE is_active=1 AND entity_status='ASSOCIATE' AND parent_id IN ({','.join('?' * len(ids))})", ids))
    return out


# ------------------------------------------------------------- periods

@route('GET', r'/api/c/(\d+)/periods')
def r_periods(ctx, q, cid):
    company_guard(ctx.conn, cid)
    year = q1(q, 'year', int(today()[:4]), int)
    st = {r['month']: r for r in rows(ctx.conn.execute(
        "SELECT p.*, u.full_name closed_by_name FROM periods p LEFT JOIN users u ON u.id=p.closed_by WHERE company_id=? AND year=?", (cid, year)))}
    counts = {}
    for r in ctx.conn.execute("SELECT CAST(substr(date,6,2) AS INTEGER) m, status, COUNT(*) n FROM journals WHERE company_id=? "
                              "AND substr(date,1,4)=? AND status<>'VOID' GROUP BY m, status", (cid, str(year))):
        counts.setdefault(r['m'], {})[r['status']] = r['n']
    closed_fy = bool(ctx.conn.execute("SELECT 1 FROM journals WHERE company_id=? AND journal_type='CL' AND status='POSTED' AND substr(date,1,4)=?",
                                      (cid, str(year))).fetchone())
    return {'year': year, 'annual_closed': closed_fy, 'months': [
        {'month': m, 'status': st.get(m, {}).get('status', 'OPEN'), 'closed_by': st.get(m, {}).get('closed_by_name'),
         'closed_at': st.get(m, {}).get('closed_at'), 'journals': counts.get(m, {})} for m in range(1, 13)]}


@route('POST', r'/api/c/(\d+)/periods/(close|reopen|annual-close)', roles=ROLE_APPROVE)
def r_period_action(ctx, body, cid, action):
    company_guard(ctx.conn, cid)
    y, m = int(body.get('year') or 0), int(body.get('month') or 12)
    if action == 'close':
        close_period(ctx.conn, cid, ctx.user, y, m, ctx.ip)
    elif action == 'reopen':
        reopen_period(ctx.conn, cid, ctx.user, y, m, body.get('reason'), ctx.ip)
    else:
        return {'journal_id': annual_closing(ctx.conn, cid, ctx.user, y, ctx.ip)}
    return {'ok': True}


# --------------------------------------------------------- audit/users

@route('GET', r'/api/audit')
def r_audit(ctx, q):
    if ctx.user['role'] not in ('admin', 'approver', 'viewer'):
        raise HttpError(403, "Not allowed.")
    where, params = ['1=1'], []
    cid = q1(q, 'company', None, int)
    if cid:
        where.append('(a.company_id=? OR a.company_id IS NULL)'); params.append(cid)
    for k, col in (('entity', 'a.entity'), ('action', 'a.action'), ('entity_id', 'a.entity_id')):
        v = q1(q, k)
        if v:
            where.append(f"{col}=?"); params.append(v)
    s = q1(q, 'q')
    if s:
        where.append("(a.details LIKE ? OR u.full_name LIKE ? OR a.entity_id LIKE ?)"); params += [f'%{s}%'] * 3
    page, size = max(1, q1(q, 'page', 1, int)), 50
    w = ' AND '.join(where)
    total = ctx.conn.execute(f"SELECT COUNT(*) FROM audit_log a LEFT JOIN users u ON u.id=a.user_id WHERE {w}", params).fetchone()[0]
    items = rows(ctx.conn.execute(
        f"SELECT a.*, u.full_name user_name, c.code company_code FROM audit_log a LEFT JOIN users u ON u.id=a.user_id "
        f"LEFT JOIN companies c ON c.id=a.company_id WHERE {w} ORDER BY a.id DESC LIMIT ? OFFSET ?", params + [size, (page - 1) * size]))
    return {'items': items, 'total': total, 'page': page, 'size': size}


@route('GET', r'/api/users', roles=ROLE_ADMIN)
def r_users(ctx, q):
    return {'users': rows(ctx.conn.execute("SELECT id, username, full_name, role, is_active, created_at FROM users ORDER BY id"))}


@route('POST', r'/api/users', roles=ROLE_ADMIN)
def r_user_create(ctx, body):
    un = (body.get('username') or '').strip().lower()
    if not re.match(r'^[a-z0-9._-]{3,30}$', un):
        raise HttpError(400, "Username must be 3-30 chars (a-z, 0-9, . _ -).")
    if body.get('role') not in ROLE_ANY:
        raise HttpError(400, "Invalid role.")
    pw = body.get('password') or ''
    if len(pw) < 8:
        raise HttpError(400, "Password must be at least 8 characters.")
    h, s = hash_password(pw)
    try:
        uid = ctx.conn.execute("INSERT INTO users(username,full_name,role,password_hash,salt) VALUES (?,?,?,?,?)",
                               (un, (body.get('full_name') or un)[:80], body['role'], h, s)).lastrowid
    except Exception:
        raise HttpError(409, "Username already exists.")
    audit(ctx.conn, ctx.user['id'], None, 'CREATE', 'user', uid, {'username': un, 'role': body['role']}, ctx.ip)
    return {'id': uid}


@route('PUT', r'/api/users/(\d+)', roles=ROLE_ADMIN)
def r_user_update(ctx, body, uid):
    u = one(ctx.conn.execute("SELECT * FROM users WHERE id=?", (uid,)))
    if not u:
        raise HttpError(404, "User not found.")
    role = body.get('role', u['role'])
    if role not in ROLE_ANY:
        raise HttpError(400, "Invalid role.")
    active = 0 if body.get('is_active') in (0, False) else 1
    if uid == ctx.user['id'] and (role != 'admin' or not active):
        raise HttpError(400, "You cannot demote or deactivate yourself.")
    ctx.conn.execute("UPDATE users SET full_name=?, role=?, is_active=? WHERE id=?", ((body.get('full_name') or u['full_name'])[:80], role, active, uid))
    if body.get('password'):
        if len(body['password']) < 8:
            raise HttpError(400, "Password must be at least 8 characters.")
        h, s = hash_password(body['password'])
        ctx.conn.execute("UPDATE users SET password_hash=?, salt=? WHERE id=?", (h, s, uid))
        ctx.conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    if not active:
        ctx.conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    audit(ctx.conn, ctx.user['id'], None, 'UPDATE', 'user', uid, {'role': [u['role'], role], 'active': [u['is_active'], active],
                                                                  'password_reset': bool(body.get('password'))}, ctx.ip)
    return {'ok': True}


# --------------------------------------------------------------- export

def _safe_filename(name, ext):
    base = re.sub(r'[^A-Za-z0-9._ -]', '_', name or 'report')[:80].strip() or 'report'
    return base if base.lower().endswith(ext) else base + ext


@route('POST', r'/api/export/xlsx', raw=True)
def r_export_xlsx(ctx, body):
    sheets = body.get('sheets') or []
    if not sheets or len(sheets) > 20 or sum(len(s.get('rows', [])) for s in sheets) > 100000:
        raise HttpError(400, "Invalid export payload.")
    audit(ctx.conn, ctx.user['id'], body.get('company_id'), 'EXPORT', 'report', body.get('filename'), {'format': 'xlsx'}, ctx.ip)
    return exporters.build_xlsx(sheets), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', \
        _safe_filename(body.get('filename'), '.xlsx')


@route('POST', r'/api/export/docx', raw=True)
def r_export_docx(ctx, body):
    doc = body.get('doc') or {}
    audit(ctx.conn, ctx.user['id'], body.get('company_id'), 'EXPORT', 'report', body.get('filename'), {'format': 'docx'}, ctx.ip)
    return exporters.build_docx(doc), 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', \
        _safe_filename(body.get('filename'), '.docx')


# ------------------------------------------------------------- handler

class Ctx:
    def __init__(self, conn, user, ip, token_hash):
        self.conn, self.user, self.ip, self.token_hash = conn, user, ip, token_hash
        self.set_cookie = None


class Handler(BaseHTTPRequestHandler):
    server_version = 'catatan.id'
    sys_version = ''
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        if os.environ.get('CATATAN_QUIET'):
            return
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def _headers(self, status, ctype, length, extra=None):
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(length))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _json(self, status, obj, cookie=None):
        data = json.dumps(obj, default=str).encode()
        extra = {'Cache-Control': 'no-store'}
        if cookie:
            extra['Set-Cookie'] = cookie
        self._headers(status, 'application/json; charset=utf-8', len(data), extra)
        self.wfile.write(data)

    def do_GET(self):
        self._dispatch('GET')

    def do_POST(self):
        self._dispatch('POST')

    def do_PUT(self):
        self._dispatch('PUT')

    def do_DELETE(self):
        self._dispatch('DELETE')

    def _static(self, path):
        if path in ('', '/'):
            path = '/index.html'
        full = os.path.realpath(os.path.join(WEB_DIR, path.lstrip('/')))
        if not full.startswith(os.path.realpath(WEB_DIR) + os.sep) or not os.path.isfile(full):
            full = os.path.join(WEB_DIR, 'index.html')
        with open(full, 'rb') as f:
            data = f.read()
        ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype in ('application/javascript',):
            ctype += '; charset=utf-8'
        self._headers(200, ctype, len(data), {'Cache-Control': 'no-cache'})
        self.wfile.write(data)

    def _dispatch(self, method):
        url = urlparse(self.path)
        path = url.path
        if not path.startswith('/api/'):
            if method != 'GET':
                return self._json(405, {'error': 'Method not allowed'})
            return self._static(path)
        conn = connect()
        try:
            for m, rx, fn, roles, raw in ROUTES:
                if m != method:
                    continue
                mt = rx.match(path)
                if not mt:
                    continue
                args = [int(a) if a.isdigit() else a for a in mt.groups()]
                return self._run(conn, method, url, fn, roles, raw, args)
            self._json(404, {'error': 'Not found'})
        finally:
            conn.close()

    def _run(self, conn, method, url, fn, roles, raw, args):
        ip = self.client_address[0]
        try:
            user, token_hash = None, None
            if method != 'GET' and self.headers.get('X-Requested-With') != 'catatan':
                raise HttpError(403, "Missing CSRF header.")
            if roles is not None:
                cookie = self.headers.get('Cookie') or ''
                mt = re.search(r'(?:^|;\s*)sid=([A-Za-z0-9_\-]+)', cookie)
                if mt:
                    token_hash = hashlib.sha256(mt.group(1).encode()).hexdigest()
                    user = one(conn.execute(
                        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires_at>? AND u.is_active=1",
                        (token_hash, dt.datetime.utcnow().isoformat())))
                if not user and DEV_MODE:
                    # Development mode: no sign-in needed; act as the dev user (default admin).
                    user = one(conn.execute("SELECT * FROM users WHERE username=? AND is_active=1", (DEV_USER,)))
                if not user:
                    raise HttpError(401, "Authentication required.")
                if user['role'] not in roles:
                    raise HttpError(403, "Your role is not permitted to perform this action.")
            ctx = Ctx(conn, user, ip, token_hash)
            if method == 'GET':
                result = fn(ctx, parse_qs(url.query), *args)
            else:
                length = int(self.headers.get('Content-Length') or 0)
                if length > MAX_BODY:
                    raise HttpError(413, "Request too large.")
                body = json.loads(self.rfile.read(length) or b'{}') if length else {}
                if not isinstance(body, dict):
                    raise HttpError(400, "JSON object expected.")
                with Tx(conn):
                    result = fn(ctx, body, *args)
            if raw:
                data, ctype, filename = result
                self._headers(200, ctype, len(data), {
                    'Content-Disposition': f"attachment; filename=\"{_safe_filename(filename, os.path.splitext(filename)[1])}\"; "
                                           f"filename*=UTF-8''{quote(filename)}", 'Cache-Control': 'no-store'})
                self.wfile.write(data)
            else:
                self._json(200, result, ctx.set_cookie)
        except HttpError as e:
            self._json(e.status, {'error': str(e)})
        except AccountingError as e:
            self._json(e.status, {'error': str(e), 'details': e.details})
        except json.JSONDecodeError:
            self._json(400, {'error': 'Invalid JSON.'})
        except Exception:
            traceback.print_exc()
            self._json(500, {'error': 'Internal server error.'})


def main():
    port, host = 8080, '127.0.0.1'
    argv = sys.argv[1:]
    if '--port' in argv:
        port = int(argv[argv.index('--port') + 1])
    if '--host' in argv:
        host = argv[argv.index('--host') + 1]
    global DEV_MODE
    if '--dev' in argv:
        DEV_MODE = True
    if DEV_MODE and host not in ('127.0.0.1', 'localhost', '::1'):
        sys.exit("Refusing to start: development mode (login without password) is only allowed on a loopback host.")
    if not os.path.exists(DB_PATH):
        print("Initializing database with demo data ...")
        seed()
    c = connect()
    init_schema(c)  # upgrades an existing database in place (new tables / columns)
    with Tx(c):
        sync_fs_lines(c)  # Financial Statement Mapping choices from server/fs_lines.csv
        # one COA for all companies: a company without accounts (e.g. a newly added one) gets server/coa_standard.csv
        for cid, n in install_coa_for_empty_companies(c).items():
            print(f"Company {cid}: standard Chart of Accounts installed ({n} accounts).")
    c.close()
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    print(f"catatan.id running at http://{host}:{port}  (demo users: admin / akuntan / approver / auditor — password Demo#2026)")
    if DEV_MODE:
        print(f"DEVELOPMENT MODE: login skipped, requests run as '{DEV_USER}'. Do not use in production.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()

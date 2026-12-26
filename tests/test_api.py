"""End-to-end API tests (stdlib only). Runs the server against a throw-away
database seeded with the demo data.

    python3 -m unittest discover -s tests -v
"""
import base64
import http.cookiejar
import json
import os
import socket
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Client:
    def __init__(self, base):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self, method, path, body=None, csrf=True, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            r.add_header('Content-Type', 'application/json')
        if csrf:
            r.add_header('X-Requested-With', 'catatan')
        try:
            with self.opener.open(r) as resp:
                payload = resp.read()
                return resp.status, payload if raw else json.loads(payload or b'{}')
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b'{}')

    def login(self, user):
        st, _ = self.req('POST', '/api/login', {'username': user, 'password': 'Demo#2026'})
        assert st == 200, st
        return self


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        db = os.path.join(cls.tmp, 'test.db')
        env = dict(os.environ, CATATAN_DB=db, CATATAN_QUIET='1')
        subprocess.check_call([sys.executable, os.path.join(ROOT, 'server', 'seed.py')], env=env, cwd=os.path.join(ROOT, 'server'))
        cls.port = free_port()
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, 'server', 'app.py'), '--port', str(cls.port)], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f'http://127.0.0.1:{cls.port}'
        for _ in range(50):
            try:
                urllib.request.urlopen(base + '/')
                break
            except Exception:
                time.sleep(0.1)
        cls.base = base
        cls.acc = Client(base).login('akuntan')
        cls.appr = Client(base).login('approver')
        cls.admin = Client(base).login('admin')
        cls.viewer = Client(base).login('auditor')
        st, lk = cls.acc.req('GET', '/api/c/1/lookups')
        cls.ids = {a['code']: a['id'] for a in lk['accounts']}

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait()

    def journal(self, date='2026-12-10', lines=None, **kw):
        body = {'date': date, 'journal_type': 'GJ', 'description': 'Test journal', **kw,
                'lines': lines or [{'account_id': self.ids['6-2007'], 'debit': 1500000}, {'account_id': self.ids['1-1101'], 'credit': 1500000}]}
        return self.acc.req('POST', '/api/c/1/journals', body)

    def validation_ok(self):
        st, v = self.admin.req('GET', '/api/c/1/validation?as_of=2026-12-31')
        return v['all_ok'], [c for c in v['checks'] if not c['ok'] and not c.get('info')]

    # ------------------------------------------------------------------
    def test_01_reports_reconcile(self):
        ok, bad = self.validation_ok()
        self.assertTrue(ok, bad)
        st, bs = self.acc.req('GET', '/api/c/1/balance-sheet?as_of=2026-11-30')
        self.assertTrue(bs['balanced'])
        # fixed presentation layout: every line in order (even zero), section totals = sum of their lines
        sec = {s['key']: s for s in bs['sections']}
        self.assertEqual([l['label'] for l in sec['CA']['lines']][:3], ['Kas dan Setara Kas', 'Piutang Usaha', 'Piutang Lain-lain'])
        self.assertEqual(sec['NCL']['lines'][0]['label'], 'Pinjaman Bank - Jangka Panjang')
        eq = [l['key'] for l in sec['EQ']['lines']]
        self.assertLess(eq.index('retained_earnings'), eq.index('equity_parent'))
        self.assertLess(eq.index('equity_parent'), eq.index('kepentingan_non_pengendali'))
        self.assertNotIn('current_profit', eq)
        for s in bs['sections']:
            self.assertEqual(sum(l['amount'] for l in s['lines'] if not l.get('subtotal')), s['total'], s['key'])
        self.assertEqual(sum(s['total'] for s in bs['sections'] if s['key'] in ('CA', 'NCA')), bs['totals']['assets'])
        st, tb = self.acc.req('GET', '/api/c/1/trial-balance?from=2026-01-01&to=2026-11-30')
        self.assertEqual(tb['totals']['debit'], tb['totals']['credit'])
        self.assertEqual(tb['totals']['ending'], 0)
        st, cf = self.acc.req('GET', '/api/c/1/cash-flow?from=2026-01-01&to=2026-11-30')
        self.assertTrue(cf['reconciled'])
        st, calk = self.acc.req('GET', '/api/c/1/calk?as_of=2025-12-31')
        self.assertTrue(calk['all_consistent'])
        st, cons = self.acc.req('GET', '/api/consolidation?as_of=2026-11-30')
        self.assertTrue(cons['balanced'])

    def test_02_unbalanced_rejected(self):
        st, r = self.journal(lines=[{'account_id': self.ids['6-2007'], 'debit': 100}, {'account_id': self.ids['1-1101'], 'credit': 99}])
        self.assertEqual(st, 400)
        self.assertIn('not balanced', r['error'])

    def test_03_header_and_two_sided_lines_rejected(self):
        st, _ = self.journal(lines=[{'account_id': self.ids['6-0000'], 'debit': 100}, {'account_id': self.ids['1-1101'], 'credit': 100}])
        self.assertEqual(st, 400)
        st, _ = self.journal(lines=[{'account_id': self.ids['6-2007'], 'debit': 100, 'credit': 100}, {'account_id': self.ids['1-1101'], 'credit': 0}])
        self.assertEqual(st, 400)

    def test_04_workflow_and_segregation_of_duties(self):
        st, r = self.journal()
        self.assertEqual(st, 200)
        jid = r['id']
        st, _ = self.acc.req('POST', f'/api/c/1/journals/{jid}/approve', {})
        self.assertEqual(st, 403)  # accountant cannot approve
        st, _ = self.acc.req('POST', f'/api/c/1/journals/{jid}/submit', {})
        self.assertEqual(st, 200)
        st, before = self.acc.req('GET', '/api/c/1/ledger?account=6-2007&from=2026-12-01&to=2026-12-31')
        st, _ = self.appr.req('POST', f'/api/c/1/journals/{jid}/approve', {})
        self.assertEqual(st, 200)
        st, after = self.acc.req('GET', '/api/c/1/ledger?account=6-2007&from=2026-12-01&to=2026-12-31')
        self.assertEqual(after['accounts'][0]['debit'] - before['accounts'][0]['debit'], 150000000)
        st, _ = self.acc.req('PUT', f'/api/c/1/journals/{jid}', {'date': '2026-12-10', 'description': 'x', 'lines': []})
        self.assertEqual(st, 409)  # posted journals are immutable
        # approver cannot approve own journal (SoD)
        body = {'date': '2026-12-11', 'journal_type': 'GJ', 'description': 'SoD', 'submit': True,
                'lines': [{'account_id': self.ids['6-2007'], 'debit': 1}, {'account_id': self.ids['1-1101'], 'credit': 1}]}
        st, r = self.admin.req('POST', '/api/c/1/journals', body)
        st, e = self.admin.req('POST', f"/api/c/1/journals/{r['id']}/approve", {})
        self.assertEqual(st, 403)
        self.assertIn('Segregation', e['error'])
        ok, bad = self.validation_ok()
        self.assertTrue(ok, bad)

    def test_05_reversal(self):
        st, r = self.journal()
        jid = r['id']
        self.acc.req('POST', f'/api/c/1/journals/{jid}/submit', {})
        self.appr.req('POST', f'/api/c/1/journals/{jid}/approve', {})
        st, rv = self.acc.req('POST', f'/api/c/1/journals/{jid}/reverse', {'date': '2026-12-15'})
        self.assertEqual(st, 200)
        st, j = self.acc.req('GET', f"/api/c/1/journals/{rv['id']}")
        self.assertEqual(j['status'], 'DRAFT')
        self.assertEqual(j['lines'][0]['credit'], 150000000)
        st, _ = self.acc.req('POST', f'/api/c/1/journals/{jid}/reverse', {'date': '2026-12-15'})
        self.assertEqual(st, 409)  # only once

    def test_06_closed_period_locked(self):
        st, r = self.journal(date='2026-05-10')
        self.assertEqual(st, 409)
        self.assertIn('CLOSED', r['error'])
        st, _ = self.appr.req('POST', '/api/c/1/periods/reopen', {'year': 2026, 'month': 10, 'reason': 'x'})
        self.assertEqual(st, 403)  # admin only
        st, _ = self.admin.req('POST', '/api/c/1/periods/reopen', {'year': 2026, 'month': 5, 'reason': 'x'})
        self.assertEqual(st, 409)  # later periods still closed
        st, _ = self.admin.req('POST', '/api/c/1/periods/reopen', {'year': 2026, 'month': 10})
        self.assertEqual(st, 400)  # reason required
        st, _ = self.admin.req('POST', '/api/c/1/periods/reopen', {'year': 2026, 'month': 10, 'reason': 'Audit adjustment'})
        self.assertEqual(st, 200)
        st, _ = self.journal(date='2026-10-31')
        self.assertEqual(st, 200)
        st, _ = self.appr.req('POST', '/api/c/1/periods/close', {'year': 2026, 'month': 10})
        self.assertEqual(st, 409)  # draft pending in the period

    def test_07_rbac_and_csrf(self):
        st, _ = self.viewer.req('POST', '/api/c/1/journals', {'date': '2026-12-10'})
        self.assertEqual(st, 403)
        st, _ = self.acc.req('POST', '/api/c/1/journals', {'date': '2026-12-10'}, csrf=False)
        self.assertEqual(st, 403)
        st, _ = Client(self.base).req('GET', '/api/c/1/balance-sheet')
        self.assertEqual(st, 401)
        st, _ = self.acc.req('GET', '/api/users')
        self.assertEqual(st, 403)

    def test_08_import_all_or_nothing(self):
        import exporters
        good = exporters.build_xlsx([{'columns': [{'label': c} for c in ['journal_ref', 'date', 'journal_type', 'description', 'account_code', 'debit', 'credit']],
                                      'rows': [['A', '2026-12-12', 'GJ', 'Import A', '6-2007', 250000, 0], ['A', '2026-12-12', 'GJ', 'Import A', '1-1101', 0, 250000],
                                               ['B', '2026-12-13', 'GJ', 'Import B', '6-2008', 100, 0], ['B', '2026-12-13', 'GJ', 'Import B', '1-1101', 0, 100]]}])
        st, r = self.acc.req('POST', '/api/c/1/journals/import', {'filename': 'x.xlsx', 'data': base64.b64encode(good).decode()})
        self.assertEqual((st, r['created'], r['errors']), (200, 2, []))
        bad = 'journal_ref,date,description,account_code,debit,credit\nC,2026-12-12,bad,6-2007,10,0\nC,2026-12-12,bad,1-1101,0,9\n'
        st, r = self.acc.req('POST', '/api/c/1/journals/import', {'filename': 'x.csv', 'data': base64.b64encode(bad.encode()).decode()})
        self.assertEqual(r['created'], 0)
        self.assertTrue(r['errors'])

    def test_09_attachment(self):
        st, r = self.journal()
        pdf = b'%PDF-1.4 test'
        st, a = self.acc.req('POST', f"/api/c/1/journals/{r['id']}/attachments", {'filename': 'inv.pdf', 'mime': 'application/pdf', 'data': base64.b64encode(pdf).decode()})
        self.assertEqual(st, 200)
        st, data = self.acc.req('GET', f"/api/c/1/attachments/{a['id']}", raw=True)
        self.assertEqual(data, pdf)
        st, _ = self.acc.req('POST', f"/api/c/1/journals/{r['id']}/attachments", {'filename': 'x.exe', 'mime': 'application/x-msdownload', 'data': 'AA=='})
        self.assertEqual(st, 400)

    def test_10_coa_integrity(self):
        st, _ = self.acc.req('PUT', f"/api/c/1/accounts/{self.ids['6-2007']}", {'category': 'ASSET', 'fs_line': 'prepaid', 'normal_balance': 'D'})
        self.assertEqual(st, 409)  # used account: category locked
        st, _ = self.acc.req('POST', '/api/c/1/accounts', {'code': '600-200-000-2099', 'name': 'Beban Lain', 'category': 'OPEX', 'fs_line': 'cash'})
        self.assertEqual(st, 400)  # IS account mapped to BS line
        st, r = self.acc.req('POST', '/api/c/1/accounts', {'code': '600-200-000-2099', 'name': 'Beban Pelatihan', 'category': 'OPEX', 'fs_line': 'opex_ga',
                                                          'parent_id': self.ids['6-2000']})
        self.assertEqual(st, 200)

    def test_11_formula_sandbox(self):
        st, r = self.admin.req('PUT', '/api/ratios/1', {'formula': "__import__('os').system('id')"})
        self.assertEqual(st, 400)
        st, r = self.admin.req('PUT', '/api/ratios/1', {'formula': 'gross_profit / revenue * 100', 'healthy': 30, 'attention': 20})
        self.assertEqual(st, 200)

    def test_12_audit_trail(self):
        st, a = self.admin.req('GET', '/api/audit?company=1&entity=journal')
        self.assertGreater(a['total'], 1000)
        actions = {x['action'] for x in a['items']}
        self.assertTrue(actions & {'CREATE', 'SUBMIT', 'APPROVE_POST', 'REVERSE', 'ATTACH', 'IMPORT'})

    # ------------------------------------------------ phase 2: subledgers, assets, FX
    def partner(self, code):
        st, r = self.acc.req('GET', '/api/c/1/partners')
        return next(p for p in r['partners'] if p['code'] == code)

    def test_13_control_account_needs_partner(self):
        lines = [{'account_id': self.ids['1-1201'], 'debit': 1000}, {'account_id': self.ids['4-1002'], 'credit': 1000}]
        st, r = self.journal(lines=lines)
        self.assertEqual(st, 400)
        self.assertIn('subledger control account', r['error'])
        st, _ = self.journal(lines=lines, partner_id=self.partner('C001')['id'])
        self.assertEqual(st, 200)  # header partner defaults onto the control line

    def test_14_aging_follows_posting(self):
        st, before = self.acc.req('GET', '/api/c/1/aging?kind=AR&as_of=2026-12-18')
        self.assertTrue(before['reconciliation']['ok'], before['reconciliation'])
        st, np_ = self.acc.req('POST', '/api/c/1/partners', {'code': 'C098', 'name': 'PT Uji Aging', 'kind': 'CUSTOMER', 'terms_days': 3})
        c7 = {'id': np_['id']}
        st, r = self.journal(date='2026-12-12', partner_id=c7['id'], due_date='2026-12-15', journal_type='SJ',
                             lines=[{'account_id': self.ids['1-1201'], 'debit': 5000000}, {'account_id': self.ids['4-1002'], 'credit': 5000000}])
        self.acc.req('POST', f"/api/c/1/journals/{r['id']}/submit", {})
        self.appr.req('POST', f"/api/c/1/journals/{r['id']}/approve", {})
        st, after = self.acc.req('GET', '/api/c/1/aging?kind=AR&as_of=2026-12-18')
        self.assertTrue(after['reconciliation']['ok'])
        self.assertEqual(after['totals']['total'] - before['totals']['total'], 500000000)
        row = next(x for x in after['rows'] if x['code'] == 'C098')
        item = next(i for i in row['open_items'] if i['journal_id'] == r['id'])
        self.assertEqual((item['days_overdue'], item['bucket']), (3, 'd30'))
        st, stmt = self.acc.req('GET', f"/api/c/1/partners/{c7['id']}/statement?from=2026-12-01&to=2026-12-18")
        self.assertEqual(stmt['ledgers'][0]['closing'], row['total'])

    def test_15_partner_with_balance_cannot_be_deactivated(self):
        p = self.partner('C001')
        self.assertGreater(p['receivable'], 0)
        st, _ = self.acc.req('PUT', f"/api/c/1/partners/{p['id']}", {'is_active': 0})
        self.assertEqual(st, 409)
        st, r = self.acc.req('POST', '/api/c/1/partners', {'code': 'C099', 'name': 'PT Uji Mitra', 'kind': 'CUSTOMER', 'terms_days': 14})
        self.assertEqual(st, 200)

    def test_16_foreign_currency_account_rules(self):
        lines = [{'account_id': self.ids['1-1104'], 'debit': 1000}, {'account_id': self.ids['7-1003'], 'credit': 1000}]
        st, r = self.journal(lines=lines)
        self.assertEqual(st, 400)
        self.assertIn('denominated in USD', r['error'])
        st, _ = self.journal(lines=lines, currency='USD', rate=16000)
        self.assertEqual(st, 200)
        st, r = self.journal(lines=lines, journal_type='RV', currency='USD', rate=16000)
        self.assertEqual(st, 400)  # revaluation journals are system-generated

    def test_17_fx_revaluation(self):
        st, pv = self.acc.req('GET', '/api/c/1/fx-revaluation?as_of=2026-12-18&rate_USD=17000')
        usd = next(l for l in pv['lines'] if l['code'] == '1-1104')
        self.assertEqual(usd['revalued'], round(usd['fc_balance'] * 17000))
        self.assertGreater(usd['difference'], 0)
        st, r = self.acc.req('POST', '/api/c/1/fx-revaluation', {'as_of': '2026-12-18', 'rates': {'USD': 17000}})
        self.assertEqual(st, 200)
        st, _ = self.acc.req('POST', '/api/c/1/fx-revaluation', {'as_of': '2026-12-18', 'rates': {'USD': 17100}})
        self.assertEqual(st, 409)  # pending revaluation must be approved or voided first
        st, _ = self.appr.req('POST', f"/api/c/1/journals/{r['journal_id']}/approve", {})
        self.assertEqual(st, 200)
        st, pv2 = self.acc.req('GET', '/api/c/1/fx-revaluation?as_of=2026-12-18&rate_USD=17000')
        self.assertEqual(next(l for l in pv2['lines'] if l['code'] == '1-1104')['difference'], 0)
        st, cf = self.acc.req('GET', '/api/c/1/cash-flow?from=2026-12-01&to=2026-12-18')
        self.assertEqual(cf['fx_effect'], usd['difference'])
        self.assertTrue(cf['reconciled'])

    def test_18_depreciation_run(self):
        st, pv = self.acc.req('GET', '/api/c/1/depreciation?year=2026&month=12')
        self.assertIsNone(pv['existing_run'])
        self.assertGreater(pv['total'], 0)
        st, r = self.acc.req('POST', '/api/c/1/depreciation/run', {'year': 2026, 'month': 12})
        self.assertEqual(st, 200)
        st, _ = self.acc.req('POST', '/api/c/1/depreciation/run', {'year': 2026, 'month': 12})
        self.assertEqual(st, 409)
        st, j = self.acc.req('GET', f"/api/c/1/journals/{r['journal_id']}")
        self.assertEqual((j['status'], j['total']), ('SUBMITTED', pv['total']))
        self.appr.req('POST', f"/api/c/1/journals/{r['journal_id']}/approve", {})
        st, reg = self.acc.req('GET', '/api/c/1/assets?as_of=2026-12-31')
        self.assertTrue(reg['reconciliation']['ok'], reg['reconciliation'])
        st, pv2 = self.acc.req('GET', '/api/c/1/depreciation?year=2026&month=12')
        self.assertEqual(pv2['total'], 0)

    def test_19_asset_lifecycle(self):
        body = {'code': 'FA-T01', 'name': 'Genset kantor', 'asset_account_id': self.ids['1-2104'], 'accum_account_id': self.ids['1-2113'],
                'expense_account_id': self.ids['6-2004'], 'acquisition_date': '2026-12-05', 'cost': 120000000, 'useful_life_months': 48,
                'method': 'SL', 'fiscal_group': 'K1', 'acquisition': {'credit_account_id': self.ids['1-1102'], 'vat': 13200000, 'submit': True}}
        st, r = self.acc.req('POST', '/api/c/1/assets', body)
        self.assertEqual(st, 200, r)
        self.appr.req('POST', f"/api/c/1/journals/{r['journal_id']}/approve", {})
        st, reg = self.acc.req('GET', '/api/c/1/assets?as_of=2026-12-31')
        self.assertTrue(reg['reconciliation']['ok'], reg['reconciliation'])
        st, d = self.acc.req('GET', f"/api/c/1/assets/{r['id']}")
        self.assertEqual(sum(x['commercial'] for x in d['schedule']), 12000000000)
        self.assertEqual(d['schedule'][0]['commercial'], 250000000)
        # dispose a migrated asset with a gain: depreciation to the disposal month is booked in the same journal
        fa6 = next(a for a in reg['assets'] if a['code'] == 'FA-0006')
        st, x = self.acc.req('POST', f"/api/c/1/assets/{fa6['id']}/dispose", {
            'date': '2026-12-15', 'proceeds': 30000000, 'proceeds_account_id': self.ids['1-1102'],
            'gain_account_id': self.ids['7-1004'], 'loss_account_id': self.ids['8-1006'], 'submit': True})
        self.assertEqual(st, 200, x)
        self.assertEqual(x['gain'], 3000000000 - x['nbv'])
        self.appr.req('POST', f"/api/c/1/journals/{x['journal_id']}/approve", {})
        st, reg = self.acc.req('GET', '/api/c/1/assets?as_of=2026-12-31')
        self.assertTrue(reg['reconciliation']['ok'], reg['reconciliation'])
        self.assertEqual(next(a for a in reg['assets'] if a['code'] == 'FA-0006')['status'], 'DISPOSED')
        st, e = self.acc.req('PUT', f"/api/c/1/assets/{fa6['id']}", {'name': 'x'})
        self.assertEqual(st, 409)

    def test_20_tax_uses_register(self):
        st, t = self.acc.req('GET', '/api/c/1/tax?year=2025')
        fa = [x for x in t['fiscal']['temporary'] if x['code'] == 'FA-REG']
        self.assertEqual(len(fa), 1)
        self.assertEqual(fa[0]['amount'], -3500000000)  # DDB fiscal on FA-0008 exceeds commercial SL in 2025

    # ------------------------------------------------------------ phase 3
    def item(self, code):
        st, r = self.acc.req('GET', '/api/c/1/items?as_of=2026-12-31')
        return next(i for i in r['items'] if i['code'] == code)

    def post(self, jid):
        st, _ = self.acc.req('POST', f"/api/c/1/journals/{jid}/submit", {})
        self.assertEqual(st, 200)
        st, r = self.appr.req('POST', f"/api/c/1/journals/{jid}/approve", {})
        self.assertEqual(st, 200, r)

    def test_21_inventory_line_needs_item(self):
        lines = [{'account_id': self.ids['5-1001'], 'debit': 1000}, {'account_id': self.ids['1-1301'], 'credit': 1000}]
        st, r = self.journal(lines=lines)
        self.assertEqual(st, 400)
        self.assertIn('inventory account', r['error'])
        it = self.item('MON-27')
        lines[1].update(item_id=it['id'])
        st, r = self.journal(lines=lines)
        self.assertEqual(st, 400)
        self.assertIn('quantity', r['error'])
        lines[1]['item_id'] = self.item('SP-SSD1T')['id']   # kept on 1-1302, not 1-1301
        lines[1]['qty'] = 1
        st, r = self.journal(lines=lines)
        self.assertEqual(st, 400)
        self.assertIn('another inventory account', r['error'])

    def test_22_issue_at_moving_average(self):
        it = self.item('MON-27')
        st, q = self.acc.req('GET', f"/api/c/1/items/{it['id']}/cost?date=2026-12-10&qty=3")
        self.assertEqual(q['cost'], round(q['value'] * 3 / q['on_hand']))
        lines = lambda cost, qty=3: [{'account_id': self.ids['5-1001'], 'debit': cost / 100, 'item_id': it['id'], 'qty': qty},  # noqa: E731
                                     {'account_id': self.ids['1-1301'], 'credit': cost / 100, 'item_id': it['id'], 'qty': qty}]
        st, r = self.journal(lines=lines(q['cost'] + 500000), journal_type='IV')
        self.assertEqual(st, 400)
        self.assertIn('moving-average', r['error'])
        st, r = self.journal(lines=lines(q['cost'], q['on_hand'] + 1), journal_type='IV')
        self.assertEqual(st, 400)
        self.assertIn('not enough stock', r['error'])
        st, r = self.journal(lines=lines(q['cost']), journal_type='IV')
        self.assertEqual(st, 200, r)
        self.post(r['id'])
        after = self.item('MON-27')
        self.assertEqual((after['qty'], after['value']), (it['qty'] - 3, it['value'] - q['cost']))
        st, card = self.acc.req('GET', f"/api/c/1/items/{it['id']}/card?from=2026-12-01&to=2026-12-31")
        self.assertEqual(card['closing_qty'], after['qty'])
        self.assertEqual(card['closing_value'], after['value'])
        self.assertTrue(any(l['journal_id'] == r['id'] and l['qty_out'] == 3 for l in card['lines']))
        st, rec = self.acc.req('GET', '/api/c/1/items?as_of=2026-12-31')
        self.assertTrue(rec['reconciliation']['ok'], rec['reconciliation'])

    def test_23_purchase_moves_average_and_reversal(self):
        it = self.item('NET-AP6')
        lines = [{'account_id': self.ids['1-1301'], 'debit': 40000000, 'item_id': it['id'], 'qty': 10},
                 {'account_id': self.ids['2-1101'], 'credit': 40000000, 'partner_id': self.partner('S003')['id']}]
        st, r = self.journal(lines=lines, journal_type='PJ', date='2026-12-11')
        self.assertEqual(st, 200, r)
        self.post(r['id'])
        after = self.item('NET-AP6')
        self.assertEqual(after['qty'], it['qty'] + 10)
        self.assertEqual(after['value'], it['value'] + 4000000000)
        st, rv = self.acc.req('POST', f"/api/c/1/journals/{r['id']}/reverse", {'date': '2026-12-12'})
        self.assertEqual(st, 200, rv)
        st, j = self.acc.req('GET', f"/api/c/1/journals/{rv['id']}")
        inv = next(l for l in j['lines'] if l['item_id'])
        self.assertEqual((inv['qty'], inv['credit']), (-10, 4000000000))  # reversed at the original cost
        self.post(rv['id'])
        self.assertEqual(self.item('NET-AP6')['qty'], it['qty'])

    def test_24_settlement_matched_to_invoice(self):
        c6 = self.partner('C006')
        st, oi = self.acc.req('GET', f"/api/c/1/partners/{c6['id']}/open-items?kind=AR&as_of=2026-12-18")
        self.assertGreaterEqual(len(oi['items']), 2)
        oldest, newest = oi['items'][0], oi['items'][-1]
        self.assertGreater(oldest['days_overdue'], 90)   # the disputed invoice stays open: receipts were matched elsewhere
        body = lambda amt: [{'account_id': self.ids['1-1102'], 'debit': amt / 100},  # noqa: E731
                            {'account_id': self.ids['1-1201'], 'credit': amt / 100, 'partner_id': c6['id'],
                             'applies_to': newest['journal_id']}]
        st, r = self.journal(lines=body(newest['open'] + 100000), journal_type='CR')
        self.assertEqual(st, 400)
        self.assertIn('left to settle', r['error'])
        st, r = self.journal(lines=body(newest['open']), journal_type='CR')
        self.assertEqual(st, 200, r)
        self.post(r['id'])
        st, oi2 = self.acc.req('GET', f"/api/c/1/partners/{c6['id']}/open-items?kind=AR&as_of=2026-12-18")
        ids = [i['journal_id'] for i in oi2['items']]
        self.assertNotIn(newest['journal_id'], ids)
        self.assertIn(oldest['journal_id'], ids)
        self.assertEqual(next(i for i in oi2['items'] if i['journal_id'] == oldest['journal_id'])['open'], oldest['open'])
        st, ag = self.acc.req('GET', '/api/c/1/aging?kind=AR&as_of=2026-12-18')
        self.assertTrue(ag['reconciliation']['ok'])
        st, r = self.journal(lines=body(1000), journal_type='CR')     # nothing left on that invoice
        self.assertEqual(st, 400)

    def test_25_reversed_invoice_closes_itself(self):
        st, np_ = self.acc.req('POST', '/api/c/1/partners', {'code': 'C097', 'name': 'PT Uji Retur', 'kind': 'CUSTOMER'})
        st, r = self.journal(partner_id=np_['id'], journal_type='SJ', lines=[
            {'account_id': self.ids['1-1201'], 'debit': 2000000}, {'account_id': self.ids['4-1002'], 'credit': 2000000}])
        self.post(r['id'])
        st, rv = self.acc.req('POST', f"/api/c/1/journals/{r['id']}/reverse", {'date': '2026-12-11'})
        self.post(rv['id'])
        st, oi = self.acc.req('GET', f"/api/c/1/partners/{np_['id']}/open-items?kind=AR&as_of=2026-12-18")
        self.assertEqual((oi['items'], oi['advance']), ([], 0))

    def test_26_efaktur_export(self):
        st, ef = self.acc.req('GET', '/api/c/1/tax/efaktur?year=2026&month=11')
        self.assertGreater(ef['totals']['count'], 0)
        st, tax = self.acc.req('GET', '/api/c/1/tax?year=2026')
        self.assertEqual(ef['totals']['vat'], tax['ppn'][10]['output'])   # November: no returns, every faktur exported
        inv = ef['invoices'][0]
        self.assertEqual(inv['trx_code'], '04')
        self.assertTrue(any(g['opt'] == 'A' and g['qty'] >= 1 for g in inv['goods']))
        self.assertTrue(any(g['opt'] == 'B' for g in inv['goods']))
        self.assertEqual(len(inv['buyer_tin']), 16)
        st, xml = self.acc.req('GET', '/api/c/1/tax/efaktur.xml?year=2026&month=11', raw=True)
        self.assertEqual(st, 200)
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml)
        self.assertEqual(len(root.findall('./ListOfTaxInvoice/TaxInvoice')), ef['totals']['count'])
        st, wh = self.acc.req('GET', '/api/c/1/tax/withholding?year=2026&month=4')
        self.assertTrue(all(s['withheld'] > 0 for s in wh['slips']))

    def test_27_item_master_locks(self):
        it = self.item('UPS-3K')
        st, r = self.acc.req('PUT', f"/api/c/1/items/{it['id']}", {'opening_qty': it['opening_qty'] + 1})
        self.assertEqual(st, 409)
        st, r = self.acc.req('PUT', f"/api/c/1/items/{it['id']}", {'is_active': 0})
        self.assertEqual(st, 409)
        st, r = self.acc.req('PUT', f"/api/c/1/items/{it['id']}", {'reorder_level': 15, 'sale_price': 27000000})
        self.assertEqual(st, 200, r)
        st, r = self.acc.req('POST', '/api/c/1/items', {'code': 'KBD-01', 'name': 'Keyboard wireless', 'unit': 'pcs',
                                                         'account_id': self.ids['1-1301']})
        self.assertEqual(st, 200, r)
        st, r = self.acc.req('POST', '/api/c/1/items', {'code': 'KBD-01', 'name': 'dup', 'account_id': self.ids['1-1301']})
        self.assertEqual(st, 409)
        st, r = self.acc.req('POST', '/api/c/1/items', {'code': 'X-1', 'name': 'bad', 'account_id': self.ids['1-1102']})
        self.assertEqual(st, 400)

    def wh(self):
        st, lk = self.acc.req('GET', '/api/c/1/lookups')
        return {w['code']: w['id'] for w in lk['warehouses']}

    def test_28_stock_per_warehouse_and_transfer(self):
        wh, it = self.wh(), self.item('MON-27')
        sby = it['by_warehouse'].get('WH-SBY', 0)
        st, qs = self.acc.req('GET', f"/api/c/1/items/{it['id']}/cost?date=2026-12-10&qty=1&warehouse={wh['WH-SBY']}")
        st, q = self.acc.req('GET', f"/api/c/1/items/{it['id']}/cost?date=2026-12-10&qty=2&warehouse={wh['WH-JKT']}")
        self.assertTrue(q['available'])
        self.assertGreaterEqual(q['warehouse_on_hand'], 2)
        issue = lambda qty, w: [  # noqa: E731
            {'account_id': self.ids['5-1001'], 'debit': round(it['value'] * qty / it['qty']) / 100, 'item_id': it['id'], 'qty': qty},
            {'account_id': self.ids['1-1301'], 'credit': round(it['value'] * qty / it['qty']) / 100, 'item_id': it['id'], 'qty': qty,
             'warehouse_id': w}]
        self.assertLess(qs['warehouse_on_hand'] + 1, it['qty'])
        st, r = self.journal(lines=issue(int(qs['warehouse_on_hand']) + 1, wh['WH-SBY']), journal_type='IV')   # company has stock, Surabaya does not
        self.assertEqual(st, 400)
        self.assertIn('not enough stock', r['error'])
        cost = q['cost']
        st, r = self.journal(journal_type='IV', lines=[
            {'account_id': self.ids['1-1301'], 'credit': cost / 100, 'item_id': it['id'], 'qty': 2, 'warehouse_id': wh['WH-JKT']},
            {'account_id': self.ids['1-1301'], 'debit': cost / 100, 'item_id': it['id'], 'qty': 2, 'warehouse_id': wh['WH-SBY']}])
        self.assertEqual(st, 200, r)
        self.post(r['id'])
        after = self.item('MON-27')
        self.assertEqual((after['qty'], after['value']), (it['qty'], it['value']))       # a transfer moves stock, not value
        self.assertEqual(after['by_warehouse'].get('WH-SBY', 0), sby + 2)
        st, w = self.acc.req('PUT', f"/api/c/1/warehouses/{wh['WH-SBY']}", {'is_active': 0})
        self.assertEqual(st, 409)                                                       # holds stock
        st, w = self.acc.req('PUT', f"/api/c/1/warehouses/{wh['WH-JKT']}", {'is_active': 0})
        self.assertEqual(st, 409)                                                       # default warehouse

    def approve(self, jid):
        st, r = self.appr.req('POST', f"/api/c/1/journals/{jid}/approve", {})
        self.assertEqual(st, 200, r)

    def test_29_purchase_order_three_way_match(self):
        wh, it = self.wh(), self.item('NET-AP6')
        st, sup = self.acc.req('GET', '/api/c/1/lookups')
        s001 = next(p['id'] for p in sup['partners'] if p['code'] == 'S001')
        st, r = self.acc.req('POST', '/api/c/1/purchase-orders', {
            'date': '2026-12-08', 'partner_id': s001, 'warehouse_id': wh['WH-JKT'], 'vat_code': 'PPN-M-12',
            'lines': [{'item_id': it['id'], 'qty': 10, 'price': 2000000}]})
        self.assertEqual(st, 200, r)
        po = r['id']
        st, _ = self.acc.req('POST', f'/api/c/1/purchase-orders/{po}/receive', {'date': '2026-12-09', 'lines': []})
        self.assertEqual(st, 409)                                                       # not approved yet
        st, _ = self.acc.req('POST', f'/api/c/1/purchase-orders/{po}/approve', {})
        self.assertEqual(st, 403)
        st, _ = self.appr.req('POST', f'/api/c/1/purchase-orders/{po}/approve', {})
        self.assertEqual(st, 200)
        st, d = self.acc.req('GET', f'/api/c/1/purchase-orders/{po}')
        line = d['lines'][0]['id']
        st, r = self.acc.req('POST', f'/api/c/1/purchase-orders/{po}/receive', {'date': '2026-12-10', 'lines': [{'po_line_id': line, 'qty': 11}]})
        self.assertEqual(st, 400)                                                       # more than ordered
        st, gr = self.acc.req('POST', f'/api/c/1/purchase-orders/{po}/receive', {'date': '2026-12-10', 'lines': [{'po_line_id': line, 'qty': 6}]})
        self.assertEqual(st, 200, gr)
        self.assertEqual(gr['total'], 6 * 200000000)
        st, g0 = self.acc.req('GET', '/api/c/1/grni?as_of=2026-12-31')
        self.approve(gr['journal_id'])                                                  # receipts are submitted on save
        st, g1 = self.acc.req('GET', '/api/c/1/grni?as_of=2026-12-31')
        self.assertTrue(g1['ok'])
        self.assertEqual(g1['subledger'] - g0['subledger'], 6 * 200000000)
        inv = lambda qty, price, ref='SI-777': self.acc.req('POST', f'/api/c/1/purchase-orders/{po}/invoice', {  # noqa: E731
            'date': '2026-12-12', 'reference': ref, 'lines': [{'po_line_id': line, 'qty': qty, 'price': price}]})
        st, r = inv(8, 2000000)
        self.assertEqual(st, 400)
        self.assertIn('three-way', r['error'])                                          # billed more than received
        st, r = inv(6, 2100000)
        self.assertEqual(st, 400)
        self.assertIn('tolerance', r['error'])                                          # +5% > 2%
        st, r = inv(6, 2020000)
        self.assertEqual(st, 200, r)
        self.assertEqual(r['variance'], 6 * 2000000)                                    # +1% booked to purchase price variance
        self.approve(r['journal_id'])
        st, r2 = inv(1, 2000000, 'SI-778')
        self.assertEqual(st, 400)                                                       # nothing left to invoice
        st, d = self.acc.req('GET', f'/api/c/1/purchase-orders/{po}')
        self.assertEqual(d['state'], 'PARTIALLY_RECEIVED')
        self.assertEqual((d['lines'][0]['received'], d['lines'][0]['invoiced']), (6, 6))
        st, g2 = self.acc.req('GET', '/api/c/1/grni?as_of=2026-12-31')
        self.assertEqual((g2['subledger'], g2['ok']), (g0['subledger'], True))
        st, _ = self.acc.req('POST', f'/api/c/1/purchase-orders/{po}/cancel', {})
        self.assertEqual(st, 409)                                                       # something was received
        st, _ = self.acc.req('POST', f'/api/c/1/purchase-orders/{po}/close', {})
        self.assertEqual(st, 200)
        st, d = self.acc.req('GET', f'/api/c/1/purchase-orders/{po}')
        self.assertEqual(d['state'], 'CLOSED')
        st, ap = self.acc.req('GET', '/api/c/1/aging?kind=AP&as_of=2026-12-31')
        self.assertTrue(ap['reconciliation']['ok'])
        st, r = self.journal(journal_type='GR')                                         # receipts only from Purchasing
        self.assertEqual(st, 400)
        st, r = self.acc.req('POST', f'/api/c/1/purchase-orders/{po}/invoice', {'date': '2026-12-12', 'reference': 'SI-779', 'lines': []})
        self.assertEqual(st, 400)                                                       # closed and fully invoiced: nothing to bill

    def test_30_nrv_review_and_allowance(self):
        st, rv = self.acc.req('POST', '/api/c/1/nrv-review', {'as_of': '2026-12-31'})
        self.assertEqual(st, 200, rv)
        old = next(x for x in rv['items'] if x['code'] == 'LPT-OLD13')
        self.assertGreater(old['writedown'], 0)                                         # sold below cost
        self.assertEqual(rv['target_allowance'], sum(x['writedown'] for x in rv['items']))
        self.assertEqual(rv['adjustment'], rv['target_allowance'] - rv['current_allowance'])
        st, r = self.viewer.req('POST', '/api/c/1/nrv-review/book', {'as_of': '2026-12-31'})
        self.assertEqual(st, 403)
        st, b = self.acc.req('POST', '/api/c/1/nrv-review/book', {'as_of': '2026-12-31'})
        self.assertEqual(st, 200, b)
        st, r = self.acc.req('POST', '/api/c/1/nrv-review/book', {'as_of': '2026-12-31'})
        self.assertEqual(st, 409)                                                       # previous adjustment still pending
        st, _ = self.appr.req('POST', f"/api/c/1/journals/{b['journal_id']}/approve", {})
        self.assertEqual(st, 200)
        st, rv2 = self.acc.req('POST', '/api/c/1/nrv-review', {'as_of': '2026-12-31'})
        self.assertEqual((rv2['current_allowance'], rv2['adjustment']), (rv['target_allowance'], 0))
        st, calk = self.acc.req('GET', '/api/c/1/calk?as_of=2026-12-31')
        self.assertTrue(calk['all_consistent'])

    def test_31_master_data_crud(self):
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        jkt = next(b for b in lk['branches'] if b['code'] == 'JKT')
        st, r = self.admin.req('DELETE', f"/api/c/1/branches/{jkt['id']}")
        self.assertEqual(st, 409)                                                       # used by journals
        self.assertIn('in use', r['error'])
        st, r = self.acc.req('POST', '/api/c/1/branches', {'code': 'BDG', 'name': 'Bandung'})
        self.assertEqual(st, 403)                                                       # admin only
        st, r = self.admin.req('POST', '/api/c/1/branches', {'code': 'BDG', 'name': 'Bandung'})
        self.assertEqual(st, 200, r)
        st, _ = self.admin.req('PUT', f"/api/c/1/branches/{r['id']}", {'code': 'JKT'})
        self.assertEqual(st, 409)                                                       # duplicate code
        st, _ = self.admin.req('PUT', f"/api/c/1/branches/{r['id']}", {'name': 'Cabang Bandung'})
        self.assertEqual(st, 200)
        st, _ = self.admin.req('DELETE', f"/api/c/1/branches/{r['id']}")
        self.assertEqual(st, 200)
        st, r = self.admin.req('POST', '/api/c/1/cost_centers', {'code': 'CC-TMP', 'name': 'Sementara'})
        st, _ = self.admin.req('DELETE', f"/api/c/1/cost_centers/{r['id']}")
        self.assertEqual(st, 200)
        st, _ = self.admin.req('POST', '/api/currencies', {'code': 'MYR', 'name': 'Ringgit Malaysia', 'rate': 3450.25})
        self.assertEqual(st, 200)
        st, _ = self.admin.req('POST', '/api/currencies', {'code': 'MYR', 'name': 'dup', 'rate': 1})
        self.assertEqual(st, 409)
        st, _ = self.admin.req('PUT', '/api/currencies/MYR', {'rate': 3460})
        self.assertEqual(st, 200)
        st, _ = self.admin.req('DELETE', '/api/currencies/MYR')
        self.assertEqual(st, 200)
        st, _ = self.admin.req('DELETE', '/api/currencies/USD')
        self.assertEqual(st, 409)                                                       # used by journals / accounts
        st, _ = self.admin.req('DELETE', '/api/currencies/IDR')
        self.assertEqual(st, 409)
        st, log = self.admin.req('GET', '/api/audit')
        self.assertEqual(st, 200)
        self.assertIn('Cabang Bandung', json.dumps(log))                                # every change audited

    def test_32_company_profile_fields(self):
        put = lambda body, cid=1: self.admin.req('PUT', f'/api/companies/{cid}', body)  # noqa: E731
        st, _ = put({'npwp': '12.345.678.9-012.345'})
        self.assertEqual(st, 200)
        st, _ = put({'npwp': '123'})
        self.assertEqual(st, 400)                                                       # 15 or 16 digits
        st, _ = put({'npwp': None})
        self.assertEqual(st, 200)                                                       # optional: can be deleted
        st, _ = put({'name': ''})
        self.assertEqual(st, 400)                                                       # required: cannot be deleted
        st, _ = put({'code': 'ALI'})
        self.assertEqual(st, 409)                                                       # unique
        st, _ = put({'functional_currency': 'USD'})
        self.assertEqual(st, 409)                                                       # journals exist
        st, _ = put({'go_live_date': '2024-01-01'})
        self.assertEqual(st, 409)
        st, _ = put({'entity_status': 'SUBSIDIARY_DIRECT', 'parent_id': 2})
        self.assertEqual(st, 400)                                                       # ALI is not a parent company
        st, _ = put({'parent_id': 2}, cid=2)
        self.assertEqual(st, 400)                                                       # not its own parent
        st, _ = put({'entity_status': 'SUBSIDIARY_INDIRECT'}, cid=2)
        self.assertEqual(st, 400)                                                       # indirect = held through a direct subsidiary
        st, _ = put({'entity_status': 'ASSOCIATE'}, cid=2)
        self.assertEqual(st, 200)
        st, cons = self.acc.req('GET', '/api/consolidation?as_of=2026-11-30')
        self.assertEqual(st, 404)                                                       # an associate is not consolidated
        st, _ = put({'entity_status': 'SUBSIDIARY_DIRECT'}, cid=2)
        self.assertEqual(st, 200)
        st, cons = self.acc.req('GET', '/api/consolidation?as_of=2026-11-30')
        self.assertEqual((st, len(cons['entities']), cons['balanced']), (200, 2, True))
        st, _ = put({'entity_status': 'SUBSIDIARY_DIRECT', 'parent_id': None}, cid=2)
        self.assertEqual(st, 400)                                                       # a subsidiary needs its parent
        st, _ = put({'legal_form': 'PT Tbk', 'industry': 'Distribusi TI'})
        self.assertEqual(st, 200)
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        self.assertEqual((lk['company']['legal_form'], lk['company']['industry'], lk['company']['npwp']), ('PT Tbk', 'Distribusi TI', None))
        st, _ = put({'rt': '5', 'rw': '12', 'kelurahan': 'Karet Semanggi', 'kecamatan': 'Setiabudi',
                     'address_2': 'Jl. Gatot Subroto 1', 'founding_date': '2010-03-15'})
        self.assertEqual(st, 200)                                                       # address detail fields save
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        self.assertEqual((lk['company']['rt'], lk['company']['rw'], lk['company']['kecamatan'], lk['company']['founding_date']),
                         ('005', '012', 'Setiabudi', '2010-03-15'))
        st, _ = put({'rt': 'abc'})
        self.assertEqual(st, 400)
        st, _ = put({'founding_date': '2999-01-01'})
        self.assertEqual(st, 400)
        st, _ = put({'provinsi': 'DKI Jakarta', 'kode_pos': '12930'})
        self.assertEqual(st, 200)
        st, _ = put({'kode_pos': '1293'})
        self.assertEqual(st, 400)                                                       # 5 digits
        st, _ = put({'provinsi': 'Jakarta Raya'})
        self.assertEqual(st, 400)                                                       # one of the 38 provinces
        st, _ = put({'akta_notaris': 'Dr. Budi Santoso, S.H., M.Kn.', 'akta_nomor': '15', 'akta_tanggal': '2010-03-15',
                     'sk_menteri_nomor': 'AHU-0012345.AH.01.01.Tahun 2010', 'sk_menteri_tanggal': '2010-04-02'})
        self.assertEqual(st, 200)                                                       # deed and ministerial approval
        st, _ = put({'sk_menteri_tanggal': '2010-03-01'})
        self.assertEqual(st, 400)                                                       # approval before the deed
        st, _ = put({'akta_tanggal': '2010-13-40'})
        self.assertEqual(st, 400)
        st, r = put({'kodepos': '12930'})
        self.assertEqual(st, 400)                                                       # unknown field is reported, not dropped
        self.assertIn('kodepos', r['error'])
        st, _ = self.acc.req('PUT', '/api/companies/1', {'industry': 'x'})
        self.assertEqual(st, 403)
        # delete (archive) the company profile
        st, _ = self.admin.req('DELETE', '/api/companies/1', {'confirm': 'XXX'})
        self.assertEqual(st, 400)                                                       # wrong confirmation code
        st, r = self.admin.req('DELETE', '/api/companies/1', {'confirm': 'ANN'})
        self.assertEqual(st, 409)                                                       # parent of ALI
        st, r = self.acc.req('DELETE', '/api/companies/2', {'confirm': 'ALI'})
        self.assertEqual(st, 403)
        st, r = self.admin.req('DELETE', '/api/companies/2', {'confirm': 'ALI'})
        self.assertEqual(st, 200, r)
        self.assertGreater(r['journals_kept'], 0)
        st, _ = self.admin.req('GET', '/api/c/2/lookups')
        self.assertEqual(st, 404)                                                       # gone from every menu
        st, me = self.admin.req('GET', '/api/me')
        self.assertEqual([c['code'] for c in me['companies']], ['ANN'])
        st, _ = self.admin.req('DELETE', '/api/companies/1', {'confirm': 'ANN'})
        self.assertEqual(st, 409)                                                       # the last active company

    def test_33_dev_mode_login(self):
        # Normal server: an empty password is rejected and dev mode is off.
        c = Client(self.base)
        self.assertEqual(c.req('GET', '/api/config')[1], {'dev_mode': False})
        self.assertEqual(c.req('POST', '/api/login', {'username': 'auditor', 'password': ''})[0], 401)
        # Dev mode refuses to start on a non-loopback host.
        env = dict(os.environ, CATATAN_DB=os.path.join(self.tmp, 'test.db'), CATATAN_QUIET='1')
        app = os.path.join(ROOT, 'server', 'app.py')
        r = subprocess.run([sys.executable, app, '--dev', '--host', '0.0.0.0', '--port', str(free_port())], env=env,
                           capture_output=True, text=True, timeout=20)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('loopback', r.stderr)
        # Dev server on loopback: username only signs in; a wrong password still fails; unknown users fail.
        port = free_port()
        p = subprocess.Popen([sys.executable, app, '--dev', '--port', str(port)], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            base = f'http://127.0.0.1:{port}'
            for _ in range(50):
                try:
                    urllib.request.urlopen(base + '/')
                    break
                except Exception:
                    time.sleep(0.1)
            d = Client(base)
            self.assertEqual(d.req('GET', '/api/config')[1], {'dev_mode': True})
            st, me = Client(base).req('GET', '/api/me')                                  # no session: runs as admin
            self.assertEqual((st, me['user']['username']), (200, 'admin'))
            self.assertEqual(d.req('POST', '/api/login', {'username': 'nobody', 'password': ''})[0], 401)
            self.assertEqual(d.req('POST', '/api/login', {'username': 'admin', 'password': 'wrong'})[0], 200)  # password ignored
            self.assertEqual(d.req('POST', '/api/login', {'username': 'admin', 'password': ''})[0], 200)
            st, me = d.req('GET', '/api/me')
            self.assertEqual((st, me['user']['username']), (200, 'admin'))
            import sqlite3
            db = sqlite3.connect(os.path.join(self.tmp, 'test.db'))
            n = db.execute("SELECT COUNT(*) FROM audit_log WHERE action='LOGIN_DEV'").fetchone()[0]
            db.close()
            self.assertEqual(n, 2)
        finally:
            p.terminate()
            p.wait()

    def test_34_kbli_activities(self):
        st, r = self.admin.req('PUT', '/api/companies/1', {'kbli_code': '12345'})
        self.assertEqual(st, 400)
        self.assertIn('KBLI 2025', r['error'])
        self.assertEqual(self.acc.req('PUT', '/api/companies/1', {'kbli_code': '46511'})[0], 403)
        self.assertEqual(self.admin.req('PUT', '/api/companies/1', {'klu_code': '46511'})[0], 400)   # no separate KLU any more
        st, r = self.admin.req('PUT', '/api/companies/1', {'kbli_code': ' 46511 '})
        self.assertEqual(st, 200, r)
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        self.assertEqual((lk['company']['kbli_code'], lk['company']['klu_code']), ('46511', '46511'))   # KLU = KBLI
        st, data = self.admin.req('GET', '/data/kbli2025.json')
        self.assertEqual((st, len(data['codes'])), (200, 1559))
        # several business activities; the first is the main one and is mirrored in industry / kbli_code / klu_code
        acts = [{'uraian': 'Perdagangan besar komputer', 'kbli': '46511'},
                {'uraian': 'Perdagangan besar perangkat lunak', 'kbli': '46512', 'klu': '99999', 'klu_ref': '2020'},   # old client: KLU ignored
                {'uraian': '', 'kbli': ''}]
        st, r = self.admin.req('PUT', '/api/companies/1', {'business_activities': acts})
        self.assertEqual(st, 200, r)
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        co = lk['company']
        self.assertEqual(co['business_activities'], [{'uraian': 'Perdagangan besar komputer', 'kbli': '46511'},
                                                     {'uraian': 'Perdagangan besar perangkat lunak', 'kbli': '46512'}])
        self.assertEqual((co['industry'], co['kbli_code'], co['klu_code']), ('Perdagangan besar komputer', '46511', '46511'))
        dup = [{'uraian': 'a', 'kbli': '46511'}, {'uraian': 'b', 'kbli': '46511'}]
        self.assertEqual(self.admin.req('PUT', '/api/companies/1', {'business_activities': dup})[0], 400)
        self.assertEqual(self.admin.req('PUT', '/api/companies/1', {'business_activities': [{'uraian': 'x', 'kbli': '99999'}]})[0], 400)
        self.assertEqual(self.admin.req('PUT', '/api/companies/1', {'business_activities': [{'uraian': 'x', 'npwp': '1'}]})[0], 400)
        # an older client that sets only the main activity keeps the other activities
        self.assertEqual(self.admin.req('PUT', '/api/companies/1', {'industry': 'Distribusi TI'})[0], 200)
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        self.assertEqual([a['uraian'] for a in lk['company']['business_activities']], ['Distribusi TI', 'Perdagangan besar perangkat lunak'])
        st, calk = self.acc.req('GET', '/api/c/1/calk?as_of=2025-12-31')
        self.assertIn('Distribusi TI dan Perdagangan besar perangkat lunak', json.dumps(calk, ensure_ascii=False))
        self.assertEqual(self.admin.req('PUT', '/api/companies/1', {'business_activities': []})[0], 200)
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        self.assertEqual((lk['company']['business_activities'], lk['company']['industry'], lk['company']['klu_code']), ([], None, None))

    def test_35_company_code(self):
        st, me = self.admin.req('GET', '/api/me')
        codes = {c['code']: c['company_code'] for c in me['companies']}
        self.assertEqual(codes.get('ANN'), '1000')   # parent: 1xxx series
        put = lambda body: self.admin.req('PUT', '/api/companies/1', body)
        self.assertEqual(put({'company_code': '2000'})[0], 400)   # parent cannot take a subsidiary code
        self.assertEqual(put({'company_code': '10a0'})[0], 400)
        self.assertEqual(put({'company_code': ''})[0], 400)       # required
        self.assertEqual(put({'company_code': '1005'})[0], 200)
        st, me = self.admin.req('GET', '/api/me')
        self.assertIn('1005', [c['company_code'] for c in me['companies']])
        st, r = self.admin.req('GET', '/api/companies/1/next-code?status=SUBSIDIARY_DIRECT')
        self.assertEqual(st, 200)
        self.assertTrue(r['company_code'].startswith('2'))
        self.assertEqual(self.admin.req('GET', '/api/companies/1/next-code?status=X')[0], 400)
        self.assertEqual(self.acc.req('GET', '/api/companies/1/next-code?status=PARENT')[0], 403)
        self.assertEqual(put({'company_code': '1000'})[0], 200)

    def test_36_account_delete(self):
        st, lk = self.acc.req('GET', '/api/c/1/lookups')
        opex = next(f['key'] for f in lk['fs_lines'] if f['statement'] == 'IS')
        body = {'code': '600-900-000-9991', 'name': 'Akun uji hapus', 'category': 'OPEX', 'fs_line': opex, 'cf_line': 'OPERATING'}
        st, r = self.acc.req('POST', '/api/c/1/accounts', body)
        self.assertEqual(st, 200, r)
        new_id = r['id']
        self.assertEqual(self.viewer.req('DELETE', f'/api/c/1/accounts/{new_id}')[0], 403)
        # opening balances are locked here (the first period of the demo data is closed)
        st, acc = self.acc.req('GET', '/api/c/1/accounts')
        self.assertTrue(acc['opening_locked'])
        self.assertEqual(self.acc.req('PUT', f'/api/c/1/accounts/{new_id}', {'opening_balance': '1500'})[0], 409)
        # an opening balance blocks deletion until it is set back to zero
        import sqlite3
        db = sqlite3.connect(os.path.join(self.tmp, 'test.db'))
        db.execute("UPDATE accounts SET opening_balance=150000 WHERE id=?", (new_id,)); db.commit()
        st, r = self.acc.req('DELETE', f'/api/c/1/accounts/{new_id}')
        self.assertEqual(st, 409)
        self.assertIn('opening balance', r['error'])
        db.execute("UPDATE accounts SET opening_balance=0 WHERE id=?", (new_id,)); db.commit(); db.close()
        self.assertEqual(self.acc.req('DELETE', f'/api/c/1/accounts/{new_id}')[0], 200)
        st, lk = self.acc.req('GET', '/api/c/1/lookups')
        self.assertNotIn('600-900-000-9991', [a['code'] for a in lk['accounts']])
        # an account with journal lines is kept (audit trail)
        st, r = self.acc.req('DELETE', f"/api/c/1/accounts/{self.ids['1-1101']}")
        self.assertEqual(st, 409)
        self.assertIn('journal line', r['error'])
        self.assertIn('Inactive', r['error'])
        self.assertEqual(self.acc.req('DELETE', '/api/c/1/accounts/999999')[0], 404)

    def test_37_parent_groups(self):
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        self.assertIn('Aset Tidak Lancar', [g['name'] for g in lk['parent_groups']])
        base = {'name': 'Kas Kecil Cabang', 'category': 'ASSET', 'fs_line': 'cash', 'cf_line': 'CASH'}
        self.assertEqual(self.admin.req('POST', '/api/c/1/accounts', {**base, 'code': '100-100-100-1191', 'parent_id': 'grp:XX'})[0], 400)
        self.assertEqual(self.admin.req('POST', '/api/c/1/accounts', {**base, 'code': '100-100-100-1191', 'parent_id': 'grp:CL'})[0], 400)  # wrong category
        st, r = self.admin.req('POST', '/api/c/1/accounts', {**base, 'code': '100-100-100-1191', 'parent_id': 'grp:CA'})
        self.assertEqual(st, 200, r)
        accts = {a['code']: a for a in self.admin.req('GET', '/api/c/1/accounts')[1]['accounts']}
        self.assertEqual(accts['100-100-100-1191']['parent_id'], accts['100-100-000-0000']['id'])    # group header created
        self.assertEqual(accts['100-100-000-0000']['parent_id'], accts['100-000-000-0000']['id'])    # under its root
        st, r2 = self.admin.req('POST', '/api/c/1/accounts', {**base, 'code': '100-100-100-1193', 'parent_id': 'grp:CA'})
        self.assertEqual(st, 200, r2)
        accts = {a['code']: a for a in self.admin.req('GET', '/api/c/1/accounts')[1]['accounts']}
        self.assertEqual(accts['100-100-100-1193']['parent_id'], accts['100-100-000-0000']['id'])    # existing header reused
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/accounts/{r2['id']}")[0], 200)
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/accounts/{r['id']}")[0], 200)

    def test_38_account_code_format(self):
        base = {'name': 'Kas Tes', 'category': 'ASSET', 'fs_line': 'cash', 'cf_line': 'CASH', 'parent_id': 'grp:CA'}
        for bad in ('1-1234', 'A10-000-000-0001', '110-000-000-001', '110-000-000-00011', '110.000.000.0001'):
            self.assertEqual(self.admin.req('POST', '/api/c/1/accounts', {**base, 'code': bad})[0], 400, bad)
        st, r = self.admin.req('POST', '/api/c/1/accounts', {**base, 'code': '1001001001192'})        # digits only
        self.assertEqual(st, 200, r)
        accts = {a['id']: a['code'] for a in self.admin.req('GET', '/api/c/1/accounts')[1]['accounts']}
        self.assertEqual(accts[r['id']], '100-100-100-1192')                                            # dashes added
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/accounts/{r['id']}")[0], 200)

    def test_39_header_none_mappings(self):
        body = {'code': '100-300-000-0000', 'name': 'Header Uji', 'category': 'ASSET', 'is_header': True,
                'cf_line': 'NONE', 'fiscal_treatment': 'NONE', 'parent_id': 'grp:NCA'}
        st, r = self.admin.req('POST', '/api/c/1/accounts', body)
        self.assertEqual(st, 200, r)
        accts = {a['code']: a for a in self.admin.req('GET', '/api/c/1/accounts')[1]['accounts']}
        self.assertEqual((accts['100-300-000-0000']['cf_line'], accts['100-300-000-0000']['fiscal_treatment']), ('NONE', 'NONE'))
        self.assertEqual(accts['100-200-000-0000']['fiscal_treatment'], 'NONE')                       # auto-created group header
        self.assertEqual(self.admin.req('POST', '/api/c/1/accounts', {**body, 'code': '100-300-000-0001', 'fiscal_treatment': 'XX'})[0], 400)
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/accounts/{r['id']}")[0], 200)

    def test_40_kelompok_field(self):
        body = {'code': '100-100-100-1194', 'name': 'Kas Uji', 'category': 'ASSET', 'fs_line': 'cash', 'cf_line': 'CASH',
                'kelompok': '  Kas dan Setara Kas  '}
        st, r = self.admin.req('POST', '/api/c/1/accounts', body)
        self.assertEqual(st, 200, r)
        get = lambda: next(a for a in self.admin.req('GET', '/api/c/1/accounts')[1]['accounts'] if a['id'] == r['id'])
        self.assertEqual(get()['kelompok'], 'Kas dan Setara Kas')                                       # stored, trimmed
        self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{r['id']}", {'name': 'Kas Uji 2'})[0], 200)
        self.assertEqual(get()['kelompok'], 'Kas dan Setara Kas')                                       # kept when not sent
        self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{r['id']}", {'kelompok': ''})[0], 200)
        self.assertIsNone(get()['kelompok'])                                                            # can be cleared
        self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{r['id']}", {'sub_akun': ' Bank '})[0], 200)
        self.assertEqual(get()['sub_akun'], 'Bank')                                                     # Sub Akun stored, trimmed
        self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{r['id']}", {'account_no': ' 123-456-7890 '})[0], 200)
        self.assertEqual(get()['account_no'], '123-456-7890')                                          # No. rekening stored
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/accounts/{r['id']}")[0], 200)

    def test_41_parent_same_group(self):
        # An Other Expenses account may sit under the Beban Usaha group; an asset may not.
        body = {'code': '600-100-100-0091', 'name': 'Beban Lain Uji', 'category': 'OTHER_EXPENSE', 'fs_line': 'other_expense',
                'cf_line': 'OPERATING', 'parent_id': 'grp:OPEX'}
        st, r = self.admin.req('POST', '/api/c/1/accounts', body)
        self.assertEqual(st, 200, r)
        st, e = self.admin.req('POST', '/api/c/1/accounts', {**body, 'code': '600-100-100-0092', 'category': 'ASSET', 'fs_line': 'cash'})
        self.assertEqual(st, 400)
        self.assertIn('Group Akun', e['error'])
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/accounts/{r['id']}")[0], 200)

    def test_43_trial_balance_follows_coa(self):
        # The Trial Balance reads the Chart of Accounts live: a new account, a rename and an opening balance show at once.
        golive = self.admin.req('GET', '/api/c/1/lookups')[1]['company']['go_live_date']
        tb = lambda: {a['code']: a for a in self.admin.req('GET', f'/api/c/1/trial-balance?from={golive}&to=2099-12-31')[1]['accounts']}
        body = {'code': '100-100-100-1195', 'name': 'Kas TB Uji', 'category': 'ASSET', 'fs_line': 'cash', 'cf_line': 'CASH', 'parent_id': 'grp:CA'}
        st, r = self.admin.req('POST', '/api/c/1/accounts', body)
        self.assertEqual(st, 200, r)
        row = tb()['100-100-100-1195']
        self.assertEqual((row['name'], row['opening'], row['is_header']), ('Kas TB Uji', 0, 0))          # new account listed
        self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{r['id']}", {'name': 'Kas TB Uji 2'})[0], 200)
        self.assertEqual(tb()['100-100-100-1195']['name'], 'Kas TB Uji 2')                                # rename shows
        accts = self.admin.req('GET', '/api/c/1/accounts')[1]
        t = tb()
        for a in accts['accounts']:                                                                     # stored opening = TB opening
            if not a['is_header'] and a['opening_balance']:
                self.assertEqual(t[a['code']]['opening'], a['opening_balance'] * (1 if a['normal_balance'] == 'D' else -1), a['code'])
        if not accts.get('opening_locked'):
            before = tb()['100-100-000-0000']['opening']
            self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{r['id']}", {'opening_balance': '1250000'})[0], 200)
            t = tb()
            self.assertEqual(t['100-100-100-1195']['opening'], 125000000)                                # opening balance shows
            self.assertEqual(t['100-100-000-0000']['opening'], before + 125000000)                      # and rolls up to Aset Lancar
            self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{r['id']}", {'opening_balance': '0'})[0], 200)
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/accounts/{r['id']}")[0], 200)
        self.assertNotIn('100-100-100-1195', tb())                                                       # deleted → gone

    def test_44_standard_coa_for_every_company(self):
        # One COA for all companies: server/coa_standard.csv goes into any company that has no accounts yet.
        import importlib, tempfile
        sys.path.insert(0, os.path.join(ROOT, 'server'))
        db = importlib.import_module('db')
        rows_ = db.load_standard_coa()
        codes = [r['code'] for r in rows_]
        self.assertEqual(len(codes), len(set(codes)))                                                   # unique numbers
        self.assertTrue(all(re.fullmatch(r'\d{3}-\d{3}-\d{3}-\d{4}', c) for c in codes))              # 000-000-000-0000
        seen = set()
        for r in rows_:
            self.assertTrue(not r['parent_code'] or r['parent_code'] in seen, r['code'])                # parent listed first
            seen.add(r['code'])
            if r['is_header'] != '1':
                self.assertTrue(r['fs_line'], r['code'])                                                # every account mapped
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(os.path.join(d, 't.db'))
            db.init_schema(conn)
            with db.Tx(conn):
                db.sync_fs_lines(conn)
                fs = {k for (k,) in conn.execute("SELECT key FROM fs_lines")}
                self.assertTrue({r['fs_line'] for r in rows_ if r['fs_line']} <= fs)                   # mapping keys exist
                for code in ('A', 'B'):
                    conn.execute("INSERT INTO companies(code, name) VALUES (?, ?)", (code, f'PT {code}'))
                done = db.install_coa_for_empty_companies(conn)
                self.assertEqual(sorted(done.values()), [len(rows_), len(rows_)])                       # both companies, full COA
                self.assertEqual(db.install_coa_for_empty_companies(conn), {})                          # only empty companies
                self.assertEqual(db.install_standard_coa(conn, 1), 0)                                   # re-run adds nothing
                kas = conn.execute("SELECT a.name, a.sub_akun, p.code FROM accounts a JOIN accounts p ON p.id=a.parent_id "
                                   "WHERE a.company_id=2 AND a.code='100-100-010-0001'").fetchone()
                self.assertEqual(tuple(kas), ('Kas - Rupiah', 'Kas', '100-100-010-0000'))              # under Kas dan Setara Kas
            conn.close()

    def test_45_opening_balance_upload_from_excel(self):
        # Trial Balance → Upload Excel: the file is read into per-account amounts (nothing saved), Sumber = Excel on save.
        import base64, importlib
        sys.path.insert(0, os.path.join(ROOT, 'server'))
        ex = importlib.import_module('exporters')
        app = importlib.import_module('app')
        self.assertEqual([app.parse_amount(v) for v in ('1.500.000', '1.500.000,50', '1,500,000.50', 'Rp 2.000', '(750)', '-1.000', '', 1250.5, 3)],
                         [150000000, 150000050, 150000050, 200000, -75000, -100000, 0, 125050, 300])
        st, tpl = self.admin.req('GET', '/api/c/1/opening/import-template', raw=True)
        self.assertEqual(st, 200)
        sheet = ex.read_table('t.xlsx', tpl)
        self.assertEqual(sheet[0][:7], ['Chart of Account', 'Akun', 'Sub Akun', 'Normal Balance', 'Business Area', 'Segment', 'Saldo Awal (Rp)'])
        accts = [a for a in self.admin.req('GET', '/api/c/1/accounts')[1]['accounts'] if not a['is_header'] and (a['currency'] or 'IDR') == 'IDR']
        d = next(a for a in accts if a['normal_balance'] == 'D')
        c = next(a for a in accts if a['normal_balance'] == 'C')
        hdr = next(a for a in self.admin.req('GET', '/api/c/1/accounts')[1]['accounts'] if a['is_header'])
        up = lambda sheet_: self.admin.req('POST', '/api/c/1/opening/import', {'filename': 'ob.xlsx', 'data': base64.b64encode(
            ex.build_xlsx([{'name': 'S', 'title': 'Saldo awal', 'columns': [{'label': h} for h in sheet_[0]], 'rows': sheet_[1:]}])).decode()})
        st, r = up([['Chart of Account', 'Saldo Awal (Rp)'], [d['code'], '1.500.000'], [c['code'], 250000], ['', '']])
        self.assertEqual(st, 200, r)
        self.assertEqual(r['errors'], [])
        self.assertEqual({x['code']: x['opening_balance'] for x in r['rows']}, {d['code']: 150000000, c['code']: 25000000})
        st, r = up([['COA', 'Debit (Rp)', 'Kredit (Rp)'], [d['code'], 0, 1000], [c['code'], 0, 1000]])       # debit/kredit columns
        self.assertEqual({x['code']: x['opening_balance'] for x in r['rows']}, {d['code']: -100000, c['code']: 100000})
        st, r = up([['Chart of Account', 'Saldo Awal'], ['999-999-999-9999', 1], [d['code'], 'abc'], [hdr['code'], 5], [c['code'], 1], [c['code'], 2]])
        self.assertEqual([e['row'] for e in r['errors']], [3, 4, 5, 7])                                  # unknown, bad number, header, twice
        self.assertEqual(up([['Nama', 'Nilai'], ['x', 1]])[0], 400)                                       # no usable columns
        self.assertEqual(self.viewer.req('POST', '/api/c/1/opening/import', {'filename': 'x.csv', 'data': ''})[0], 403)
        lk = self.admin.req('GET', '/api/c/1/accounts')[1]
        if not lk.get('opening_locked'):
            self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{d['id']}", {'opening_balance': '1500000', 'opening_source': 'EXCEL',
                                                                                  'opening_source_ref': 'ob.xlsx'})[0], 200)
            a = next(x for x in self.admin.req('GET', '/api/c/1/accounts')[1]['accounts'] if x['id'] == d['id'])
            self.assertEqual(a['opening_source'], 'EXCEL')
            self.assertTrue(a['opening_source_ref'].startswith('ob.xlsx'))
            self.admin.req('PUT', f"/api/c/1/accounts/{d['id']}", {'opening_balance': str(d['opening_balance'] / 100)})

    def test_46_branch_business_area_and_segment(self):
        # Master Data Perusahaan: a branch carries its Business Area (BA) and Segment, e.g. JKT · 1100 · Head Office - DKI Jakarta · Rental.
        st, r = self.admin.req('POST', '/api/c/1/branches', {'code': 'jkt9', 'name': 'Head Office - DKI Jakarta', 'business_area': '1100', 'segment': 'Rental'})
        self.assertEqual(st, 200, r)
        get = lambda: next(x for x in self.admin.req('GET', '/api/c/1/lookups')[1]['branches'] if x['id'] == r['id'])
        self.assertEqual((get()['code'], get()['business_area'], get()['name'], get()['segment']), ('JKT9', '1100', 'Head Office - DKI Jakarta', 'Rental'))
        self.assertEqual(self.admin.req('PUT', f"/api/c/1/branches/{r['id']}", {'segment': 'Juru Mudi'})[0], 200)
        self.assertEqual((get()['business_area'], get()['segment']), ('1100', 'Juru Mudi'))                 # BA kept, segment changed
        self.assertEqual(self.admin.req('PUT', f"/api/c/1/branches/{r['id']}", {'business_area': '', 'name': 'HO'})[0], 200)
        self.assertEqual((get()['business_area'], get()['name'], get()['segment']), (None, 'HO', 'Juru Mudi'))
        self.assertEqual(self.viewer.req('POST', '/api/c/1/branches', {'code': 'X1', 'name': 'x'})[0], 403)
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/branches/{r['id']}")[0], 200)
        self.assertEqual(self.admin.req('POST', '/api/c/1/business_areas', {'code': 'A', 'name': 'a'})[0], 404)   # no separate lists

    def test_47_trial_balance_by_business_area_and_segment(self):
        # Trial Balance / General Ledger filter on Business Area and Segment = the journals of every branch that carries them.
        brs = self.admin.req('GET', '/api/c/1/lookups')[1]['branches']
        b1, b2 = brs[0], brs[1]
        for b, ba, seg in ((b1, '1100', 'Rental'), (b2, '1200', 'Rental')):
            self.assertEqual(self.admin.req('PUT', f"/api/c/1/branches/{b['id']}", {'business_area': ba, 'segment': seg})[0], 200)
        try:
            tb = lambda qs: {a['code']: (a['debit'], a['credit']) for a in self.admin.req('GET', f'/api/c/1/trial-balance?from=2025-01-01&to=2099-12-31&{qs}')[1]['accounts']}
            one_, two, both = tb(f"branch={b1['id']}"), tb(f"branch={b2['id']}"), tb('seg=Rental')
            self.assertEqual(tb('ba=1100'), one_)                                                           # BA 1100 = branch 1
            self.assertEqual(both, {k: (one_[k][0] + two[k][0], one_[k][1] + two[k][1]) for k in one_})     # segment = both branches
            self.assertTrue(any(d or c for d, c in both.values()))
            self.assertEqual(tb('ba=1100&seg=Rental'), one_)                                                # both filters together
            self.assertFalse(any(d or c for d, c in tb('seg=Logistik').values()))                          # no branch -> nothing
            r = self.admin.req('GET', '/api/c/1/trial-balance?from=2025-01-01&to=2099-12-31&ba=1100')[1]
            self.assertTrue(r['filtered'])
            full = self.admin.req('GET', '/api/c/1/trial-balance?from=2025-01-01&to=2099-12-31')[1]
            ar = full['areas']
            self.assertTrue(any(len(v) > 1 for v in ar.values()))                                          # some accounts split
            for a in full['accounts']:                                                                      # split rows add up
                if not a['is_header'] and (a['debit'] or a['credit']):
                    self.assertEqual((sum(x['debit'] for x in ar.get(a['code'], [])), sum(x['credit'] for x in ar.get(a['code'], []))),
                                     (a['debit'] - a['adj_debit'], a['credit'] - a['adj_credit']), a['code'])   # splits = transactions without Adjustment
            self.assertTrue({('1100', 'Rental'), ('1200', 'Rental')} >= {(x['business_area'], x['segment']) for v in ar.values() for x in v} - {(None, None)})
            seg = self.admin.req('GET', '/api/c/1/trial-balance?from=2025-01-01&to=2099-12-31&ba=1100')[1]['areas']
            self.assertEqual({x['business_area'] for v in seg.values() for x in v}, {'1100'})              # follows the filter
            gl = lambda qs: sum(a['debit'] for a in self.admin.req('GET', f'/api/c/1/ledger?from=2025-01-01&to=2099-12-31&{qs}')[1]['accounts'])
            self.assertEqual(gl('ba=1100'), gl(f"branch={b1['id']}"))                                       # General Ledger too
        finally:
            for b in (b1, b2):
                self.admin.req('PUT', f"/api/c/1/branches/{b['id']}", {'business_area': b.get('business_area') or '', 'segment': b.get('segment') or ''})

    def test_48_adjustment_and_elimination(self):
        # Adjustment (AJ) = company level, in its own books; Eliminasi (EL, scope CONSOL) = consolidation level only.
        import sqlite3
        db = sqlite3.connect(os.path.join(self.tmp, 'test.db'))   # test_32 archives ALI: bring the group back for this test
        was = db.execute("SELECT is_active FROM companies WHERE id=2").fetchone()[0]
        db.execute("UPDATE companies SET is_active=1 WHERE id=2"); db.commit()
        self.addCleanup(lambda: (db.execute("UPDATE companies SET is_active=? WHERE id=2", (was,)), db.commit(), db.close()))
        tb = lambda: {a['code']: (a['debit'], a['credit']) for a in self.acc.req('GET', '/api/c/1/trial-balance?from=2026-01-01&to=2026-12-31')[1]['accounts']}
        cons = lambda: self.acc.req('GET', '/api/consolidation?as_of=2026-12-31')[1]
        line = lambda c, key: next((r for r in c['sheet'] if r['key'] == key), {'elimination': 0, 'consolidated': 0})
        # adjustment: posted AJ shows in the company's trial balance
        st, r = self.journal(journal_type='AJ', description='Adjustment uji', submit=True)
        self.assertEqual(st, 200, r)
        before = tb()['6-2007']
        self.assertEqual(self.appr.req('POST', f"/api/c/1/journals/{r['id']}/approve", {})[0], 200)
        self.assertEqual(tb()['6-2007'][0] - before[0], 150000000)
        self.assertIn(r['id'], [j['id'] for j in self.acc.req('GET', '/api/c/1/journals?type=AJ&status=ALL')[1]['items']])
        # elimination rules
        g = self.acc.req('GET', '/api/consolidation/group')[1]
        self.assertEqual(g.get('parent_id'), 1, g)
        el = lambda cid=1, **kw: self.acc.req('POST', f'/api/c/{cid}/journals', {'date': '2026-12-05', 'journal_type': 'EL', 'description': 'Eliminasi uji',
            'scope': 'CONSOL', 'lines': [{'account_id': self.ids['4-1002'], 'debit': 1000000}, {'account_id': self.ids['2-1102'], 'credit': 1000000}], **kw})
        self.assertEqual(el(scope='ENTITY')[0], 400)                                                  # EL only at consolidation level
        self.assertEqual(self.journal(scope='CONSOL')[0], 400)                                        # consolidation level only for EL
        self.assertEqual(el(cid=2)[0], 400)                                                           # kept by the group parent
        c0, tb0 = cons(), tb()
        st, r = el(submit=True)
        self.assertEqual(st, 200, r)
        self.assertEqual(self.appr.req('POST', f"/api/c/1/journals/{r['id']}/approve", {})[0], 200)
        c1 = cons()
        self.assertEqual(tb(), tb0)                                                                   # company books untouched
        t = {a['code']: a for a in self.acc.req('GET', '/api/c/1/trial-balance?from=2026-01-01&to=2026-12-31')[1]['accounts']}
        self.assertEqual((t['4-1002']['el_debit'], t['2-1102']['el_credit']), (100000000, 100000000))   # Eliminasi columns
        self.assertEqual(t['2-1102']['ending_el'] - t['2-1102']['ending'], -100000000)
        self.assertGreaterEqual(t['6-2007']['adj_debit'], 150000000)                                     # Adjustment columns
        self.assertNotIn(r['id'], [j['id'] for j in self.acc.req('GET', '/api/c/1/journals?status=ALL&size=500')[1]['items']])
        self.assertIn(r['id'], [j['id'] for j in self.acc.req('GET', '/api/c/1/journals?scope=CONSOL&status=ALL')[1]['items']])
        self.assertEqual(line(c1, 'revenue')['consolidated'] - line(c0, 'revenue')['consolidated'], -100000000)   # revenue down
        self.assertEqual(line(c1, 'ap_related')['consolidated'] - line(c0, 'ap_related')['consolidated'], 100000000)  # liability up
        self.assertEqual(line(c1, 'current_profit')['consolidated'] - line(c0, 'current_profit')['consolidated'], -100000000)
        self.assertTrue(c1['balanced'])
        self.assertTrue(any(e.get('manual') and e['journal_id'] == r['id'] for e in c1['eliminations']))
        self.assertEqual(self.acc.req('GET', '/api/consolidation?as_of=2025-12-31')[1]['eliminations'],
                         [e for e in self.acc.req('GET', '/api/consolidation?as_of=2025-12-31')[1]['eliminations'] if not e.get('manual')])  # other year: not used
        # reversal is an elimination too and cancels the effect once posted
        st, rv = self.acc.req('POST', f"/api/c/1/journals/{r['id']}/reverse", {'date': '2026-12-06'})
        self.assertEqual(st, 200, rv)
        self.assertEqual(self.acc.req('POST', f"/api/c/1/journals/{rv['id']}/submit", {})[0], 200)
        self.assertEqual(self.appr.req('POST', f"/api/c/1/journals/{rv['id']}/approve", {})[0], 200)
        c2 = cons()
        self.assertEqual(line(c2, 'revenue')['consolidated'], line(c0, 'revenue')['consolidated'])
        self.assertTrue(c2['balanced'])

    def test_42_fs_lines_from_csv(self):
        st, lk = self.admin.req('GET', '/api/c/1/lookups')
        fs = {f['key']: f for f in lk['fs_lines']}
        active = [f for f in lk['fs_lines'] if f['is_active']]
        self.assertEqual(len(active), 139)
        self.assertEqual(fs['goodwill'], {**fs['goodwill'], 'statement': 'BS', 'section': 'NCA', 'is_active': 1})
        self.assertEqual(fs['cash']['label'], 'Kas dan Setara Kas')                                     # key kept
        self.assertEqual(fs['opex_ga']['is_active'], 0)                                                # old line kept, hidden
        body = {'code': '100-200-200-0091', 'name': 'Goodwill Uji', 'category': 'ASSET', 'fs_line': 'goodwill', 'cf_line': 'INVESTING'}
        st, r = self.admin.req('POST', '/api/c/1/accounts', body)
        self.assertEqual(st, 200, r)
        self.assertEqual(self.admin.req('DELETE', f"/api/c/1/accounts/{r['id']}")[0], 200)

    def test_99_still_reconciles(self):
        ok, bad = self.validation_ok()
        self.assertTrue(ok, bad)


    def test_49_balance_sheet_vs_trial_balance(self):
        url = '/api/c/1/balance-sheet?as_of=2026-11-30'
        st, bs = self.acc.req('GET', url)
        self.assertTrue(bs['tb_check']['ok'], bs['tb_check'])
        self.assertEqual([r['label'] for r in bs['tb_check']['rows']], ['Total Aset', 'Total Liabilitas', 'Total Ekuitas'])
        import sqlite3  # a balance on a header account is in the TB but not in the BS: the check must report it
        db = sqlite3.connect(os.path.join(self.tmp, 'test.db'))
        aid, ob = db.execute("SELECT id, opening_balance FROM accounts WHERE company_id=1 AND code='1-1000'").fetchone()
        db.execute("UPDATE accounts SET opening_balance=opening_balance+12345 WHERE id=?", (aid,))
        db.commit()
        self.addCleanup(lambda: (db.execute("UPDATE accounts SET opening_balance=? WHERE id=?", (ob, aid)), db.commit(), db.close()))
        st, bs = self.acc.req('GET', url)
        rc = bs['tb_check']
        self.assertFalse(rc['ok'])
        self.assertEqual([m['code'] for m in rc['missing']], ['1-1000'])
        self.assertIn('header', rc['missing'][0]['reason'])
        self.assertEqual(next(r for r in rc['rows'] if r['key'] == 'assets')['diff'], -12345)

    def test_50_income_statement_psak118_layout(self):
        st, d = self.acc.req('GET', '/api/c/1/income-statement?from=2026-01-01&to=2026-11-30')
        self.assertEqual(st, 200)
        self.assertTrue(d['layout_ok'])
        labels = [r['label'] for r in d['layout'] if r['kind'] != 'heading']
        for a, b in [('PENDAPATAN', 'LABA (RUGI) BRUTO'), ('LABA (RUGI) BRUTO', 'LABA (RUGI) OPERASI'),
                     ('LABA (RUGI) OPERASI', 'LABA (RUGI) SEBELUM PENDANAAN DAN PAJAK PENGHASILAN'),
                     ('Beban Keuangan', 'LABA (RUGI) SEBELUM BEBAN PAJAK'), ('BEBAN PAJAK', 'LABA (RUGI) TAHUN BERJALAN')]:
            self.assertLess(labels.index(a), labels.index(b))
        rows = {r['key']: r for r in d['layout'] if r.get('key')}
        self.assertEqual(rows['rev']['values']['amount'], d['summary']['revenue'])
        self.assertEqual(rows['cogs']['values']['amount'], -d['summary']['cogs'])
        self.assertIn('6-1001', [a['code'] for a in rows['selling']['accounts']])
        # every line equals the sum of its accounts; the last row is the profit that goes to equity
        for r in d['layout']:
            if r['kind'] == 'line':
                self.assertEqual(sum(a['values']['amount'] for a in r['accounts']), r['values']['amount'], r['key'])
        st, bs = self.acc.req('GET', '/api/c/1/balance-sheet?as_of=2026-11-30')
        re = next(l for s in bs['sections'] if s['key'] == 'EQ' for l in s['lines'] if l['key'] == 'retained_earnings')
        cy = next(a for a in re['accounts'] if a.get('computed') and 'tahun berjalan' in a['name'])
        self.assertEqual(cy['amount'], rows['total_ci_after_nci']['values']['amount'])
        # EBIT = profit before financing and income taxes; EBITDA = EBIT + D&A (the depreciation account 6-2004)
        self.assertEqual(rows['ebit']['values']['amount'], rows['pbfit']['values']['amount'])
        self.assertIn('6-2004', [a['code'] for a in rows['da']['accounts']])
        self.assertGreater(rows['da']['values']['amount'], 0)
        self.assertEqual(rows['ebitda']['values']['amount'], rows['ebit']['values']['amount'] + rows['da']['values']['amount'])
        st, m = self.acc.req('GET', '/api/c/1/income-statement?mode=monthly&year=2026')
        self.assertEqual(st, 200, m)
        self.assertEqual(len(m['layout'][-1]['months']), 12)

    def approve(self, jid):
        st, j = self.acc.req('GET', f'/api/c/1/journals/{jid}')
        if j['status'] == 'DRAFT':
            self.acc.req('POST', f'/api/c/1/journals/{jid}/submit', {})
        st, r = self.appr.req('POST', f'/api/c/1/journals/{jid}/approve', {})
        self.assertEqual(st, 200, r)

    def test_51_psak71_expected_credit_loss(self):
        st, d = self.acc.req('GET', '/api/c/1/ecl?as_of=2026-12-31')
        self.assertEqual(st, 200, d)
        self.assertTrue(d['ready'], d['accounts'])
        self.assertEqual([a['code'] for a in d['accounts']['receivables']], ['1-1201'])
        self.assertEqual(d['accounts']['allowance']['code'], '1-1202')
        self.assertEqual(d['accounts']['expense']['code'], '6-2013')
        self.assertEqual(d['reconciliation']['difference'], 0, d['reconciliation'])   # aged items = GL balance
        self.assertEqual(sum(m['ecl'] for m in d['matrix']), d['required'])
        # 10% forward-looking on top of the rates, then book the adjustment
        cfg = d['config']
        st, r = self.acc.req('PUT', '/api/c/1/ecl/config', {**cfg, 'forward_pct': 10})
        self.assertEqual(st, 200, r)
        st, d2 = self.acc.req('GET', '/api/c/1/ecl?as_of=2026-12-31')
        self.assertGreaterEqual(d2['required'], d['required'])
        self.assertTrue(d2['adjustment'])
        st, r = self.acc.req('POST', '/api/c/1/ecl/run', {'as_of': '2026-12-31'})
        self.assertEqual(st, 200, r)
        st, d3 = self.acc.req('GET', '/api/c/1/ecl?as_of=2026-12-31')
        self.assertEqual(d3['adjustment'], 0)                          # pending journal counts: no double booking
        st, r2 = self.acc.req('POST', '/api/c/1/ecl/run', {'as_of': '2026-12-31'})
        self.assertEqual(st, 409)
        self.approve(r['journal_id'])
        st, d4 = self.acc.req('GET', '/api/c/1/ecl?as_of=2026-12-31')
        self.assertEqual(d4['allowance_posted'], d2['required'])
        self.assertEqual(d4['adjustment'], 0)

    def test_52_psak73_lease(self):
        i = self.ids
        body = {'code': 'L-01', 'name': 'Sewa gudang', 'lessor': 'PT Gudang', 'start_date': '2026-12-01', 'term_months': 12,
                'payment': 1000000, 'frequency': 1, 'timing': 'ADVANCE', 'rate': 12, 'rou_account_id': i['1-1501'],
                'depr_account_id': i['6-2004'], 'liability_account_id': i['2-1401'], 'interest_account_id': i['8-1001'],
                'payment_account_id': i['1-1102'], 'recognize': True}
        st, r = self.acc.req('POST', '/api/c/1/leases', body)
        self.assertEqual(st, 200, r)
        rm = 1.12 ** (1 / 12) - 1
        self.assertEqual(r['pv'], round(sum(100000000 / (1 + rm) ** t for t in range(12))))
        st, d = self.acc.req('GET', f"/api/c/1/leases/{r['id']}")
        m = d['schedule']['months']
        self.assertEqual(len(m), 12)
        self.assertEqual(m[-1]['closing'], 0)
        self.assertEqual(sum(x['depreciation'] for x in m), r['rou'])
        self.assertEqual(sum(x['payment'] for x in m), 12 * 100000000)
        self.assertEqual(sum(x['interest'] for x in m), 12 * 100000000 - r['pv'])
        st, p = self.acc.req('GET', '/api/c/1/lease-run?year=2026&month=12')
        self.assertEqual([x['ym'] for x in p['items']], ['2026-12'])
        st, run = self.acc.req('POST', '/api/c/1/lease-run', {'year': 2026, 'month': 12})
        self.assertEqual(st, 200, run)
        st, again = self.acc.req('POST', '/api/c/1/lease-run', {'year': 2026, 'month': 12})
        self.assertEqual(st, 409)
        st, reg = self.acc.req('GET', '/api/c/1/leases?as_of=2026-12-31')
        x = next(l for l in reg['leases'] if l['code'] == 'L-01')
        self.assertEqual(x['booked_through'], '2026-12')
        self.assertEqual(x['liability'], m[0]['closing'])
        self.assertEqual(x['current'] + x['non_current'], x['liability'])
        st, r2 = self.acc.req('DELETE', f"/api/c/1/leases/{r['id']}")
        self.assertEqual(st, 409)        # has journals

    def test_53_investment_equity_method(self):
        i = self.ids
        st, r = self.acc.req('POST', '/api/c/1/investments', {
            'code': 'INV-ALI', 'investee_name': 'PT Arunika Logistik Indonesia', 'investee_company_id': 2,
            'relation': 'ASSOCIATE', 'method': 'COST', 'ownership': 30, 'acquisition_date': '2026-01-01', 'cost': 5000000,
            'investment_account_id': i['1-2201'], 'income_account_id': i['7-1003']})
        self.assertEqual(st, 400)        # associates use the equity method
        st, r = self.acc.req('POST', '/api/c/1/investments', {
            'code': 'INV-ALI', 'investee_name': 'PT Arunika Logistik Indonesia', 'investee_company_id': 2,
            'relation': 'ASSOCIATE', 'method': 'EQUITY', 'ownership': 30, 'acquisition_date': '2026-01-01', 'cost': 5000000,
            'investment_account_id': i['1-2201'], 'income_account_id': i['7-1003']})
        self.assertEqual(st, 200, r)
        iid = r['id']
        st, p = self.acc.req('GET', f'/api/c/1/investments/{iid}/investee-profit?from=2026-01-01&to=2026-11-30')
        self.assertIsNotNone(p['profit'])
        self.assertEqual(p['share'], round(p['profit'] * 30 / 100))
        st, mv = self.acc.req('POST', f'/api/c/1/investments/{iid}/moves', {
            'kind': 'PROFIT', 'date': '2026-12-31', 'period_from': '2026-01-01', 'period_to': '2026-11-30'})
        self.assertEqual(st, 200, mv)
        self.assertEqual(mv['amount'], p['share'])
        st, dv = self.acc.req('POST', f'/api/c/1/investments/{iid}/moves', {
            'kind': 'DIVIDEND', 'date': '2026-12-31', 'amount': 1000000, 'account_id': i['1-1102']})
        self.assertEqual(st, 200, dv)
        self.assertEqual(dv['amount'], -100000000)
        st, reg = self.acc.req('GET', '/api/c/1/investments?as_of=2026-12-31')
        x = next(v for v in reg['investments'] if v['code'] == 'INV-ALI')
        self.assertEqual(x['carrying'], 500000000 + p['share'] - 100000000)
        self.assertEqual(x['pending'], p['share'] - 100000000)   # journals not posted yet
        self.approve(mv['journal_id'])
        self.approve(dv['journal_id'])
        st, reg = self.acc.req('GET', '/api/c/1/investments?as_of=2026-12-31')
        self.assertEqual(next(v for v in reg['investments'] if v['code'] == 'INV-ALI')['pending'], 0)

    def test_54_psak71_excel_upload(self):
        import base64 as b64
        st, lk = self.acc.req('GET', '/api/c/1/lookups')
        cust = next(p for p in lk['partners'] if p['kind'] != 'SUPPLIER')
        csv_text = ("Kode Pelanggan,Nama Pelanggan,No. Invoice,Tanggal Invoice,Jatuh Tempo,Sisa Piutang (Rp)\n"
                    f"{cust['code']},{cust['name']},INV-1,2026-12-15,2027-01-14,1000000\n"          # not yet due
                    "X9,PT Luar,INV-2,01/10/2026,31/10/2026,2.000.000\n"                           # 61 days overdue
                    "X9,PT Luar,INV-3,2025-01-01,,500000\n"                                       # due = date + terms: > 365
                    "X9,PT Luar,ADV,2026-12-01,,-300000\n")                                       # advance
        body = {'as_of': '2026-12-31', 'filename': 'ar.csv', 'data': b64.b64encode(csv_text.encode()).decode()}
        st, r = self.acc.req('POST', '/api/c/1/ecl/upload', body)
        self.assertEqual(st, 200, r)
        self.assertEqual(r['rows'], 4)
        self.assertEqual(r['matched_customers'], 1)
        st, d = self.acc.req('GET', '/api/c/1/ecl?as_of=2026-12-31')
        self.assertEqual(d['source'], 'UPLOAD')
        m = {x['key']: x['gross'] for x in d['matrix']}
        self.assertEqual((m['current'], m['d90'], m['over365']), (100000000, 200000000, 50000000))
        self.assertEqual(d['gross'], 350000000)
        self.assertEqual(d['advance'], 30000000)
        st, g = self.acc.req('GET', '/api/c/1/ecl?as_of=2026-12-31&source=gl')
        self.assertEqual(g['source'], 'GL')
        # a bad row rejects the whole file and keeps the earlier upload
        bad = "Tanggal Invoice,Sisa Piutang (Rp)\n2026-12-01,abc\n32/13/2026,100\n"
        st, e = self.acc.req('POST', '/api/c/1/ecl/upload', {'as_of': '2026-12-31', 'filename': 'bad.csv',
                                                            'data': b64.b64encode(bad.encode()).decode()})
        self.assertEqual(st, 400)
        self.assertEqual(len(e['details']), 2)
        st, d = self.acc.req('GET', '/api/c/1/ecl?as_of=2026-12-31')
        self.assertEqual(d['upload']['n'], 4)
        st, _ = self.acc.req('DELETE', '/api/c/1/ecl/upload', {'as_of': '2026-12-31'})
        self.assertEqual(st, 200)
        st, d = self.acc.req('GET', '/api/c/1/ecl?as_of=2026-12-31')
        self.assertEqual(d['source'], 'GL')
        self.assertIsNone(d['upload'])
        st, raw = self.acc.req('GET', '/api/c/1/ecl/upload-template', raw=True)
        self.assertTrue(raw.startswith(b'PK'))
        self.assertEqual(st, 200)

    def test_55_opening_balance_per_business_area_and_segment(self):
        # Upload Saldo Awal: the same account may appear on several rows with a different Business Area / Segment.
        import base64, importlib
        sys.path.insert(0, os.path.join(ROOT, 'server'))
        ex = importlib.import_module('exporters')
        brs = self.admin.req('GET', '/api/c/1/lookups')[1]['branches']
        b1, b2 = brs[0], brs[1]
        for b, ba, seg in ((b1, '1100', 'Rental'), (b2, '1200', 'Logistik')):
            self.assertEqual(self.admin.req('PUT', f"/api/c/1/branches/{b['id']}", {'business_area': ba, 'segment': seg})[0], 200)
        lk = self.admin.req('GET', '/api/c/1/accounts')[1]
        if lk.get('opening_locked'):
            self.skipTest('opening balances locked')
        accts = [a for a in lk['accounts'] if not a['is_header'] and (a['currency'] or 'IDR') == 'IDR' and a['normal_balance'] == 'D']
        a = accts[0]
        up = lambda rows_: self.admin.req('POST', '/api/c/1/opening/import', {'filename': 'ob.xlsx', 'data': base64.b64encode(
            ex.build_xlsx([{'name': 'S', 'columns': [{'label': h} for h in rows_[0]], 'rows': rows_[1:]}])).decode()})
        head = ['Chart of Account', 'Business Area', 'Segment', 'Saldo Awal (Rp)']
        st, r = up([head, [a['code'], '1100', 'rental', '1.000.000'], [a['code'], '1200', 'Logistik', 250000], [a['code'], '', '', 50000]])
        self.assertEqual(st, 200, r)
        self.assertEqual(r['errors'], [])
        x = r['rows'][0]
        self.assertEqual((len(r['rows']), x['opening_balance']), (1, 130000000))
        self.assertEqual([(y['business_area'], y['segment'], y['amount']) for y in x['areas']],
                         [('1100', 'Rental', 100000000), ('1200', 'Logistik', 25000000), ('', '', 5000000)])
        st, r2 = up([head, [a['code'], '1100', 'Rental', 1], [a['code'], '1100', 'Rental', 2], [a['code'], '9999', '', 3], [a['code'], '', 'Kuliner', 4]])
        self.assertEqual([e['row'] for e in r2['errors']], [3, 4, 5])                                   # twice, unknown BA, unknown segment
        old = a['opening_balance']
        try:
            body = {'opening_balance': '1300000', 'opening_source': 'EXCEL', 'opening_source_ref': 'ob.xlsx',
                    'opening_areas': [dict(y, amount=str(y['amount'] / 100)) for y in x['areas']]}
            self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{a['id']}", body)[0], 200)
            bad = dict(body, opening_balance='1')
            self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{a['id']}", bad)[0], 400)        # split must add up
            go = lk['accounts'] and self.admin.req('GET', '/api/c/1/lookups')[1]['company']['go_live_date']
            tb = lambda qs='': self.admin.req('GET', f'/api/c/1/trial-balance?from={go}&to={go}{qs}')[1]
            full = tb()
            row = next(y for y in full['accounts'] if y['id'] == a['id'])
            self.assertEqual(row['opening'], 130000000)
            ar = {(y['business_area'], y['segment']): y['opening'] for y in full['areas'][a['code']]}
            self.assertEqual(ar, {('1100', 'Rental'): 100000000, ('1200', 'Logistik'): 25000000, (None, None): 5000000})
            only = next(y for y in tb('&ba=1100')['accounts'] if y['id'] == a['id'])
            self.assertEqual(only['opening'], 100000000)                                                # BA filter: that BA's opening
            self.assertEqual(next(y for y in tb('&seg=Logistik')['accounts'] if y['id'] == a['id'])['opening'], 25000000)
            # a manual change of the total keeps the split and puts the difference on the row without BA / Segment
            self.assertEqual(self.admin.req('PUT', f"/api/c/1/accounts/{a['id']}", {'opening_balance': '1400000'})[0], 200)
            ar = {(y['business_area'], y['segment']): y['opening'] for y in tb()['areas'][a['code']]}
            self.assertEqual(ar[(None, None)], 15000000)
            self.assertEqual(sum(ar.values()), 140000000)
        finally:
            self.admin.req('PUT', f"/api/c/1/accounts/{a['id']}", {'opening_balance': str(old / 100), 'opening_areas': [
                {'business_area': '', 'segment': '', 'amount': str(old / 100)}]})
            for b in (b1, b2):
                self.admin.req('PUT', f"/api/c/1/branches/{b['id']}", {'business_area': '', 'segment': ''})
        st, r = self.admin.req('GET', '/api/c/1/opening/import-template', raw=True)
        self.assertEqual(st, 200)

    def test_56_trial_balance_upload_check(self):
        # Upload Trial Balance: Saldo Awal + Debit + Kredit (+ Saldo Akhir). Saldo Awal fills the opening; Debit / Kredit are
        # only checked (nothing booked); Mutasi = Debit - Kredit on the normal side; a Saldo Akhir that does not add up warns.
        import base64, importlib
        sys.path.insert(0, os.path.join(ROOT, 'server'))
        ex = importlib.import_module('exporters')
        st, tpl = self.admin.req('GET', '/api/c/1/opening/import-template', raw=True)
        self.assertEqual(ex.read_table('t.xlsx', tpl)[0][6:11], ['Saldo Awal (Rp)', 'Debit (Rp)', 'Kredit (Rp)', 'Mutasi (Rp)', 'Saldo Akhir (Rp)'])
        self.assertIn(b'<f>IF(D2=&quot;Kredit&quot;,I2-H2,H2-I2)</f>', __import__('zipfile').ZipFile(__import__('io').BytesIO(tpl)).read('xl/worksheets/sheet1.xml'))
        al = self.admin.req('GET', '/api/c/1/accounts')[1]['accounts']
        accts = [a for a in al if not a['is_header'] and (a['currency'] or 'IDR') == 'IDR']
        d = next(a for a in accts if a['normal_balance'] == 'D')
        c = next(a for a in accts if a['normal_balance'] == 'C')
        hdr = next(a for a in al if a['is_header'])
        n_jr = self.admin.req('GET', '/api/c/1/journals')[1]['total']
        up = lambda rows_: self.admin.req('POST', '/api/c/1/opening/import', {'filename': 'tb.xlsx', 'data': base64.b64encode(
            ex.build_xlsx([{'name': 'S', 'columns': [{'label': h} for h in rows_[0]], 'rows': rows_[1:]}])).decode()})
        st, r = up([['Chart of Account', 'Saldo Awal (Rp)', 'Debit (Rp)', 'Kredit (Rp)', 'Mutasi (Rp)', 'Saldo Akhir (Rp)'],
                    [hdr['code'], 999, 999, 0, '', 999],                                   # header row of a TB: not read
                    [d['code'], 1000, 300, 100, '', 1200],                                 # 1000 + 200 = 1200 ✓
                    [c['code'], 500, 100, 400, '', 700],                                   # 500 + (400-100) = 800 ≠ 700 → warning
                    [accts[2]['code'], '', 50, 0, '', '']])                                # no Saldo Awal: opening untouched, still checked
        self.assertEqual(st, 200, r)
        self.assertEqual((r['mode'], r['errors']), ('tb', []))
        self.assertEqual({x['code']: x['opening_balance'] for x in r['rows']}, {d['code']: 100000, c['code']: 50000})
        chk = {x['code']: x for x in r['check']}
        self.assertNotIn(hdr['code'], chk)
        self.assertEqual((chk[d['code']]['debit'], chk[d['code']]['credit'], chk[d['code']]['mutation'], chk[d['code']]['closing']),
                         (30000, 10000, 20000, 120000))
        self.assertEqual((chk[c['code']]['mutation'], chk[c['code']]['closing']), (30000, 70000))   # closing as in the file
        self.assertTrue(chk[c['code']]['closing_given'])
        sg2 = 1 if accts[2]['normal_balance'] == 'D' else -1
        self.assertEqual((chk[accts[2]['code']]['closing'], chk[accts[2]['code']]['closing_given']), (sg2 * 5000, False))
        self.assertEqual([w['row'] for w in r['warnings']], [4])
        self.assertIn('800', r['warnings'][0]['error'])
        self.assertEqual(self.admin.req('GET', '/api/c/1/journals')[1]['total'], n_jr)   # nothing booked
        st, r = up([['COA', 'Debit (Rp)', 'Kredit (Rp)'], [d['code'], 0, 1000]])         # no Saldo Awal column: opening as before
        self.assertEqual((r['mode'], r['rows'][0]['opening_balance'], r['check']), ('opening', -100000, []))

if __name__ == '__main__':
    unittest.main()

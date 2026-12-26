"""Report engine. Every figure is derived from `Book` (posted journal lines +
COA opening balances), so all statements reconcile to the General Ledger."""
import ast
import datetime as dt
import operator

from db import rows
from ledger import Book, BS_CATS, IS_CATS, signed, day_before, parse_date, month_end, get_setting, AccountingError

BS_SECTIONS = [('CA', 'Current Assets', 'Aset Lancar'), ('NCA', 'Non-Current Assets', 'Aset Tidak Lancar'),
               ('CL', 'Current Liabilities', 'Liabilitas Jangka Pendek'),
               ('NCL', 'Non-Current Liabilities', 'Liabilitas Jangka Panjang'),
               ('EQ', "Shareholders' Equity", 'Ekuitas')]
IS_SECTIONS = [('REV', 'Revenue', 'Pendapatan'), ('COGS', 'Cost of Goods Sold', 'Beban Pokok Pendapatan'),
               ('OPEX', 'Operating Expenses', 'Beban Usaha'), ('OI', 'Other Income', 'Pendapatan Lain-lain'),
               ('OE', 'Other Expenses', 'Beban Lain-lain'), ('TAX', 'Income Tax Expense', 'Beban Pajak Penghasilan')]
CAT_SECTION = {'REVENUE': 'REV', 'COGS': 'COGS', 'OPEX': 'OPEX', 'OTHER_INCOME': 'OI',
               'OTHER_EXPENSE': 'OE', 'TAX_EXPENSE': 'TAX'}
CREDIT_SECTIONS = {'REV', 'OI'}


def _fs_lines(conn):
    return {r['key']: r for r in rows(conn.execute("SELECT * FROM fs_lines ORDER BY sort"))}


def fy_start(date_str):
    return f"{date_str[:4]}-01-01"


def prior_year_same(date_str):
    d = parse_date(date_str)
    try:
        return d.replace(year=d.year - 1).isoformat()
    except ValueError:  # 29 Feb
        return d.replace(year=d.year - 1, day=28).isoformat()


# ------------------------------------------------------------------ IS core

def is_values(book, date_from, date_to):
    """Per-account P&L amounts in presentation sign (income +, expense +)."""
    net = book.net(date_from, date_to, exclude_closing=True)
    out = {}
    for code, a in book.accounts.items():
        if a['category'] in IS_CATS and not a['is_header']:
            v = net.get(code, 0)
            out[code] = -v if CAT_SECTION[a['category']] in CREDIT_SECTIONS else v
    return out


DA_FS_LINES = {'depreciation', 'depreciation_aset_hak_guna', 'penyusutan_peralatan_gudang'}
DA_WORDS = ('penyusutan', 'depresiasi', 'depreciation', 'amortisasi', 'amortization', 'amortisation')


def is_da(a):
    """Depreciation / amortisation expense account (added back for EBITDA)."""
    name = (a['name'] or '').lower()
    return (a['account_type'] == 'DEPRECIATION' or a['fs_line'] in DA_FS_LINES or any(w in name for w in DA_WORDS))


def summarize_is(book, vals):
    s = {k: 0 for k, _, _ in IS_SECTIONS}
    dep = 0
    for code, v in vals.items():
        a = book.accounts[code]
        s[CAT_SECTION[a['category']]] += v
        if is_da(a) and a['category'] in ('COGS', 'OPEX'):
            dep += v
    gp = s['REV'] - s['COGS']
    op = gp - s['OPEX']
    pbt = op + s['OI'] - s['OE']
    npat = pbt - s['TAX']
    return {'revenue': s['REV'], 'cogs': s['COGS'], 'gross_profit': gp, 'opex': s['OPEX'], 'operating_profit': op,
            'other_income': s['OI'], 'other_expense': s['OE'], 'pbt': pbt, 'tax_expense': s['TAX'],
            'net_profit': npat, 'depreciation': dep, 'ebitda': op + dep}


def profit(book, date_from, date_to):
    return summarize_is(book, is_values(book, date_from, date_to))['net_profit']


def budget_values(conn, book, date_from, date_to):
    f, t = parse_date(date_from), parse_date(date_to)
    ph = ','.join('?' * len(book.company_ids))
    out = {}
    for r in conn.execute(
            f"SELECT a.code, SUM(b.amount) amt FROM budgets b JOIN accounts a ON a.id=b.account_id "
            f"WHERE b.company_id IN ({ph}) AND (b.year*100+b.month) BETWEEN ? AND ? GROUP BY a.code",
            list(book.company_ids) + [f.year * 100 + f.month, t.year * 100 + t.month]):
        out[r['code']] = r['amt'] or 0
    return out


# ---------------------------------------------------------- statement shape

def _group(book, values, statement, sections, compare=None, extra=None):
    """Group account values into sections -> fs lines -> accounts."""
    fsl = _fs_lines(book.conn)
    compare = compare or {}
    extra = extra or {}
    out = []
    for skey, label, label_id in sections:
        lines = {}
        for code, a in book.accounts.items():
            if a['is_header'] or a['fs_statement'] != statement or a['fs_section'] != skey:
                continue
            v, c = values.get(code, 0), compare.get(code, 0)
            ex = {k: m.get(code, 0) for k, m in extra.items()}
            if not v and not c and not any(ex.values()):
                continue
            ln = lines.setdefault(a['fs_line'], {
                'key': a['fs_line'], 'label': fsl[a['fs_line']]['label_en'], 'label_id': fsl[a['fs_line']]['label'],
                'note_no': fsl[a['fs_line']]['note_no'], 'sort': fsl[a['fs_line']]['sort'],
                'amount': 0, 'compare': 0, 'accounts': [], **{k: 0 for k in extra}})
            ln['amount'] += v
            ln['compare'] += c
            for k in extra:
                ln[k] += ex[k]
            ln['accounts'].append({'code': code, 'name': a['name'], 'amount': v, 'compare': c, **ex})
        sec_lines = sorted(lines.values(), key=lambda x: x['sort'])
        out.append({'key': skey, 'label': label, 'label_id': label_id, 'lines': sec_lines,
                    'total': sum(l['amount'] for l in sec_lines), 'compare_total': sum(l['compare'] for l in sec_lines),
                    **{f'{k}_total': sum(l[k] for l in sec_lines) for k in extra}})
    return out


def bs_values(book, as_of):
    """BS presentation amounts (assets debit+, liabilities/equity credit+) with
    retained earnings split into prior-years and current-year profit."""
    cum = book.cumulative(as_of)
    vals = {}
    is_total = 0
    for code, a in book.accounts.items():
        if a['is_header']:
            continue
        v = cum.get(code, 0)
        if a['category'] in IS_CATS:
            is_total += v
        elif a['category'] == 'ASSET':
            vals[code] = v
        else:
            vals[code] = -v
    cy = profit(book, fy_start(as_of), as_of) if as_of >= book.go_live else 0
    re_total = -is_total  # cumulative P&L incl. closed years, credit+
    return vals, re_total - cy, cy


def balance_sheet(book, as_of, compare_to=None):
    if compare_to is None:
        compare_to = f"{int(as_of[:4]) - 1}-12-31"
    v, re_prior, cy = bs_values(book, as_of)
    cv, cre_prior, ccy = bs_values(book, compare_to)
    secs = _group(book, v, 'BS', BS_SECTIONS, cv)
    eq = next(s for s in secs if s['key'] == 'EQ')
    re_line = next((l for l in eq['lines'] if l['key'] == 'retained_earnings'), None)
    if re_line is None:
        re_line = {'key': 'retained_earnings', 'label': 'Retained Earnings', 'label_id': 'Saldo Laba',
                   'note_no': None, 'sort': 900, 'amount': 0, 'compare': 0, 'accounts': []}
        eq['lines'].append(re_line)
    re_line['amount'] += re_prior
    re_line['compare'] += cre_prior
    re_line['accounts'].append({'code': '', 'name': 'Accumulated P&L of prior years (unclosed)',
                                'amount': re_prior, 'compare': cre_prior, 'computed': True})
    eq['lines'].append({'key': 'current_profit', 'label': 'Current Year Profit', 'label_id': 'Laba Tahun Berjalan',
                        'note_no': None, 'sort': 999, 'amount': cy, 'compare': ccy, 'accounts': [], 'computed': True})
    eq['total'] = sum(l['amount'] for l in eq['lines'])
    eq['compare_total'] = sum(l['compare'] for l in eq['lines'])
    t = {s['key']: s for s in secs}
    ta, tl = t['CA']['total'] + t['NCA']['total'], t['CL']['total'] + t['NCL']['total']
    cta, ctl = t['CA']['compare_total'] + t['NCA']['compare_total'], t['CL']['compare_total'] + t['NCL']['compare_total']
    totals = {'assets': ta, 'liabilities': tl, 'equity': eq['total'], 'liabilities_equity': tl + eq['total'],
              'compare_assets': cta, 'compare_liabilities': ctl, 'compare_equity': eq['compare_total'],
              'compare_liabilities_equity': ctl + eq['compare_total']}
    return {'as_of': as_of, 'compare_to': compare_to, 'sections': secs, 'totals': totals,
            'balanced': ta == tl + eq['total'] and cta == ctl + eq['compare_total'],
            'difference': ta - tl - eq['total']}


# Presentation layout of the Balance Sheet: fixed lines in this order, shown even when zero.
BS_LAYOUT = {
    'CA': ('ASET LANCAR', 'Aset Lancar', [
        ('cash', 'Kas dan Setara Kas'), ('ar', 'Piutang Usaha'), ('piutang_lain_lain', 'Piutang Lain-lain'),
        ('pendapatan_yang_belum_ditagih', 'Pendapatan yang belum Ditagih'), ('inventory', 'Persediaan'),
        ('investasi_pada_surat_berharga', 'Investasi pada Surat Berharga'),
        ('prepaid', 'Biaya Dibayar Di Muka dan Uang Muka Lainnya'), ('prepaid_tax', 'Pajak Dibayar Di Muka')]),
    'NCA': ('ASET TIDAK LANCAR', 'Aset Tidak Lancar', [
        ('investasi_pada_entitas_asosiasi', 'Investasi pada Entitas Asosiasi'), ('goodwill', 'Goodwill'),
        ('deposito_berjangka_yang_dibatasi_penggun', 'Deposito Berjangka yang Dibatasi Penggunaanya'),
        ('estimasi_tagihan_pajak', 'Estimasi Tagihan Pajak'), ('deferred_tax_asset', 'Aset Pajak Tangguhan, neto'),
        ('fixed_assets', 'Aset Tetap, neto'), ('aset_hak_guna_neto', 'Aset Hak Guna, neto'),
        ('uang_muka_pembelian_aset_tetap', 'Uang Muka Pembelian Aset Tetap'),
        ('aset_tak_berwujud_neto', 'Aset tak berwujud, neto'), ('aset_tidak_lancar_lainnya', 'Aset Tidak Lancar Lainnya')]),
    'CL': ('LIABILITAS JANGKA PENDEK', 'Liabilitas Jangka Pendek', [
        ('pinjaman_jangka_pendek', 'Pinjaman Jangka Pendek'), ('ap', 'Utang Usaha'), ('other_cl', 'Utang Lain-lain'),
        ('utang_deviden', 'Utang Deviden'), ('pendapatan_diterima_di_muka', 'Pendapatan Diterima Di Muka'),
        ('liabilitas_sewa_jangka_pendek', 'Liabilitas Sewa - Jangka Pendek'), ('accrued', 'Biaya Masih Harus Dibayar'),
        ('tax_payable', 'Utang Pajak'), ('liabilitas_imbalan_kerja_jangka_pendek', 'Liabilitas Imbalan Kerja - Jangka Pendek'),
        ('utang_leasing_jangka_pendek', 'Utang Leasing - Jangka Pendek'), ('st_loan', 'Pinjaman Bank - Jangka Pendek')]),
    'NCL': ('LIABILITAS JANGKA PANJANG', 'Liabilitas Jangka Panjang', [
        ('lt_loan', 'Pinjaman Bank - Jangka Panjang'), ('utang_leasing_jangka_panjang', 'Utang Leasing - Jangka Panjang'),
        ('liabilitas_pajak_tangguhan_neto', 'Liabilitas Pajak Tangguhan, neto'),
        ('liabilitas_sewa_jangka_panjang', 'Liabilitas Sewa - Jangka Panjang'),
        ('employee_benefit', 'Liabilitas Imbalan Kerja - Jangka Panjang'), ('utang_obligasi', 'Utang Obligasi')]),
    'EQ': ('EKUITAS', 'Ekuitas', [
        ('share_capital', 'Modal saham'), ('apic', 'Tambahan Modal Disetor'),
        ('komponen_ekuitas_lainnya', 'Komponen Ekuitas Lainnya'),
        ('penghasilan_komprehensif_lainnya', 'Penghasilan Komprehensif Lainnya'), ('retained_earnings', 'Saldo Laba'),
        ('equity_parent', 'Ekuitas yang dapat didistribusikan kepada pemilik Entitas Induk'),
        ('kepentingan_non_pengendali', 'Kepentingan non-pengendali')]),
}
# Mapping lines that are not in the layout are presented inside the nearest layout line.
BS_ROLLUP = {
    'perlengkapan_gudang': 'inventory', 'peralatan_gudang': 'fixed_assets', 'penyusutan_peralatan_gudang': 'fixed_assets',
    'provisi_neto': 'accrued', 'saham_treasuri': 'komponen_ekuitas_lainnya',
    'pengukuran_kembali_atas_imbalan_kerja_ka': 'penghasilan_komprehensif_lainnya',
    'pajak_penghasilan_terkait_pos_yang_tidak': 'penghasilan_komprehensif_lainnya',
    'penyesuaian_lainnya_atas_pendapatan_komp': 'penghasilan_komprehensif_lainnya',
    'current_profit': 'retained_earnings',
}


def bs_layout(bs, conn):
    """Re-shape balance_sheet() output into the fixed presentation layout (BS_LAYOUT). Totals are unchanged:
    lines are only regrouped. Lines outside the layout and BS_ROLLUP stay as their own line at the section end."""
    fsl = _fs_lines(conn)
    for sec in bs['sections']:
        title, title_case, layout = BS_LAYOUT[sec['key']]
        lines = {k: {'key': k, 'label': lbl, 'label_id': lbl, 'note_no': (fsl.get(k) or {}).get('note_no'),
                     'amount': 0, 'compare': 0, 'accounts': []} for k, lbl in layout if k != 'equity_parent'}
        extra = []
        for l in sec['lines']:
            tgt = lines.get(BS_ROLLUP.get(l['key'], l['key']))
            if tgt is None:
                extra.append(l)
                continue
            tgt['amount'] += l['amount']
            tgt['compare'] += l['compare']
            if l['key'] != tgt['key'] and not l['accounts']:  # computed line, e.g. current-year profit
                tgt['accounts'].append({'code': '', 'name': 'Laba (rugi) tahun berjalan' if l['key'] == 'current_profit'
                                        else l.get('label_id') or l['label'], 'amount': l['amount'],
                                        'compare': l['compare'], 'computed': True})
            else:
                tgt['accounts'].extend(l['accounts'])
        out = []
        for k, lbl in layout:
            if k == 'equity_parent':
                out.extend(extra)
                extra = []
                out.append({'key': k, 'label': lbl, 'label_id': lbl, 'note_no': None, 'subtotal': True, 'accounts': [],
                            'amount': sum(x['amount'] for x in out if not x.get('subtotal')),
                            'compare': sum(x['compare'] for x in out if not x.get('subtotal'))})
            else:
                out.append(lines[k])
        out.extend(extra)
        sec['lines'] = out
        sec['label'], sec['label_id'] = title, title_case
    return bs


def bs_reconcile(book, bs):
    """Check the Balance Sheet against the Trial Balance (ending balance after adjustments) at both dates.

    rows: Total Aset / Liabilitas / Ekuitas per BS vs per TB (by account category; equity includes the P&L).
    missing: accounts with a balance in the TB that do not appear in any BS line (header with a balance,
    no Financial Statement Mapping, or mapped to an Income Statement line)."""
    shown = {a['code'] for s in bs['sections'] for l in s['lines'] for a in l['accounts'] if a.get('code')}
    t = bs['totals']
    rows_, missing = [], {}
    for which, date, pre in (('current', bs['as_of'], ''), ('compare', bs['compare_to'], 'compare_')):
        cum = book.cumulative(date)
        tb = {'assets': 0, 'liabilities': 0, 'equity': 0}
        for code, a in book.accounts.items():
            v = cum.get(code, 0)
            if not v:
                continue
            if a['category'] == 'ASSET':
                tb['assets'] += v
            elif a['category'] == 'LIABILITY':
                tb['liabilities'] -= v
            else:
                tb['equity'] -= v
            if a['category'] in BS_CATS and code in shown:
                continue
            if a['is_header']:
                reason = 'Akun header punya saldo sendiri (saldo harus di sub akun)'
            elif a['category'] in IS_CATS:
                continue  # postable P&L accounts reach the BS through Saldo Laba
            elif not a['fs_line']:
                reason = 'Belum ada Financial Statement Mapping'
            elif a['fs_statement'] != 'BS':
                reason = 'Financial Statement Mapping ke baris Laba Rugi, bukan Neraca'
            else:
                reason = 'Tidak tampil di Balance Sheet'
            m = missing.setdefault(code, {'code': code, 'name': a['name'], 'reason': reason, 'amount': 0, 'compare': 0})
            m['amount' if which == 'current' else 'compare'] = v if a['category'] == 'ASSET' else -v
        for key, label in (('assets', 'Total Aset'), ('liabilities', 'Total Liabilitas'), ('equity', 'Total Ekuitas')):
            r = next((x for x in rows_ if x['key'] == key), None)
            if r is None:
                r = {'key': key, 'label': label}
                rows_.append(r)
            r[f'{pre}bs'], r[f'{pre}tb'] = t[f'{pre}{key}'], tb[key]
            r[f'{pre}diff'] = t[f'{pre}{key}'] - tb[key]
    ok = not missing and all(r['diff'] == 0 and r['compare_diff'] == 0 for r in rows_)
    return {'ok': ok, 'rows': rows_, 'missing': list(missing.values())}


# Presentation layout of the Profit & Loss statement (PSAK 118: operating / investing / financing / income tax
# categories with the required subtotals). ('h', label) = category heading, ('l', key, label) = line,
# ('s', key, label, [line keys]) = subtotal of those lines (amounts are signed: income +, expense -).
IS_LAYOUT = [
    ('h', 'KATEGORI OPERASI'),
    ('l', 'rev', 'PENDAPATAN'),
    ('l', 'cogs', 'BEBAN POKOK PENDAPATAN'),
    ('s', 'gross_profit', 'LABA (RUGI) BRUTO', ['rev', 'cogs']),
    ('l', 'selling', 'Beban Penjualan'),
    ('l', 'gna', 'Beban Umum dan Administrasi'),
    ('l', 'other_op', 'Pendapatan (Beban) Operasi Lainnya'),
    ('l', 'disposal', 'Laba (Rugi) Pelepasan Aset Tetap'),
    ('s', 'operating_profit', 'LABA (RUGI) OPERASI', ['rev', 'cogs', 'selling', 'gna', 'other_op', 'disposal']),
    ('h', 'KATEGORI INVESTASI'),
    ('l', 'associates', 'Bagian Laba (Rugi) dari entitas asosiasi'),
    ('l', 'fin_income', 'Pendapatan Keuangan, neto'),
    ('s', 'pbfit', 'LABA (RUGI) SEBELUM PENDANAAN DAN PAJAK PENGHASILAN',
     ['rev', 'cogs', 'selling', 'gna', 'other_op', 'disposal', 'associates', 'fin_income']),
    ('h', 'KATEGORI PENDANAAN'),
    ('l', 'fin_cost', 'Beban Keuangan'),
    ('s', 'pbt', 'LABA (RUGI) SEBELUM BEBAN PAJAK',
     ['rev', 'cogs', 'selling', 'gna', 'other_op', 'disposal', 'associates', 'fin_income', 'fin_cost']),
    ('h', 'KATEGORI PAJAK PENGHASILAN'),
    ('l', 'tax', 'BEBAN PAJAK'),
    ('s', 'profit', 'LABA (RUGI) TAHUN BERJALAN',
     ['rev', 'cogs', 'selling', 'gna', 'other_op', 'disposal', 'associates', 'fin_income', 'fin_cost', 'tax']),
    ('h', 'PENGHASILAN KOMPREHENSIF LAIN'),
    ('l', 'oci', 'Penghasilan (kerugian) komprehensif lain, setelah pajak'),
    ('s', 'total_ci', 'TOTAL PENGHASILAN KOMPREHENSIF TAHUN BERJALAN',
     ['rev', 'cogs', 'selling', 'gna', 'other_op', 'disposal', 'associates', 'fin_income', 'fin_cost', 'tax', 'oci']),
    ('l', 'nci', 'Minority Interest (Kepentingan Non-Pengendali)'),
    ('s', 'total_ci_after_nci', 'TOTAL PENGHASILAN KOMPREHENSIF TAHUN BERJALAN SETELAH MINORITY INTEREST',
     ['rev', 'cogs', 'selling', 'gna', 'other_op', 'disposal', 'associates', 'fin_income', 'fin_cost', 'tax', 'oci', 'nci']),
]
# COA header names (any ancestor of the account, nearest first) that place an account on a layout line
IS_HEADER_LINE = {
    'pendapatan': 'rev', 'beban pokok pendapatan': 'cogs', 'beban penjualan': 'selling',
    'beban umum dan administrasi': 'gna', 'pendapatan (beban) operasi lainnya': 'other_op',
    'laba (rugi) pelepasan aset tetap': 'disposal', 'bagian laba (rugi) dari entitas asosiasi': 'associates',
    'pendapatan keuangan, neto': 'fin_income', 'beban keuangan': 'fin_cost', 'beban pajak penghasilan': 'tax',
    'beban pajak': 'tax', 'penghasilan (kerugian) komprehensif lain, setelah pajak': 'oci',
    'penghasilan komprehensif lain': 'oci', 'minority interest': 'nci', 'kepentingan non-pengendali': 'nci',
    'beban usaha': 'gna', 'pendapatan lain-lain': 'other_op', 'beban lain-lain': 'other_op',
}
# without such a header: by Financial Statement Mapping, then by account category
IS_FSLINE_LINE = {
    'opex_selling': 'selling', 'finance_income_neto': 'fin_income', 'gain_on_disposal_of_fixed_assets': 'disposal',
    'equity_in_net_earning_or_loss_of_subsidi': 'associates', 'interest_expense': 'fin_cost', 'minority_interest': 'nci',
    'income_tax': 'tax', 'tangguhan': 'tax',
}
OPERATING_LINES = {'rev', 'cogs', 'selling', 'gna', 'other_op', 'disposal'}
IS_CAT_LINE = {'REVENUE': 'rev', 'COGS': 'cogs', 'OPEX': 'gna', 'OTHER_INCOME': 'other_op', 'OTHER_EXPENSE': 'other_op',
               'TAX_EXPENSE': 'tax'}


def is_line_of(book):
    """{account code: layout line key} for every P&L account of the book."""
    by_id = {a['id']: a for a in book.accounts.values()}
    out = {}
    for code, a in book.accounts.items():
        if a['category'] not in IS_CATS or a['is_header']:
            continue
        line, p, seen = None, by_id.get(a['parent_id']), set()
        while p is not None and p['id'] not in seen and line is None:
            seen.add(p['id'])
            line = IS_HEADER_LINE.get(' '.join((p['name'] or '').lower().split()))
            p = by_id.get(p['parent_id'])
        out[code] = line or IS_FSLINE_LINE.get(a['fs_line']) or IS_CAT_LINE[a['category']]
    return out


def is_layout(book, cols):
    """Rows of the P&L layout. cols: {column: {code: amount in presentation sign (income +, expense +)}}.
    Each row has 'values' {column: signed amount, income + / expense -}; lines also list their accounts."""
    where = is_line_of(book)
    signed = {c: {code: (v if CAT_SECTION[book.accounts[code]['category']] in CREDIT_SECTIONS else -v)
                  for code, v in vals.items() if code in where} for c, vals in cols.items()}
    lines = {}
    for item in IS_LAYOUT:
        if item[0] == 'l':
            lines[item[1]] = {'kind': 'line', 'key': item[1], 'label': item[2], 'values': {c: 0 for c in cols}, 'accounts': []}
    for code in sorted(where):
        vals = {c: signed[c].get(code, 0) for c in cols}
        if not any(vals.values()):
            continue
        ln = lines[where[code]]
        for c in cols:
            ln['values'][c] += vals[c]
        ln['accounts'].append({'code': code, 'name': book.accounts[code]['name'], 'values': vals})
    out = []
    for item in IS_LAYOUT:
        if item[0] == 'h':
            out.append({'kind': 'heading', 'label': item[1]})
        elif item[0] == 'l':
            out.append(lines[item[1]])
        else:
            out.append({'kind': 'subtotal', 'key': item[1], 'label': item[2], 'accounts': [],
                        'values': {c: sum(lines[k]['values'][c] for k in item[3]) for c in cols}})
    # performance measures: EBIT = profit before financing and income taxes (PSAK 118 subtotal);
    # EBITDA = EBIT + depreciation & amortisation charged in the operating category
    ebit = next(r for r in out if r.get('key') == 'pbfit')['values']
    da = {'kind': 'line', 'key': 'da', 'label': 'Penyusutan dan Amortisasi', 'values': {c: 0 for c in cols}, 'accounts': []}
    for code in sorted(where):
        a = book.accounts[code]
        if where[code] not in OPERATING_LINES or not is_da(a):
            continue
        vals = {c: -signed[c].get(code, 0) for c in cols}
        if not any(vals.values()):
            continue
        for c in cols:
            da['values'][c] += vals[c]
        da['accounts'].append({'code': code, 'name': a['name'], 'values': vals})
    out += [{'kind': 'heading', 'label': 'UKURAN KINERJA (EBIT & EBITDA)'},
            {'kind': 'subtotal', 'key': 'ebit', 'label': 'EBIT (Laba Sebelum Pendanaan dan Pajak Penghasilan)',
             'accounts': [], 'values': dict(ebit)}, da,
            {'kind': 'subtotal', 'key': 'ebitda', 'label': 'EBITDA (EBIT + Penyusutan dan Amortisasi)', 'accounts': [],
             'values': {c: ebit[c] + da['values'][c] for c in cols}}]
    return out


def income_statement(conn, book, date_from, date_to, cmp_from=None, cmp_to=None):
    cmp_from = cmp_from or prior_year_same(date_from)
    cmp_to = cmp_to or prior_year_same(date_to)
    cur, prv = is_values(book, date_from, date_to), is_values(book, cmp_from, cmp_to)
    bud = budget_values(conn, book, date_from, date_to)
    secs = _group(book, cur, 'IS', IS_SECTIONS, prv, {'budget': bud})
    s_cur, s_prv = summarize_is(book, cur), summarize_is(book, prv)
    s_bud = summarize_is(book, {k: v for k, v in bud.items() if k in book.accounts and
                                book.accounts[k]['category'] in IS_CATS})
    rev = s_cur['revenue'] or 1
    ratios = {'gross_margin': s_cur['gross_profit'] / rev * 100, 'cogs_ratio': s_cur['cogs'] / rev * 100,
              'opex_ratio': s_cur['opex'] / rev * 100, 'operating_margin': s_cur['operating_profit'] / rev * 100,
              'net_margin': s_cur['net_profit'] / rev * 100} if s_cur['revenue'] else {}
    layout = is_layout(book, {'amount': cur, 'compare': prv, 'budget': bud})
    last = next(r for r in layout if r.get('key') == 'total_ci_after_nci')['values']
    return {'from': date_from, 'to': date_to, 'compare_from': cmp_from, 'compare_to': cmp_to, 'sections': secs,
            'summary': s_cur, 'compare_summary': s_prv, 'budget_summary': s_bud, 'ratios': ratios, 'layout': layout,
            # the last line of the layout is the profit that goes to equity (Saldo Laba): must equal net profit
            'layout_ok': last['amount'] == s_cur['net_profit'] and last['compare'] == s_prv['net_profit']}


def income_statement_monthly(book, year):
    m = book.monthly(year, exclude_closing=True)
    fsl = _fs_lines(book.conn)
    per_month = []
    for i in range(12):
        vals = {}
        for code, a in book.accounts.items():
            if a['category'] in IS_CATS and not a['is_header']:
                v = m.get(code, [0] * 12)[i]
                vals[code] = -v if CAT_SECTION[a['category']] in CREDIT_SECTIONS else v
        per_month.append(vals)
    sections = []
    for skey, label, label_id in IS_SECTIONS:
        lines = {}
        for code, a in book.accounts.items():
            if a['is_header'] or a['fs_section'] != skey or a['category'] not in IS_CATS:
                continue
            arr = [per_month[i].get(code, 0) for i in range(12)]
            if not any(arr):
                continue
            ln = lines.setdefault(a['fs_line'], {'key': a['fs_line'], 'label': fsl[a['fs_line']]['label_en'],
                                                 'sort': fsl[a['fs_line']]['sort'], 'months': [0] * 12, 'accounts': []})
            ln['months'] = [x + y for x, y in zip(ln['months'], arr)]
            ln['accounts'].append({'code': code, 'name': a['name'], 'months': arr})
        sl = sorted(lines.values(), key=lambda x: x['sort'])
        sections.append({'key': skey, 'label': label, 'label_id': label_id, 'lines': sl,
                         'months': [sum(l['months'][i] for l in sl) for i in range(12)]})
    summaries = [summarize_is(book, per_month[i]) for i in range(12)]
    layout = is_layout(book, {i: per_month[i] for i in range(12)})
    for r in layout:
        if 'values' in r:
            v = r.pop('values')
            r['months'] = [v[i] for i in range(12)]
            for a in r.get('accounts', []):
                av = a.pop('values')
                a['months'] = [av[i] for i in range(12)]
    return {'year': year, 'sections': sections, 'summaries': summaries, 'layout': layout}


# ------------------------------------------------------------- cash flow

CF_GROUPS = {'OPERATING': 'Operating Activities', 'INVESTING': 'Investing Activities',
             'FINANCING': 'Financing Activities'}


def _cf_bucket(a):
    if a['cf_line'] == 'CASH':
        return 'CASH'
    if a['cf_line'] in ('INVESTING', 'FINANCING', 'NONCASH'):
        return a['cf_line']
    return 'OPERATING'


def cash_flow(book, date_from, date_to):
    fsl = _fs_lines(book.conn)
    np_ = profit(book, date_from, date_to)
    delta = book.net(date_from, date_to, exclude_closing=True)
    items = {'NONCASH': {}, 'OPERATING': {}, 'INVESTING': {}, 'FINANCING': {}}
    for code, a in book.accounts.items():
        if a['is_header'] or a['category'] not in BS_CATS:
            continue
        b = _cf_bucket(a)
        if b == 'CASH':
            continue
        v = -delta.get(code, 0)
        if not v:
            continue
        key = a['fs_line'] or code
        label = fsl[a['fs_line']]['label_en'] if a['fs_line'] else a['name']
        if b == 'NONCASH':
            label = 'Depreciation & amortization' if a['account_type'] == 'ACCUM_DEPRECIATION' else label
        elif b == 'OPERATING':
            label = f"{'(Increase)/decrease' if a['category'] == 'ASSET' else 'Increase/(decrease)'} in {label.lower()}"
        elif b == 'INVESTING':
            label = {'fixed_assets': 'Acquisition of property & equipment'}.get(key, f"Movement in {label.lower()}")
        elif b == 'FINANCING':
            if a['account_type'] == 'RETAINED_EARNINGS':
                label, key = 'Dividends / appropriations', 'dividends'
            elif a['account_type'] in ('SHARE_CAPITAL', 'APIC'):
                label, key = 'Proceeds from share capital', 'capital'
            else:
                label = f"Net proceeds/(repayment) of {label.lower()}"
        it = items[b].setdefault(key, {'key': key, 'label': label, 'amount': 0, 'accounts': []})
        it['amount'] += v
        it['accounts'].append({'code': code, 'name': a['name'], 'amount': v})
    op_items = [{'key': 'net_profit', 'label': 'Net profit for the period', 'amount': np_, 'accounts': []}]
    op_items += list(items['NONCASH'].values()) + list(items['OPERATING'].values())
    # unrealised FX on cash is in profit but is not a cash flow: take it out of
    # operating activities and show it below as the effect of exchange rates (PSAK 2)
    rv = book.sums(date_from, date_to, exclude_closing=True, only_types=('RV',))
    fx_cash = sum(d - c for code, (d, c) in rv.items()
                  if code in book.accounts and not book.accounts[code]['is_header'] and book.accounts[code]['cf_line'] == 'CASH')
    if fx_cash:
        op_items.insert(1, {'key': 'unrealised_fx_cash', 'label': 'Unrealised foreign exchange (gain)/loss on cash',
                            'amount': -fx_cash, 'accounts': [{'code': c, 'name': book.accounts[c]['name'], 'amount': -(d - cr)}
                                                             for c, (d, cr) in rv.items() if c in book.accounts
                                                             and book.accounts[c]['cf_line'] == 'CASH' and d - cr]})
    sections = [
        {'key': 'OPERATING', 'label': CF_GROUPS['OPERATING'], 'items': op_items},
        {'key': 'INVESTING', 'label': CF_GROUPS['INVESTING'], 'items': list(items['INVESTING'].values())},
        {'key': 'FINANCING', 'label': CF_GROUPS['FINANCING'], 'items': list(items['FINANCING'].values())},
    ]
    for s in sections:
        s['total'] = sum(i['amount'] for i in s['items'])
    net_change = sum(s['total'] for s in sections)
    cash_codes = [c for c, a in book.accounts.items() if not a['is_header'] and a['cf_line'] == 'CASH']
    begin_cum = book.cumulative(day_before(date_from)) if date_from > book.go_live else \
        {c: book.opening(c) for c in book.accounts}
    end_cum = book.cumulative(date_to)
    beginning = sum(begin_cum.get(c, 0) for c in cash_codes)
    ending_bs = sum(end_cum.get(c, 0) for c in cash_codes)
    return {'from': date_from, 'to': date_to, 'sections': sections, 'net_change': net_change, 'fx_effect': fx_cash,
            'beginning_cash': beginning, 'ending_cash': beginning + net_change + fx_cash, 'ending_cash_bs': ending_bs,
            'reconciled': beginning + net_change + fx_cash == ending_bs,
            'cash_accounts': [{'code': c, 'name': book.accounts[c]['name'], 'beginning': begin_cum.get(c, 0),
                               'ending': end_cum.get(c, 0)} for c in cash_codes]}


def cash_flow_monthly(book, year):
    m = book.monthly(year, exclude_closing=True)
    out = {'operating': [0] * 12, 'investing': [0] * 12, 'financing': [0] * 12}
    for code, a in book.accounts.items():
        if a['is_header']:
            continue
        arr = m.get(code)
        if not arr:
            continue
        if a['category'] in IS_CATS:
            for i in range(12):
                out['operating'][i] += -arr[i]
            continue
        b = _cf_bucket(a)
        if b == 'CASH':
            continue
        tgt = 'operating' if b in ('OPERATING', 'NONCASH') else b.lower()
        for i in range(12):
            out[tgt][i] += -arr[i]
    return out


# ------------------------------------------------- changes in equity

def equity_changes(book, date_from, date_to):
    begin_date = day_before(date_from)

    def components(as_of):
        if as_of < book.go_live:
            cum = {c: book.opening(c) for c in book.accounts}
        else:
            cum = book.cumulative(as_of)
        comp = {'capital': 0, 'apic': 0, 'other': 0, 'retained': 0}
        for code, a in book.accounts.items():
            if a['is_header']:
                continue
            v = -cum.get(code, 0)
            if a['category'] in IS_CATS:
                comp['retained'] += v
            elif a['category'] == 'EQUITY':
                t = a['account_type']
                if t == 'SHARE_CAPITAL':
                    comp['capital'] += v
                elif t == 'APIC':
                    comp['apic'] += v
                elif t == 'RETAINED_EARNINGS':
                    comp['retained'] += v
                else:
                    comp['other'] += v
        return comp

    b, e = components(begin_date), components(date_to)
    np_ = profit(book, date_from, date_to)
    s = book.sums(date_from, date_to, exclude_closing=True)
    dividends, add_cap = 0, {'capital': 0, 'apic': 0}
    for code, a in book.accounts.items():
        if a['is_header'] or a['category'] != 'EQUITY':
            continue
        d, c = s.get(code, (0, 0))
        if a['account_type'] == 'RETAINED_EARNINGS':
            dividends += d
        elif a['account_type'] == 'SHARE_CAPITAL':
            add_cap['capital'] += c - d
        elif a['account_type'] == 'APIC':
            add_cap['apic'] += c - d
    cols = ['capital', 'apic', 'other', 'retained']
    rows_ = [
        {'key': 'beginning', 'label': 'Beginning equity', **b},
        {'key': 'net_profit', 'label': 'Net profit for the period', 'capital': 0, 'apic': 0, 'other': 0, 'retained': np_},
        {'key': 'dividend', 'label': 'Dividends declared', 'capital': 0, 'apic': 0, 'other': 0, 'retained': -dividends},
        {'key': 'capital', 'label': 'Additional paid-in capital', 'capital': add_cap['capital'], 'apic': add_cap['apic'],
         'other': 0, 'retained': 0},
    ]
    other = {c: e[c] - b[c] - sum(r[c] for r in rows_[1:]) for c in cols}
    rows_.append({'key': 'other', 'label': 'Other equity movements', **other})
    rows_.append({'key': 'ending', 'label': 'Ending equity', **e})
    for r in rows_:
        r['total'] = sum(r[c] for c in cols)
    bs = balance_sheet(book, date_to)
    return {'from': date_from, 'to': date_to, 'columns': [
        {'key': 'capital', 'label': 'Share Capital'}, {'key': 'apic', 'label': 'Additional Paid-in Capital'},
        {'key': 'other', 'label': 'Other Equity'}, {'key': 'retained', 'label': 'Retained Earnings'}],
        'rows': rows_, 'ties_to_bs': rows_[-1]['total'] == bs['totals']['equity']}


# ----------------------------------------------------- ratios / analysis

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def safe_eval(expr, variables):
    """Evaluate an arithmetic formula over named variables. Only + - * / ( )
    numbers and variable names are allowed."""
    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise AccountingError(f"Unknown variable '{node.id}' in formula.")
            return float(variables[node.id])
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            l, r = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Div) and r == 0:
                return None
            if l is None or r is None:
                return None
            return _OPS[type(node.op)](l, r)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            v = ev(node.operand)
            return None if v is None else _OPS[type(node.op)](v)
        raise AccountingError("Formula may only contain numbers, variables, + - * / and parentheses.")
    if len(expr) > 300:
        raise AccountingError("Formula too long.")
    try:
        tree = ast.parse(expr, mode='eval')
    except SyntaxError:
        raise AccountingError("Formula syntax error.")
    return ev(tree)


def ratio_variables(book, as_of):
    start = fy_start(as_of)
    s = summarize_is(book, is_values(book, start, as_of))
    bs = balance_sheet(book, as_of)
    sec = {x['key']: x for x in bs['sections']}
    line = {}
    for x in bs['sections']:
        for l in x['lines']:
            line[l['key']] = l
    months = parse_date(as_of).month
    v = {k: s[k] / 100 for k in s}
    v.update({
        'current_assets': sec['CA']['total'] / 100, 'non_current_assets': sec['NCA']['total'] / 100,
        'total_assets': bs['totals']['assets'] / 100, 'current_liabilities': sec['CL']['total'] / 100,
        'non_current_liabilities': sec['NCL']['total'] / 100, 'total_liabilities': bs['totals']['liabilities'] / 100,
        'total_equity': bs['totals']['equity'] / 100,
        'cash': line.get('cash', {}).get('amount', 0) / 100,
        'receivables': (line.get('ar', {}).get('amount', 0) + line.get('ar_related', {}).get('amount', 0)) / 100,
        'inventory': line.get('inventory', {}).get('amount', 0) / 100,
        'avg_total_assets': (bs['totals']['assets'] + bs['totals']['compare_assets']) / 200,
        'avg_equity': (bs['totals']['equity'] + bs['totals']['compare_equity']) / 200,
        'annual_factor': 12 / months, 'months': months,
    })
    return v


def ratios(conn, book, as_of):
    v = ratio_variables(book, as_of)
    prev = ratio_variables(book, prior_year_same(as_of)) if prior_year_same(as_of) >= book.go_live else None
    out = []
    for r in rows(conn.execute("SELECT * FROM ratio_config ORDER BY sort, id")):
        try:
            val = safe_eval(r['formula'], v)
            pval = safe_eval(r['formula'], prev) if prev else None
            err = None
        except AccountingError as e:
            val, pval, err = None, None, str(e)
        status = 'na'
        if val is not None:
            if r['direction'] == 'HIGHER':
                status = 'green' if val >= r['healthy'] else 'yellow' if val >= r['attention'] else 'red'
            else:
                status = 'green' if val <= r['healthy'] else 'yellow' if val <= r['attention'] else 'red'
        out.append({**r, 'value': val, 'previous': pval, 'status': status, 'error': err})
    return {'as_of': as_of, 'ratios': out, 'variables': v}


# --------------------------------------------------------------- dashboard

def dashboard(conn, book, year, m_from, m_to):
    d_from = f"{year}-{m_from:02d}-01"
    d_to = month_end(year, m_to).isoformat()
    p_from, p_to = prior_year_same(d_from), month_end(year - 1, m_to).isoformat()
    cur = summarize_is(book, is_values(book, d_from, d_to))
    prv = summarize_is(book, is_values(book, p_from, p_to))
    bs, bs_prev = balance_sheet(book, d_to, p_to), None
    cash_codes = [c for c, a in book.accounts.items() if not a['is_header'] and a['cf_line'] == 'CASH']

    def monthly_is(y):
        m = book.monthly(y, exclude_closing=True)
        res = []
        for i in range(12):
            vals = {}
            for code, a in book.accounts.items():
                if a['category'] in IS_CATS and not a['is_header']:
                    v = m.get(code, [0] * 12)[i]
                    vals[code] = -v if CAT_SECTION[a['category']] in CREDIT_SECTIONS else v
            res.append(summarize_is(book, vals))
        return res

    cy_m, py_m = monthly_is(year), monthly_is(year - 1)

    # month-end BS totals
    def month_end_totals(y):
        base_date = f"{y - 1}-12-31"
        base = book.cumulative(base_date) if base_date >= book.go_live else {c: book.opening(c) for c in book.accounts}
        mv = book.monthly(y, exclude_closing=False)
        running = dict(base)
        out = []
        for i in range(12):
            for code, arr in mv.items():
                running[code] = running.get(code, 0) + arr[i]
            ta = sum(v for c, v in running.items() if book.accounts.get(c, {}).get('category') == 'ASSET')
            tl = -sum(v for c, v in running.items() if book.accounts.get(c, {}).get('category') == 'LIABILITY')
            cash = sum(running.get(c, 0) for c in cash_codes)
            out.append({'assets': ta, 'liabilities': tl, 'equity': ta - tl, 'cash': cash})
        return out

    me = month_end_totals(year)
    bud = {}
    for r in conn.execute(
            f"SELECT b.month, a.category, SUM(b.amount) amt FROM budgets b JOIN accounts a ON a.id=b.account_id "
            f"WHERE b.company_id IN ({','.join('?' * len(book.company_ids))}) AND b.year=? GROUP BY b.month, a.category",
            list(book.company_ids) + [year]):
        bud.setdefault(r['month'], {})[r['category']] = r['amt'] or 0
    budget_rev, budget_np = [], []
    for i in range(1, 13):
        b = bud.get(i, {})
        rev = b.get('REVENUE', 0)
        npb = rev + b.get('OTHER_INCOME', 0) - b.get('COGS', 0) - b.get('OPEX', 0) - b.get('OTHER_EXPENSE', 0) - \
            b.get('TAX_EXPENSE', 0)
        budget_rev.append(rev)
        budget_np.append(npb)
    cf = cash_flow_monthly(book, year)

    # compositions in selected range
    vals = is_values(book, d_from, d_to)
    fsl = _fs_lines(conn)
    opex_by_line, asset_comp = {}, {}
    for code, v in vals.items():
        a = book.accounts[code]
        if a['category'] == 'OPEX':
            k = a['fs_line']
            opex_by_line.setdefault(k, {'key': k, 'label': fsl[k]['label_en'], 'amount': 0, 'codes': []})
            opex_by_line[k]['amount'] += v
            opex_by_line[k]['codes'].append(code)
    for sec in bs['sections']:
        if sec['key'] in ('CA', 'NCA'):
            for l in sec['lines']:
                asset_comp[l['key']] = {'key': l['key'], 'label': l['label'], 'amount': l['amount'],
                                        'codes': [x['code'] for x in l['accounts']]}
    # top expense accounts (drill-down)
    top_exp = sorted([{'code': c, 'name': book.accounts[c]['name'], 'amount': v,
                       'category': book.accounts[c]['category']} for c, v in vals.items()
                      if book.accounts[c]['category'] in ('OPEX', 'COGS') and v], key=lambda x: -x['amount'])[:8]
    t = bs['totals']
    line = {l['key']: l for s in bs['sections'] for l in s['lines']}
    cash_now = sum(book.cumulative(d_to).get(c, 0) for c in cash_codes)
    cash_prev = sum(book.cumulative(p_to).get(c, 0) for c in cash_codes) if p_to >= book.go_live else \
        sum(book.opening(c) for c in cash_codes)
    kpis = {
        'revenue': [cur['revenue'], prv['revenue']], 'gross_profit': [cur['gross_profit'], prv['gross_profit']],
        'ebitda': [cur['ebitda'], prv['ebitda']], 'operating_profit': [cur['operating_profit'], prv['operating_profit']],
        'net_profit': [cur['net_profit'], prv['net_profit']],
        'total_assets': [t['assets'], t['compare_assets']], 'total_liabilities': [t['liabilities'], t['compare_liabilities']],
        'total_equity': [t['equity'], t['compare_equity']], 'cash': [cash_now, cash_prev],
    }
    mom = None
    if m_to >= 1:
        cm = cy_m[m_to - 1]
        pm = cy_m[m_to - 2] if m_to > 1 else py_m[11]
        mom = {'month': m_to, 'current': cm, 'previous': pm}
    return {
        'year': year, 'from': d_from, 'to': d_to, 'compare_from': p_from, 'compare_to': p_to,
        'kpis': kpis, 'summary': cur, 'compare_summary': prv, 'mom': mom,
        'monthly': {
            'revenue': [x['revenue'] for x in cy_m], 'revenue_py': [x['revenue'] for x in py_m],
            'cogs': [x['cogs'] for x in cy_m], 'opex': [x['opex'] for x in cy_m],
            'expenses': [x['cogs'] + x['opex'] + x['other_expense'] + x['tax_expense'] for x in cy_m],
            'gross_profit': [x['gross_profit'] for x in cy_m], 'gross_profit_py': [x['gross_profit'] for x in py_m],
            'net_profit': [x['net_profit'] for x in cy_m], 'net_profit_py': [x['net_profit'] for x in py_m],
            'ebitda': [x['ebitda'] for x in cy_m],
            'budget_revenue': budget_rev, 'budget_net_profit': budget_np,
            'assets': [x['assets'] for x in me], 'liabilities': [x['liabilities'] for x in me],
            'equity': [x['equity'] for x in me], 'cash': [x['cash'] for x in me],
            'cf_operating': cf['operating'], 'cf_investing': cf['investing'], 'cf_financing': cf['financing'],
        },
        'composition': {'cogs': cur['cogs'], 'opex': cur['opex'], 'opex_lines': sorted(opex_by_line.values(), key=lambda x: -x['amount']),
                        'assets': sorted(asset_comp.values(), key=lambda x: -x['amount'])},
        'top_expenses': top_exp,
        'bs_lines': {k: {'label': l['label'], 'amount': l['amount']} for k, l in line.items()},
        'balanced': bs['balanced'],
    }


# ------------------------------------------------------------------- tax

def tax_summary(conn, book, company_id, year):
    m = book.monthly(year, exclude_closing=True)
    ph_sums = {}
    ppn = []
    for i in range(12):
        d_from = f"{year}-{i + 1:02d}-01"
        d_to = month_end(year, i + 1).isoformat()
        s = book.sums(d_from, d_to, exclude_closing=True)
        out_vat = sum(s.get(c, (0, 0))[1] for c, a in book.accounts.items() if a['account_type'] == 'VAT_OUT')
        in_vat = sum(s.get(c, (0, 0))[0] for c, a in book.accounts.items() if a['account_type'] == 'VAT_IN')
        wht = {}
        for c, a in book.accounts.items():
            if a['account_type'].startswith('WHT_'):
                wht[a['account_type']] = wht.get(a['account_type'], 0) + s.get(c, (0, 0))[1]
        ppn.append({'month': i + 1, 'output': out_vat, 'input': in_vat, 'net': out_vat - in_vat, 'withholding': wht})
    # fiscal reconciliation
    start, end = f"{year}-01-01", f"{year}-12-31"
    vals = is_values(book, start, end)
    s = summarize_is(book, vals)
    pos, neg, temp = [], [], []
    for code, v in vals.items():
        a = book.accounts[code]
        ft = a['fiscal_treatment']
        if not v:
            continue
        expense = CAT_SECTION[a['category']] not in CREDIT_SECTIONS
        item = {'code': code, 'name': a['name'], 'amount': v, 'treatment': ft}
        if ft == 'NON_DEDUCTIBLE' and expense:
            pos.append(item)
        elif ft in ('FINAL_TAXED', 'NON_TAXABLE') and not expense:
            neg.append(item)
        elif ft == 'TEMPORARY' and expense:
            temp.append(item)
    from assets import fiscal_comparison
    fa = fiscal_comparison(conn, company_id, year)
    if fa['applies'] and fa['difference']:
        temp.append({'code': 'FA-REG', 'name': 'Beda penyusutan komersial vs fiskal (register aset tetap)',
                     'amount': fa['difference'], 'treatment': 'TEMPORARY'})
    tax_exp_exclusion = s['tax_expense']  # tax expense itself is not deductible: start from PBT
    pbt = s['pbt']
    fiscal = pbt + sum(x['amount'] for x in pos) - sum(x['amount'] for x in neg) + sum(x['amount'] for x in temp)
    taxable = max(0, (fiscal // 100000) * 100000)  # rounded down to full thousand rupiah (minor units)
    scheme = get_setting(conn, company_id, 'pph_badan_scheme', 'PASAL_31E')
    rate = float(get_setting(conn, company_id, 'pph_badan_rate', '22'))
    gross = s['revenue'] + sum(x['amount'] for x in neg if False)
    calc = []
    if scheme == 'PP55_FINAL':
        tax = round(s['revenue'] * float(get_setting(conn, company_id, 'pp55_rate', '0.5')) / 100)
        calc.append({'label': f"PPh Final PP 55/2022 ({get_setting(conn, company_id, 'pp55_rate', '0.5')}% x gross revenue)",
                     'amount': tax})
    elif scheme == 'PASAL_31E' and s['revenue'] <= 50_000_000_000_00:
        facility_portion = min(taxable, round(taxable * 4_800_000_000_00 / s['revenue'])) if s['revenue'] else 0
        non_fac = taxable - facility_portion
        t1 = round(facility_portion * rate / 100 * 0.5)
        t2 = round(non_fac * rate / 100)
        tax = t1 + t2
        calc += [{'label': f"Facility portion (Pasal 31E): 50% x {rate:g}% x {facility_portion/100:,.0f}", 'amount': t1},
                 {'label': f"Non-facility portion: {rate:g}% x {non_fac/100:,.0f}", 'amount': t2}]
    else:
        tax = round(taxable * rate / 100)
        calc.append({'label': f"PPh Badan {rate:g}% x taxable income", 'amount': tax})
    credits = 0
    s_year = book.sums(start, end, exclude_closing=True)
    credit_items = []
    for c, a in book.accounts.items():
        if a['account_type'] == 'PREPAID_TAX':
            d = s_year.get(c, (0, 0))[0]
            if d:
                credit_items.append({'code': c, 'name': a['name'], 'amount': d})
                credits += d
    temp_cum = sum(x['amount'] for x in temp)
    return {
        'year': year, 'ppn': ppn, 'scheme': scheme, 'rate': rate,
        'fiscal': {'pbt': pbt, 'positive': pos, 'negative': neg, 'temporary': temp, 'fiscal_income': fiscal,
                   'taxable_income': taxable, 'calculation': calc, 'tax_due': tax, 'credits': credit_items,
                   'total_credits': credits, 'pph29': tax - credits, 'book_tax_expense': tax_exp_exclusion,
                   'deferred_tax_asset_movement': round(temp_cum * rate / 100)},
        'tax_codes': rows(conn.execute(
            "SELECT t.*, a.code account_code, a.name account_name FROM tax_codes t LEFT JOIN accounts a ON a.id=t.account_id "
            "WHERE t.company_id=? ORDER BY t.tax_type, t.code", (company_id,))),
    }


# ----------------------------------------------------------- consolidation

def consolidation(conn, group_ids, as_of):
    start = fy_start(as_of)
    entities = rows(conn.execute(f"SELECT id, code, name FROM companies WHERE id IN ({','.join('?' * len(group_ids))}) "
                                 "ORDER BY parent_id IS NOT NULL, id", group_ids))
    fsl = _fs_lines(conn)
    per = {}
    ic = {'ic_receivable': 0, 'ic_payable': 0, 'ic_revenue': 0, 'ic_expense': 0, 'investment': 0, 'sub_capital': 0}
    ic_lines = {}
    for e in entities:
        b = Book(conn, [e['id']])
        bs = balance_sheet(b, as_of)
        vals = is_values(b, start, as_of)
        lines = {}
        for s in bs['sections']:
            for l in s['lines']:
                lines[l['key']] = l['amount']
        for code, v in vals.items():
            k = b.accounts[code]['fs_line']
            lines[k] = lines.get(k, 0) + v
        per[e['id']] = lines
        bsv, _, _ = bs_values(b, as_of)
        for code, a in b.accounts.items():
            if a['is_header']:
                continue
            t = a['account_type']
            amt = bsv.get(code, 0) if a['category'] in BS_CATS else vals.get(code, 0)
            if t == 'IC_RECEIVABLE':
                ic['ic_receivable'] += amt; ic_lines['ic_receivable'] = a['fs_line']
            elif t == 'IC_PAYABLE':
                ic['ic_payable'] += amt; ic_lines['ic_payable'] = a['fs_line']
            elif t == 'IC_REVENUE':
                ic['ic_revenue'] += amt; ic_lines['ic_revenue'] = a['fs_line']
            elif t == 'IC_EXPENSE':
                ic['ic_expense'] += amt; ic_lines['ic_expense'] = a['fs_line']
            elif t == 'INVESTMENT_SUBSIDIARY':
                ic['investment'] += amt; ic_lines['investment'] = a['fs_line']
            elif t == 'SHARE_CAPITAL' and e['id'] != entities[0]['id']:
                ic['sub_capital'] += amt; ic_lines['sub_capital'] = a['fs_line']
    elim = {}
    entries = []

    def add(line, amt):
        if line:
            elim[line] = elim.get(line, 0) + amt
    bal = min(ic['ic_receivable'], ic['ic_payable'])
    if bal:
        add(ic_lines.get('ic_receivable'), -bal); add(ic_lines.get('ic_payable'), -bal)
        entries.append({'label': 'Eliminate intercompany receivable/payable', 'debit': 'Utang Pihak Berelasi',
                        'credit': 'Piutang Pihak Berelasi', 'amount': bal})
    trx = min(ic['ic_revenue'], ic['ic_expense'])
    if trx:
        add(ic_lines.get('ic_revenue'), -trx); add(ic_lines.get('ic_expense'), -trx)
        entries.append({'label': 'Eliminate intercompany revenue/expense', 'debit': 'Pendapatan Jasa Pihak Berelasi',
                        'credit': 'Beban Jasa Pihak Berelasi', 'amount': trx})
    inv = min(ic['investment'], ic['sub_capital'])
    if inv:
        add(ic_lines.get('investment'), -inv); add(ic_lines.get('sub_capital'), -inv)
        entries.append({'label': 'Eliminate investment in subsidiary against subsidiary share capital',
                        'debit': 'Modal Saham (Entitas Anak)', 'credit': 'Investasi pada Entitas Anak', 'amount': inv})
    # manual eliminations: posted EL journals at consolidation level (scope CONSOL) of this fiscal year up to as_of.
    # Presentation sign as in the worksheet: assets / expenses +debit, liabilities / equity / income +credit;
    # their P&L effect also goes to Current Year Profit so the consolidated balance sheet stays balanced.
    ph = ','.join('?' * len(group_ids))
    for j in rows(conn.execute(
            f"SELECT j.id, j.number, j.date, j.description, j.total FROM journals j WHERE j.company_id IN ({ph}) AND j.scope='CONSOL' "
            f"AND j.status='POSTED' AND j.date BETWEEN ? AND ? ORDER BY j.date, j.number", list(group_ids) + [start, as_of])):
        lines = rows(conn.execute("SELECT l.debit, l.credit, a.code, a.name, a.category, a.fs_line FROM journal_lines l "
                                  "JOIN accounts a ON a.id=l.account_id WHERE l.journal_id=? ORDER BY l.line_no", (j['id'],)))
        profit = 0
        for l in lines:
            n = l['debit'] - l['credit']
            if l['category'] in ('ASSET', 'COGS', 'OPEX', 'OTHER_EXPENSE', 'TAX_EXPENSE'):
                add(l['fs_line'], n)
            else:
                add(l['fs_line'], -n)
            if l['category'] in IS_CATS:
                profit -= n
        if profit:
            add('current_profit', profit)
        entries.append({'label': f"{j['number']} · {j['description']}", 'manual': True, 'journal_id': j['id'], 'date': j['date'],
                        'debit': ', '.join(f"{l['code']} {l['name']}" for l in lines if l['debit']),
                        'credit': ', '.join(f"{l['code']} {l['name']}" for l in lines if l['credit']), 'amount': j['total']})
    exceptions = []
    if ic['ic_receivable'] != ic['ic_payable']:
        exceptions.append(f"Intercompany balances do not reconcile: receivable {ic['ic_receivable']/100:,.0f} vs payable {ic['ic_payable']/100:,.0f}")
    if ic['ic_revenue'] != ic['ic_expense']:
        exceptions.append(f"Intercompany transactions do not reconcile: revenue {ic['ic_revenue']/100:,.0f} vs expense {ic['ic_expense']/100:,.0f}")
    # build worksheet
    keys = sorted({k for p in per.values() for k in p} | set(elim), key=lambda k: fsl[k]['sort'] if k in fsl else
                  (900 if k == 'retained_earnings' else 999))
    sheet = []
    for k in keys:
        stmt = fsl[k]['statement'] if k in fsl else 'BS'
        section = fsl[k]['section'] if k in fsl else 'EQ'
        label = fsl[k]['label_en'] if k in fsl else {'retained_earnings': 'Retained Earnings',
                                                     'current_profit': 'Current Year Profit'}.get(k, k)
        vals = [per[e['id']].get(k, 0) for e in entities]
        sheet.append({'key': k, 'statement': stmt, 'section': section, 'label': label, 'entities': vals,
                      'elimination': elim.get(k, 0), 'consolidated': sum(vals) + elim.get(k, 0)})
    # consolidated profit effect of IS eliminations is nil (rev & exp eliminated equally)
    def tot(section_keys, col):
        return sum(r[col] if col != 'entities' else 0 for r in sheet if r['statement'] == 'BS' and r['section'] in section_keys)
    ta = sum(r['consolidated'] for r in sheet if r['statement'] == 'BS' and r['section'] in ('CA', 'NCA'))
    tle = sum(r['consolidated'] for r in sheet if r['statement'] == 'BS' and r['section'] in ('CL', 'NCL', 'EQ'))
    return {'as_of': as_of, 'from': start, 'entities': entities, 'sheet': sheet, 'eliminations': entries,
            'exceptions': exceptions, 'total_assets': ta, 'total_liabilities_equity': tle, 'balanced': ta == tle}


# --------------------------------------------------------------- validation

def validation(conn, book, company_id, as_of):
    checks = []

    def add(key, label, ok, detail=''):
        checks.append({'key': key, 'label': label, 'ok': bool(ok), 'detail': detail})
    d, c = conn.execute("SELECT COALESCE(SUM(l.debit),0), COALESCE(SUM(l.credit),0) FROM journal_lines l JOIN journals j "
                        "ON j.id=l.journal_id WHERE j.company_id=? AND j.status='POSTED'", (company_id,)).fetchone()
    add('debit_credit', 'Total debit = total credit (all posted journals)', d == c, f"Debit {d/100:,.2f} / Credit {c/100:,.2f}")
    unbalanced = conn.execute(
        "SELECT j.number FROM journals j JOIN journal_lines l ON l.journal_id=j.id WHERE j.company_id=? AND j.status='POSTED' "
        "GROUP BY j.id HAVING SUM(l.debit)<>SUM(l.credit) LIMIT 5", (company_id,)).fetchall()
    add('journal_balance', 'Every posted journal is balanced', not unbalanced, ', '.join(r[0] for r in unbalanced))
    ob = sum(book.opening(cd) for cd in book.accounts)
    add('opening', 'COA opening balances are balanced', ob == 0, f"Net opening {ob/100:,.2f}")
    bs = balance_sheet(book, as_of)
    add('bs', 'Balance Sheet balances (Assets = Liabilities + Equity)', bs['balanced'],
        f"Assets {bs['totals']['assets']/100:,.2f} / L+E {bs['totals']['liabilities_equity']/100:,.2f}")
    rec = bs_reconcile(book, bs_layout(balance_sheet(book, as_of), conn))
    add('bs_tb', 'Balance Sheet agrees with the Trial Balance', rec['ok'],
        '; '.join([f"{r['label']} selisih {r['diff']/100:,.2f}" for r in rec['rows'] if r['diff']] +
                  [f"{m['code']} {m['name']}: {m['reason']}" for m in rec['missing'][:5]]))
    cy = profit(book, fy_start(as_of), as_of)
    cp = next(l for s in bs['sections'] if s['key'] == 'EQ' for l in s['lines'] if l['key'] == 'current_profit')
    add('ni_equity', 'Net income is linked to equity (current-year profit)', cp['amount'] == cy,
        f"IS net profit {cy/100:,.2f} = BS current profit {cp['amount']/100:,.2f}")
    cf = cash_flow(book, fy_start(as_of), as_of)
    add('cash', 'Cash Flow ending cash = Balance Sheet cash', cf['reconciled'],
        f"CF {cf['ending_cash']/100:,.2f} / BS {cf['ending_cash_bs']/100:,.2f}")
    tb_end = sum(book.cumulative(as_of).values())
    add('tb_gl', 'Trial Balance ties to General Ledger (net zero)', tb_end == 0, f"Net {tb_end/100:,.2f}")
    unmapped = [a['code'] for a in book.accounts.values() if not a['is_header'] and not a['fs_line']]
    add('mapping', 'Every postable account is mapped to a financial statement line', not unmapped, ', '.join(unmapped[:10]))
    sce = equity_changes(book, fy_start(as_of), as_of)
    add('sce', 'Statement of Changes in Equity ties to Balance Sheet', sce['ties_to_bs'])
    from subledger import aging
    from assets import reconciliation as fa_recon
    for kind, label in (('AR', 'Receivables subledger ties to AR control accounts'),
                        ('AP', 'Payables subledger ties to AP control accounts')):
        rc = aging(conn, company_id, kind, as_of)['reconciliation']
        if rc['gl_balance'] or rc['subledger']:
            add(f'sub_{kind.lower()}', label, rc['ok'],
                f"GL {rc['gl_balance']/100:,.2f} / subledger {rc['subledger']/100:,.2f}"
                + (f" · lines without partner {rc['unassigned_lines']/100:,.2f}" if rc['unassigned_lines'] else '')
                + (f" · opening not allocated {rc['unallocated_opening']/100:,.2f}" if rc['unallocated_opening'] else ''))
    fr = fa_recon(conn, company_id, as_of)
    if any(l['gl'] or l['register'] for l in fr['lines']):
        bad = [f"{l['code']} diff {l['difference']/100:,.2f}" for l in fr['lines'] if l['difference']]
        add('fa_register', 'Fixed asset register ties to the General Ledger', fr['ok'], ', '.join(bad[:4]))
    from inventory import reconciliation as inv_recon
    ir = inv_recon(conn, company_id, as_of)
    if ir['gl_balance'] or ir['subledger']:
        bad = [f"{r['code']} diff {r['difference']/100:,.2f}"
               + (f", lines without item {r['unassigned_lines']/100:,.2f}" if r['unassigned_lines'] else '')
               + (f", opening not allocated {r['unallocated_opening']/100:,.2f}" if r['unallocated_opening'] else '')
               for r in ir['accounts'] if not r['ok']]
        add('sub_inv', 'Inventory stock ledger ties to inventory accounts', ir['ok'], '; '.join(bad[:4]))
    from procurement import grni_report
    gr = grni_report(conn, company_id, as_of)
    if gr['gl_balance'] or gr['subledger']:
        add('grni', 'Goods received not invoiced ties to open PO receipts', gr['ok'],
            f"GL {gr['gl_balance']/100:,.2f} / receipts not invoiced {gr['subledger']/100:,.2f}")
    pend = conn.execute("SELECT COUNT(*) FROM journals WHERE company_id=? AND status='SUBMITTED'", (company_id,)).fetchone()[0]
    checks.append({'key': 'pending', 'label': 'Journals awaiting approval', 'ok': pend == 0, 'detail': str(pend), 'info': True})
    return {'as_of': as_of, 'checks': checks, 'all_ok': all(x['ok'] for x in checks if not x.get('info'))}

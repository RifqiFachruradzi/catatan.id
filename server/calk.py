"""Catatan atas Laporan Keuangan (Notes to the Financial Statements).
Tables are generated from the ledger; narratives are editable per company/year
and support placeholders such as {company}, {year}, {as_of}, {framework}."""
import json

from db import rows, one
from ledger import Book, parse_date
from reports import balance_sheet, income_statement, tax_summary, fy_start, prior_year_same, IS_CATS

NOTES = [
    (1, 'Informasi Umum', 'General Information'),
    (2, 'Dasar Penyusunan Laporan Keuangan', 'Basis of Preparation'),
    (3, 'Ikhtisar Kebijakan Akuntansi Signifikan', 'Significant Accounting Policies'),
    (4, 'Kas dan Setara Kas', 'Cash and Cash Equivalents'),
    (5, 'Piutang Usaha', 'Accounts Receivable'),
    (6, 'Persediaan', 'Inventories'),
    (7, 'Aset Tetap', 'Fixed Assets'),
    (8, 'Utang Usaha', 'Accounts Payable'),
    (9, 'Perpajakan', 'Taxes'),
    (10, 'Pendapatan', 'Revenue'),
    (11, 'Beban Pokok Pendapatan', 'Cost of Goods Sold'),
    (12, 'Beban Usaha', 'Operating Expenses'),
    (13, 'Saldo dan Transaksi dengan Pihak Berelasi', 'Related Party Transactions'),
    (14, 'Komitmen dan Kontinjensi', 'Commitments and Contingencies'),
    (15, 'Peristiwa Setelah Periode Pelaporan', 'Subsequent Events'),
]

DEFAULT_NARRATIVES = {
    1: ("{company} (\"Perusahaan\") adalah perseroan terbatas yang didirikan berdasarkan hukum Negara Republik "
        "Indonesia dan berkedudukan di {address}. Perusahaan bergerak di bidang {industry}. Perusahaan terdaftar "
        "sebagai Wajib Pajak dengan NPWP {npwp}.\n\nLaporan keuangan untuk periode yang berakhir pada {as_of} "
        "telah disetujui untuk diterbitkan oleh Direksi."),
    2: ("Laporan keuangan disusun sesuai dengan {framework} yang diterbitkan oleh Dewan Standar Akuntansi Keuangan "
        "Ikatan Akuntan Indonesia (DSAK IAI). Laporan keuangan disusun berdasarkan konsep akrual dan biaya historis, "
        "kecuali dinyatakan lain. Laporan arus kas disusun dengan metode tidak langsung (indirect method).\n\n"
        "Mata uang penyajian adalah Rupiah ({currency}), yang juga merupakan mata uang fungsional Perusahaan. "
        "Angka komparatif disajikan untuk periode yang sama tahun {prior_year}."),
    3: ("a. Kas dan setara kas — terdiri atas kas, bank, dan deposito berjangka dengan jatuh tempo tiga bulan atau "
        "kurang yang tidak dijaminkan.\n"
        "b. Piutang usaha — diakui sebesar nilai tagihan dikurangi cadangan kerugian penurunan nilai berdasarkan "
        "model kerugian kredit ekspektasian (PSAK 109).\n"
        "c. Persediaan — dinyatakan sebesar nilai yang lebih rendah antara biaya perolehan dan nilai realisasi neto; "
        "biaya ditentukan dengan metode rata-rata tertimbang (PSAK 202).\n"
        "d. Aset tetap — dicatat sebesar biaya perolehan dikurangi akumulasi penyusutan; penyusutan dihitung dengan "
        "metode garis lurus selama masa manfaat aset (PSAK 216).\n"
        "e. Pengakuan pendapatan — pendapatan diakui ketika kewajiban pelaksanaan dipenuhi dengan mengalihkan "
        "pengendalian barang/jasa kepada pelanggan (PSAK 115).\n"
        "f. Pajak penghasilan — beban pajak terdiri atas pajak kini dan pajak tangguhan; pajak tangguhan diakui atas "
        "perbedaan temporer antara dasar pengenaan pajak dan nilai tercatat aset/liabilitas (PSAK 212).\n"
        "g. Transaksi pihak berelasi — diungkapkan sesuai PSAK 224."),
    4: "Kas dan setara kas tidak dibatasi penggunaannya dan tidak dijaminkan. Rincian per akun adalah sebagai berikut:",
    5: ("Piutang usaha merupakan tagihan kepada pelanggan pihak ketiga atas penjualan barang dan jasa dengan jangka "
        "waktu kredit 30–60 hari. Manajemen berkeyakinan cadangan kerugian penurunan nilai memadai."),
    6: ("Persediaan terdiri atas barang dagangan dan suku cadang, dicatat per jenis barang dan gudang dengan metode rata-rata bergerak, dan disajikan sebesar nilai yang lebih rendah antara biaya dan nilai realisasi neto. "
        "Penyisihan penurunan nilai ditetapkan dari review nilai realisasi neto per jenis barang (estimasi harga jual dikurangi biaya penjualan)."),
    7: ("Penyusutan dihitung dengan metode garis lurus: bangunan 20 tahun, kendaraan 8 tahun, peralatan kantor dan "
        "komputer 4 tahun. Mutasi aset tetap selama periode berjalan adalah sebagai berikut:"),
    8: "Utang usaha merupakan liabilitas kepada pemasok pihak ketiga dengan jangka waktu pembayaran 30–45 hari.",
    9: ("Perusahaan menghitung PPh Badan sesuai Undang-Undang Pajak Penghasilan (terakhir diubah dengan UU HPP). "
        "PPN dikenakan atas penyerahan Barang/Jasa Kena Pajak sesuai ketentuan yang berlaku. Rekonsiliasi antara laba "
        "sebelum pajak menurut laporan laba rugi dan penghasilan kena pajak disajikan di bawah ini. Perhitungan "
        "merupakan estimasi dan dapat berbeda dengan SPT Tahunan yang dilaporkan."),
    10: "Pendapatan diakui sesuai PSAK 115. Rincian pendapatan berdasarkan jenis adalah sebagai berikut:",
    11: "Rincian beban pokok pendapatan adalah sebagai berikut:",
    12: "Beban usaha terdiri atas beban penjualan dan beban umum & administrasi dengan rincian sebagai berikut:",
    13: ("Dalam kegiatan usahanya, Perusahaan melakukan transaksi dengan pihak berelasi, yaitu entitas sepengendali "
         "dalam grup usaha. Transaksi dilakukan dengan syarat dan kondisi yang disepakati para pihak."),
    14: ("Perusahaan memiliki fasilitas kredit modal kerja dan kredit investasi dari bank yang dijamin dengan aset "
         "tetap dan persediaan. Pada tanggal pelaporan tidak terdapat perkara hukum yang berpotensi menimbulkan "
         "kewajiban material bagi Perusahaan."),
    15: ("Tidak terdapat peristiwa setelah tanggal pelaporan yang memerlukan penyesuaian atau pengungkapan dalam "
         "laporan keuangan."),
}

NOTE_LINES = {4: ['cash'], 5: ['ar'], 6: ['inventory'], 7: ['fixed_assets'], 8: ['ap'],
              10: ['revenue'], 11: ['cogs'], 12: ['opex_selling', 'opex_ga']}


class _Safe(dict):
    def __missing__(self, k):
        return '{' + k + '}'


def _fmt_date_id(s):
    months = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober',
              'November', 'Desember']
    d = parse_date(s)
    return f"{d.day} {months[d.month - 1]} {d.year}"



def _activities_text(company):
    """'{industry}' in CaLK: every business activity, e.g. "a, b dan c"."""
    try:
        names = [a['uraian'] for a in json.loads(company.get('business_activities') or '[]') if a.get('uraian')]
    except (ValueError, TypeError):
        names = []
    names = names or ([company['industry']] if company.get('industry') else [])
    if not names:
        return '-'
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' dan ' + names[-1]

def generate(conn, company_id, as_of):
    book = Book(conn, [company_id])
    company = one(conn.execute("SELECT * FROM companies WHERE id=?", (company_id,)))
    year = int(as_of[:4])
    compare_to = f"{year - 1}-12-31"
    bs = balance_sheet(book, as_of, compare_to)
    is_ = income_statement(conn, book, fy_start(as_of), as_of)
    stored = {r['note_no']: r for r in rows(conn.execute(
        "SELECT n.*, u.full_name updated_by_name FROM notes n LEFT JOIN users u ON u.id=n.updated_by "
        "WHERE company_id=? AND year=?", (company_id, year)))}
    ctx = _Safe(company=company['name'], address=company['address'] or '-', industry=_activities_text(company),
                npwp=company['npwp'] or '-', framework=company['sak_framework'], currency=company['functional_currency'],
                year=year, prior_year=year - 1, as_of=_fmt_date_id(as_of))

    lines = {}
    for stmt in (bs, is_):
        for s in stmt['sections']:
            for l in s['lines']:
                lines[l['key']] = {**l, 'statement': 'BS' if stmt is bs else 'IS', 'section': s['key']}

    notes = []
    for no, title_id, title_en in NOTES:
        raw = stored[no]['narrative'] if no in stored else DEFAULT_NARRATIVES[no]
        note = {'no': no, 'title': title_id, 'title_en': title_en, 'narrative_raw': raw,
                'narrative': raw.format_map(ctx), 'edited': no in stored,
                'updated_by': stored[no]['updated_by_name'] if no in stored else None,
                'updated_at': stored[no]['updated_at'] if no in stored else None, 'tables': [], 'xref': []}
        if no in NOTE_LINES:
            body, tot_c, tot_p = [], 0, 0
            for key in NOTE_LINES[no]:
                l = lines.get(key)
                if not l:
                    continue
                for a in l['accounts']:
                    body.append([a['code'], a['name'], a['amount'], a['compare']])
                    tot_c += a['amount']
                    tot_p += a['compare']
                note['xref'].append({'statement': l['statement'], 'line': l['label'], 'line_id': l['label_id'],
                                     'amount': l['amount'], 'compare': l['compare']})
            note['tables'].append({
                'columns': ['Kode', 'Akun', _fmt_date_id(as_of) if NOTE_LINES[no][0] not in ('revenue', 'cogs', 'opex_selling') else f"{year} (YTD)",
                            _fmt_date_id(compare_to) if NOTE_LINES[no][0] not in ('revenue', 'cogs', 'opex_selling') else f"{year - 1} (periode sama)"],
                'types': ['text', 'text', 'money', 'money'], 'rows': body,
                'total': ['', 'Jumlah', tot_c, tot_p]})
            fs_c = sum(x['amount'] for x in note['xref'])
            fs_p = sum(x['compare'] for x in note['xref'])
            note['consistent'] = fs_c == tot_c and fs_p == tot_p
        if no == 5:
            from subledger import aging
            ag = aging(conn, company_id, 'AR', as_of)
            if ag['rows']:
                t = ag['totals']
                id_label = {'current': 'Belum jatuh tempo', 'd30': 'Lewat jatuh tempo 1–30 hari', 'd60': 'Lewat jatuh tempo 31–60 hari',
                            'd90': 'Lewat jatuh tempo 61–90 hari', 'over90': 'Lewat jatuh tempo > 90 hari'}
                body = [[id_label.get(b['key'], b['label']), t[b['key']], (t[b['key']] / t['total'] * 100) if t['total'] else 0]
                        for b in ag['buckets']]
                if t['advance']:
                    body.append(['Uang muka / kelebihan bayar pelanggan', -t['advance'], -t['advance'] / t['total'] * 100 if t['total'] else 0])
                note['tables'].append({'title': 'Umur Piutang Usaha berdasarkan jatuh tempo (dari buku pembantu)',
                                       'columns': ['Kategori umur', 'Jumlah', '% dari total'], 'types': ['text', 'money', 'pct'],
                                       'rows': body, 'total': ['Jumlah piutang usaha (bruto)', t['total'], 100.0 if t['total'] else 0]})
                note['aging_consistent'] = ag['reconciliation']['ok']
        if no == 6:
            from inventory import items_report
            ir = items_report(conn, company_id, as_of)
            groups = {}
            for it in ir['items']:
                if it['value'] or it['qty']:
                    g = groups.setdefault(it['category'] or 'Lain-lain', [0, 0, 0.0])
                    g[0] += 1
                    g[1] += it['value']
            if groups:
                tot = sum(v[1] for v in groups.values())
                body = [[k, str(v[0]), v[1], v[1] / tot * 100 if tot else 0] for k, v in sorted(groups.items())]
                allow = sum(book.cumulative(as_of).get(c, 0) for c, a in book.accounts.items()
                            if a['account_type'] == 'INVENTORY_ALLOWANCE')
                total_row = ['Jumlah persediaan (biaya)', str(sum(v[0] for v in groups.values())), tot, 100.0 if tot else 0]
                if allow:
                    body.append(['Jumlah persediaan (biaya)', '', tot, 100.0])
                    body.append(['Dikurangi: penyisihan penurunan nilai ke nilai realisasi neto', '', allow, allow / tot * 100 if tot else 0])
                    total_row = ['Persediaan - neto', '', tot + allow, (tot + allow) / tot * 100 if tot else 0]
                note['tables'].append({
                    'title': 'Persediaan per kelompok barang (kartu stok, metode rata-rata bergerak)',
                    'columns': ['Kelompok', 'Jumlah jenis barang', 'Nilai tercatat', '% dari total'],
                    'types': ['text', 'text', 'money', 'pct'], 'rows': body, 'total': total_row})
                note['inventory_consistent'] = ir['reconciliation']['ok']
        if no == 7:
            note['tables'].append(_fixed_asset_movement(book, fy_start(as_of), as_of))
            from assets import register
            reg = [x for x in register(conn, company_id, as_of) if x['status'] in ('ACTIVE', 'DISPOSAL_PENDING')]
            if reg:
                note['tables'].append({'title': 'Rincian Aset Tetap per Register', 'columns': [
                    'Kode', 'Aset', 'Metode / umur', 'Harga perolehan', 'Akumulasi penyusutan', 'Nilai buku'],
                    'types': ['text', 'text', 'text', 'money', 'money', 'money'],
                    'rows': [[x['code'], x['name'], 'Tidak disusutkan' if x['method'] == 'NONE' else
                              f"{'Garis lurus' if x['method'] == 'SL' else 'Saldo menurun'} {x['useful_life_months'] // 12} th",
                              x['cost'], x['accum'], x['nbv']] for x in reg],
                    'total': ['', 'Jumlah', '', sum(x['cost'] for x in reg), sum(x['accum'] for x in reg), sum(x['nbv'] for x in reg)]})
        if no == 9:
            for key, title in (('prepaid_tax', 'Pajak Dibayar di Muka'), ('tax_payable', 'Utang Pajak'),
                               ('income_tax', 'Beban Pajak Penghasilan')):
                l = lines.get(key)
                if not l:
                    continue
                note['tables'].append({'title': title, 'columns': ['Kode', 'Akun', 'Periode berjalan', 'Pembanding'],
                                       'types': ['text', 'text', 'money', 'money'],
                                       'rows': [[a['code'], a['name'], a['amount'], a['compare']] for a in l['accounts']],
                                       'total': ['', 'Jumlah', l['amount'], l['compare']]})
                note['xref'].append({'statement': l['statement'], 'line': l['label'], 'line_id': l['label_id'],
                                     'amount': l['amount'], 'compare': l['compare']})
            tx = tax_summary(conn, book, company_id, year)['fiscal']
            fr = [['Laba sebelum pajak (komersial)', tx['pbt']]]
            fr += [[f"Koreksi positif: {x['name']}", x['amount']] for x in tx['positive']]
            fr += [[f"Beda temporer: {x['name']}", x['amount']] for x in tx['temporary']]
            fr += [[f"Koreksi negatif: {x['name']}", -x['amount']] for x in tx['negative']]
            fr += [['Penghasilan kena pajak (dibulatkan)', tx['taxable_income']]]
            fr += [[c['label'], c['amount']] for c in tx['calculation']]
            fr += [['Dikurangi kredit pajak (PPh 22/23/25)', -tx['total_credits']], ['PPh Pasal 29 kurang/(lebih) bayar', tx['pph29']]]
            note['tables'].append({'title': f'Rekonsiliasi Fiskal {year} (estimasi setahun)', 'columns': ['Keterangan', 'Jumlah'],
                                   'types': ['text', 'money'], 'rows': fr})
            note['consistent'] = True
        if no == 13:
            body = []
            cur = book.cumulative(as_of)
            prv = book.cumulative(compare_to) if compare_to >= book.go_live else {c: book.opening(c) for c in book.accounts}
            ytd = book.net(fy_start(as_of), as_of, exclude_closing=True)
            pytd = book.net(prior_year_same(fy_start(as_of)), prior_year_same(as_of), exclude_closing=True)
            for code, a in book.accounts.items():
                if a['is_related_party'] and not a['is_header']:
                    if a['category'] in IS_CATS:
                        c, p = ytd.get(code, 0), pytd.get(code, 0)
                    else:
                        c, p = cur.get(code, 0), prv.get(code, 0)
                    sign = 1 if a['normal_balance'] == 'D' else -1
                    body.append([code, a['name'], c * sign, p * sign])
            note['tables'].append({'columns': ['Kode', 'Akun', 'Periode berjalan', 'Pembanding'],
                                   'types': ['text', 'text', 'money', 'money'], 'rows': body})
        notes.append(note)
    return {'company': company, 'as_of': as_of, 'as_of_label': _fmt_date_id(as_of), 'compare_to': compare_to,
            'year': year, 'notes': notes, 'bs_balanced': bs['balanced'],
            'all_consistent': all(n.get('consistent', True) for n in notes)}


def _fixed_asset_movement(book, date_from, date_to):
    s = book.sums(date_from, date_to, exclude_closing=True)
    beg_date = f"{int(date_from[:4]) - 1}-12-31"
    beg = book.cumulative(beg_date) if beg_date >= book.go_live else {c: book.opening(c) for c in book.accounts}
    end = book.cumulative(date_to)
    body = []
    totals = [0, 0, 0, 0]
    for code, a in book.accounts.items():
        if a['is_header'] or a['fs_line'] != 'fixed_assets':
            continue
        d, c = s.get(code, (0, 0))
        b, e = beg.get(code, 0), end.get(code, 0)
        if a['account_type'] == 'ACCUM_DEPRECIATION':
            row = [code, a['name'], b, -c, d, e]   # additions = depreciation charge (credit)
        else:
            row = [code, a['name'], b, d, -c, e]
        body.append(row)
        for i in range(4):
            totals[i] += row[i + 2]
    return {'title': 'Mutasi Aset Tetap', 'columns': ['Kode', 'Akun', 'Saldo Awal', 'Penambahan', 'Pengurangan', 'Saldo Akhir'],
            'types': ['text', 'text', 'money', 'money', 'money', 'money'], 'rows': body,
            'total': ['', 'Nilai Buku Neto'] + totals}

"""Tax documents prepared from the ledger: output VAT invoices (e-Faktur) for
import into DJP Coretax, and the withholding-slip register (e-Bupot).

Every figure comes from POSTED journals: an output tax invoice is a journal
with a credit on a VAT_OUT account; its goods and services are the revenue
lines of that journal (with item, quantity and unit when the line is tagged
with an item). Withholding slips are the credits on PPh 23 / PPh 4(2)
payable accounts.

The XML follows the layout of Coretax's bulk tax-invoice import
(TaxInvoiceBulk). DJP revises that schema and its reference codes (unit
codes, transaction codes); validate the file with the current converter
before uploading, and review every invoice flagged with an issue."""
import re
from xml.sax.saxutils import escape

from db import rows, one
from ledger import AccountingError, month_end

# effective PPN / DPP ratio -> (transaction code, other-tax-base factor, label)
TRX = [
    (0.11, '04', 11 / 12, 'PPN 12% x DPP nilai lain 11/12'),
    (0.12, '01', 1.0, 'PPN 12% x harga jual (barang mewah)'),
    (0.011, '05', 11 / 12, 'PPN besaran tertentu'),
]
SLIP_ACCOUNTS = {'WHT_PPH23': ('PPh 23', 2.0), 'WHT_PPH4_2': ('PPh 4(2)', 10.0)}


def npwp16(s):
    d = re.sub(r'\D', '', s or '')
    if len(d) == 15:
        return '0' + d
    return d if len(d) == 16 else ''


def _period(year, month):
    return f"{year:04d}-{month:02d}-01", month_end(year, month).isoformat()


def output_invoices(conn, company_id, year, month):
    d1, d2 = _period(year, month)
    comp = one(conn.execute("SELECT name, npwp, address FROM companies WHERE id=?", (company_id,)))
    seller = npwp16(comp['npwp'])
    js = rows(conn.execute(
        "SELECT j.id, j.number, j.date, j.reference, j.description, j.counterparty, j.partner_id, j.counterparty_company_id, "
        "SUM(CASE WHEN a.account_type='VAT_OUT' THEN l.credit-l.debit ELSE 0 END) vat "
        "FROM journals j JOIN journal_lines l ON l.journal_id=j.id JOIN accounts a ON a.id=l.account_id "
        "WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' AND j.date BETWEEN ? AND ? "
        "AND j.journal_type NOT IN ('TX','CL','EL','RV') GROUP BY j.id HAVING SUM(CASE WHEN a.account_type='VAT_OUT' THEN 1 ELSE 0 END)>0 ORDER BY j.date, j.id",
        (company_id, d1, d2)))
    invoices, skipped = [], []
    for j in js:
        if j['vat'] <= 0:
            skipped.append({'number': j['number'], 'date': j['date'], 'reason':
                            'VAT reduced (sales return / credit note): create the Nota Retur in Coretax.', 'vat': j['vat']})
            continue
        rev = rows(conn.execute(
            "SELECT l.credit-l.debit amount, l.qty, l.description, i.name item_name, i.code item_code, i.unit, "
            "i.tax_item_code, i.tax_unit_code, a.name account_name FROM journal_lines l JOIN accounts a ON a.id=l.account_id "
            "LEFT JOIN items i ON i.id=l.item_id WHERE l.journal_id=? AND a.category='REVENUE' AND a.account_type<>'SALES_RETURN' "
            "ORDER BY l.line_no", (j['id'],)))
        base = sum(r['amount'] for r in rev)
        issues = []
        rv = conn.execute("SELECT number FROM journals WHERE reversal_of=? AND status='POSTED'", (j['id'],)).fetchone()
        if rv:
            issues.append(f"Reversed by {rv[0]}: do not upload, or cancel the faktur in Coretax.")
        if base <= 0:
            skipped.append({'number': j['number'], 'date': j['date'], 'reason': 'No revenue lines to describe the goods / services.',
                            'vat': j['vat']})
            continue
        ratio = j['vat'] / base
        trx = min(TRX, key=lambda t: abs(t[0] - ratio))
        if abs(trx[0] - ratio) > 0.002:
            issues.append(f"PPN is {ratio * 100:.2f}% of DPP; no standard rate matches.")
        if trx[1] == '05':
            issues.append('PPN besaran tertentu: check the DPP nilai lain and rate Coretax expects for this service.')
        p = one(conn.execute("SELECT code, name, npwp, address, email FROM partners WHERE id=?", (j['partner_id'],))) if j['partner_id'] else None
        if not p and j['counterparty_company_id']:   # intercompany sale: the buyer is a group company
            p = one(conn.execute("SELECT code, name, npwp, address, '' email FROM companies WHERE id=?", (j['counterparty_company_id'],)))
        if not p and j['counterparty']:
            p = one(conn.execute("SELECT code, name, npwp, address, '' email FROM companies WHERE name=? AND id<>?",
                                 (j['counterparty'], company_id)))
        buyer_tin = npwp16(p['npwp']) if p else ''
        if not buyer_tin:
            issues.append('Buyer NPWP missing or invalid (16 digits / 15-digit legacy).')
        goods = []
        for r in rev:
            if not r['amount']:
                continue
            qty = abs(r['qty']) if r['qty'] else 1
            otb = round(r['amount'] * trx[2])
            goods.append({
                'opt': 'A' if r['item_code'] else 'B', 'code': r['tax_item_code'] or '000000',
                'name': (f"{r['item_name']}" if r['item_name'] else (r['description'] or r['account_name']))[:200],
                'unit': r['tax_unit_code'] or 'UM.0018', 'qty': qty, 'price': round(r['amount'] / qty),
                'tax_base': r['amount'], 'other_tax_base': otb, 'vat_rate': 12,
                'vat': round(otb * 12 / 100) if trx[1] != '05' else round(r['amount'] * ratio)})
        vat_lines = sum(g['vat'] for g in goods)
        if abs(vat_lines - j['vat']) > 100 * len(goods):
            issues.append(f"PPN in the ledger ({j['vat']/100:,.2f}) differs from PPN per line ({vat_lines/100:,.2f}).")
        invoices.append({'journal_id': j['id'], 'number': j['number'], 'date': j['date'], 'reference': j['reference'] or j['number'],
                         'trx_code': trx[1], 'trx_label': trx[3], 'buyer_code': p['code'] if p else None,
                         'buyer_name': p['name'] if p else j['counterparty'], 'buyer_tin': buyer_tin,
                         'buyer_address': (p['address'] if p else '') or '', 'buyer_email': (p['email'] if p else '') or '',
                         'tax_base': base, 'vat': j['vat'], 'goods': goods, 'issues': issues})
    return {'year': year, 'month': month, 'seller': {'name': comp['name'], 'tin': seller, 'address': comp['address']},
            'invoices': invoices, 'skipped': skipped,
            'totals': {'count': len(invoices), 'tax_base': sum(i['tax_base'] for i in invoices),
                       'vat': sum(i['vat'] for i in invoices), 'with_issues': sum(1 for i in invoices if i['issues'])},
            'seller_issue': None if seller else 'Company NPWP missing or invalid (Master Data → Company).'}


def _amt(v):
    return f"{v / 100:.2f}"


def efaktur_xml(data):
    if data['seller_issue']:
        raise AccountingError(data['seller_issue'])
    t = data['seller']['tin']
    out = ['<?xml version="1.0" encoding="utf-8"?>',
           '<TaxInvoiceBulk xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:noNamespaceSchemaLocation="TaxInvoice.xsd">',
           f'  <TIN>{t}</TIN>', '  <ListOfTaxInvoice>']
    for inv in data['invoices']:
        e = lambda s: escape(str(s or ''))  # noqa: E731
        out += ['    <TaxInvoice>',
                f'      <TaxInvoiceDate>{inv["date"]}</TaxInvoiceDate>',
                '      <TaxInvoiceOpt>Normal</TaxInvoiceOpt>',
                f'      <TrxCode>{inv["trx_code"]}</TrxCode>',
                '      <AddInfo/>', '      <CustomDoc/>',
                f'      <RefDesc>{e(inv["reference"])}</RefDesc>',
                '      <FacilityStamp/>',
                f'      <SellerIDTKU>{t}000000</SellerIDTKU>',
                f'      <BuyerTin>{inv["buyer_tin"] or "0000000000000000"}</BuyerTin>',
                '      <BuyerDocument>TIN</BuyerDocument>', '      <BuyerCountry>IDN</BuyerCountry>',
                '      <BuyerDocumentNumber>-</BuyerDocumentNumber>',
                f'      <BuyerName>{e(inv["buyer_name"])}</BuyerName>',
                f'      <BuyerAdress>{e(inv["buyer_address"])}</BuyerAdress>',
                f'      <BuyerEmail>{e(inv["buyer_email"])}</BuyerEmail>',
                f'      <BuyerIDTKU>{inv["buyer_tin"] or "0000000000000000"}000000</BuyerIDTKU>',
                '      <ListOfGoodService>']
        for g in inv['goods']:
            out += ['        <GoodService>',
                    f'          <Opt>{g["opt"]}</Opt>', f'          <Code>{e(g["code"])}</Code>',
                    f'          <Name>{e(g["name"])}</Name>', f'          <Unit>{e(g["unit"])}</Unit>',
                    f'          <Price>{_amt(g["price"])}</Price>', f'          <Qty>{g["qty"]:g}</Qty>',
                    '          <TotalDiscount>0</TotalDiscount>',
                    f'          <TaxBase>{_amt(g["tax_base"])}</TaxBase>',
                    f'          <OtherTaxBase>{_amt(g["other_tax_base"])}</OtherTaxBase>',
                    f'          <VATRate>{g["vat_rate"]}</VATRate>', f'          <VAT>{_amt(g["vat"])}</VAT>',
                    '          <STLGRate>0</STLGRate>', '          <STLG>0</STLG>',
                    '        </GoodService>']
        out += ['      </ListOfGoodService>', '    </TaxInvoice>']
    out += ['  </ListOfTaxInvoice>', '</TaxInvoiceBulk>', '']
    return '\n'.join(out).encode('utf-8')


def withholding_slips(conn, company_id, year, month):
    """PPh 23 / 4(2) withheld from suppliers and landlords in the period, one
    slip per journal and tax account, with DPP from the tax code's rate."""
    d1, d2 = _period(year, month)
    codes = {r['code']: r for r in rows(conn.execute("SELECT code, name, rate, tax_type FROM tax_codes WHERE company_id=?", (company_id,)))}
    comp = one(conn.execute("SELECT npwp FROM companies WHERE id=?", (company_id,)))
    out = []
    for r in rows(conn.execute(
            "SELECT j.id journal_id, j.number, j.date, j.reference, j.description, j.counterparty, j.partner_id, "
            "a.account_type, a.code account_code, l.tax_code, SUM(l.credit-l.debit) amount "
            "FROM journal_lines l JOIN journals j ON j.id=l.journal_id JOIN accounts a ON a.id=l.account_id "
            "WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' AND j.date BETWEEN ? AND ? "
            "AND a.account_type IN ('WHT_PPH23','WHT_PPH4_2') AND j.journal_type<>'TX' "
            "GROUP BY j.id, a.id, l.tax_code HAVING SUM(l.credit-l.debit)>0 ORDER BY j.date, j.id", (company_id, d1, d2))):
        tc = codes.get(r['tax_code'])
        label, default_rate = SLIP_ACCOUNTS[r['account_type']]
        rate = tc['rate'] if tc else default_rate
        p = one(conn.execute("SELECT code, name, npwp FROM partners WHERE id=?", (r['partner_id'],))) if r['partner_id'] else None
        tin = npwp16(p['npwp']) if p else ''
        issues = [] if tin else ['Recipient NPWP not on file: complete it before creating the bukti potong.']
        if not tc:
            issues.append(f'No tax code on the line; rate {default_rate:g}% assumed.')
        out.append({**{k: r[k] for k in ('journal_id', 'number', 'date', 'reference', 'description', 'account_code')},
                    'tax': label, 'tax_code': r['tax_code'], 'tax_code_name': tc['name'] if tc else None, 'rate': rate,
                    'tax_base': round(r['amount'] * 100 / rate) if rate else 0, 'withheld': r['amount'],
                    'recipient': p['name'] if p else r['counterparty'], 'recipient_tin': tin, 'issues': issues})
    return {'year': year, 'month': month, 'withholder_tin': npwp16(comp['npwp']), 'slips': out,
            'totals': {'count': len(out), 'withheld': sum(s['withheld'] for s in out),
                       'tax_base': sum(s['tax_base'] for s in out), 'with_issues': sum(1 for s in out if s['issues'])}}

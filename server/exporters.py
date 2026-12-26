"""Dependency-free Office Open XML writers (.xlsx, .docx) and an .xlsx/.csv reader."""
import csv
import datetime as dt
import io
import re
import zipfile
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET


def _x(s):
    s = '' if s is None else str(s)
    s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', s)
    return escape(s, {'"': '&quot;'})


def _col(i):
    s = ''
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


# styles: 0 normal, 1 bold, 2 money, 3 money bold, 4 title, 5 header, 6 pct, 7 subtitle, 8 section, 9 money total
STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="2"><numFmt numFmtId="164" formatCode="#,##0.00;(#,##0.00);&quot;-&quot;"/><numFmt numFmtId="165" formatCode="0.0&quot;%&quot;"/></numFmts>
<fonts count="5"><font><sz val="10"/><name val="Calibri"/></font><font><b/><sz val="10"/><name val="Calibri"/></font>
<font><b/><sz val="14"/><color rgb="FF0B1F3A"/><name val="Calibri"/></font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
<font><i/><sz val="10"/><color rgb="FF666666"/><name val="Calibri"/></font></fonts>
<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF0B1F3A"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFF3EBD3"/></patternFill></fill></fills>
<borders count="2"><border/><border><top style="thin"/><bottom style="double"/></border></borders>
<cellStyleXfs count="1"><xf/></cellStyleXfs>
<cellXfs count="10">
<xf/>
<xf fontId="1" applyFont="1"/>
<xf numFmtId="164" applyNumberFormat="1"/>
<xf numFmtId="164" fontId="1" applyNumberFormat="1" applyFont="1"/>
<xf fontId="2" applyFont="1"/>
<xf fontId="3" fillId="2" applyFont="1" applyFill="1"/>
<xf numFmtId="165" applyNumberFormat="1"/>
<xf fontId="4" applyFont="1"/>
<xf fontId="1" fillId="3" applyFont="1" applyFill="1"/>
<xf numFmtId="164" fontId="1" borderId="1" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
</cellXfs></styleSheet>"""


def build_xlsx(sheets):
    """sheets: [{name, title, subtitle, columns:[{label,type,width}], rows:[{cells, style}]}]"""
    buf = io.BytesIO()
    z = zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED)
    z.writestr('[Content_Types].xml',
               '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/>'
               '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
               '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
               + ''.join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                         for i in range(len(sheets))) + '</Types>')
    z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    names = []
    for i, s in enumerate(sheets):
        n = re.sub(r'[\[\]\*\?/\\:]', ' ', s.get('name') or f'Sheet{i + 1}')[:31] or f'Sheet{i + 1}'
        while n in names:
            n = n[:28] + f'_{i}'
        names.append(n)
    z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
               'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
               + ''.join(f'<sheet name="{_x(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names))
               + '</sheets></workbook>')
    z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               + ''.join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                         for i in range(len(sheets)))
               + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
    z.writestr('xl/styles.xml', STYLES_XML)
    for i, s in enumerate(sheets):
        z.writestr(f'xl/worksheets/sheet{i + 1}.xml', _sheet_xml(s))
    z.close()
    return buf.getvalue()


def _cell(ref, v, style):
    if v is None or v == '':
        return f'<c r="{ref}" s="{style}"/>' if style else ''
    if isinstance(v, bool):
        v = 'Yes' if v else 'No'
    if isinstance(v, dict) and v.get('f'):          # formula, worked out by Excel when the file is opened
        return f'<c r="{ref}" s="{style}"><f>{_x(v["f"].lstrip("="))}</f></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}" s="{style}"><v>{v}</v></c>'
    return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{_x(v)}</t></is></c>'


def _sheet_xml(s):
    cols = s.get('columns') or []
    out, r = [], 1
    if s.get('title'):
        out.append(f'<row r="{r}">{_cell(f"A{r}", s["title"], 4)}</row>'); r += 1
    if s.get('subtitle'):
        out.append(f'<row r="{r}">{_cell(f"A{r}", s["subtitle"], 7)}</row>'); r += 1
    if s.get('title') or s.get('subtitle'):
        r += 1
    header_row = r
    if cols:
        out.append(f'<row r="{r}">' + ''.join(_cell(f'{_col(i)}{r}', c.get('label', ''), 5) for i, c in enumerate(cols)) + '</row>')
        r += 1
    for row in s.get('rows', []):
        cells = row.get('cells', row) if isinstance(row, dict) else row
        st = row.get('style', '') if isinstance(row, dict) else ''
        parts = []
        for i, v in enumerate(cells):
            t = cols[i].get('type', 'text') if i < len(cols) else 'text'
            if t == 'money' and (isinstance(v, (int, float)) or isinstance(v, dict)):
                style = 9 if st == 'total' else 3 if st in ('bold', 'section', 'subtotal') else 2
            elif t == 'pct' and isinstance(v, (int, float)):
                style = 6
            else:
                style = 8 if st == 'section' else 1 if st in ('total', 'bold', 'subtotal') else 0
            if isinstance(row, dict) and row.get('indent') and i == 1 and isinstance(v, str):
                v = '    ' * int(row['indent']) + v
            parts.append(_cell(f'{_col(i)}{r}', v, style))
        out.append(f'<row r="{r}">' + ''.join(parts) + '</row>')
        r += 1
    widths = ''.join(f'<col min="{i + 1}" max="{i + 1}" width="{c.get("width") or (16 if c.get("type") in ("money", "pct") else 14)}" customWidth="1"/>'
                     for i, c in enumerate(cols))
    pane = (f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="{header_row}" topLeftCell="A{header_row + 1}" '
            f'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>') if cols else ''
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            + pane + (f'<cols>{widths}</cols>' if widths else '') + '<sheetData>' + ''.join(out) + '</sheetData></worksheet>')


# ------------------------------------------------------------------ reader

NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
      'pr': 'http://schemas.openxmlformats.org/package/2006/relationships'}


def read_table(filename, data):
    """Return list of rows (lists of str/float) from the first sheet of an
    .xlsx or from a .csv file."""
    if filename.lower().endswith('.csv'):
        text = data.decode('utf-8-sig', errors='replace')
        sample = text[:2000]
        delim = ';' if sample.count(';') > sample.count(',') else ','
        return [r for r in csv.reader(io.StringIO(text), delimiter=delim)]
    if len(data) > 10 * 1024 * 1024:
        raise ValueError('File too large')
    z = zipfile.ZipFile(io.BytesIO(data))
    total = sum(i.file_size for i in z.infolist())
    if total > 60 * 1024 * 1024:
        raise ValueError('Workbook too large when uncompressed')
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        root = ET.fromstring(z.read('xl/sharedStrings.xml'))
        for si in root.findall('m:si', NS):
            shared.append(''.join(t.text or '' for t in si.iter(f'{{{NS["m"]}}}t')))
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    first = wb.find('m:sheets/m:sheet', NS)
    rid = first.get(f'{{{NS["r"]}}}id')
    rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    target = next(r.get('Target') for r in rels.findall('pr:Relationship', NS) if r.get('Id') == rid)
    path = target.lstrip('/') if target.startswith('/') else 'xl/' + target
    sheet = ET.fromstring(z.read(path))
    out = []
    for row in sheet.iter(f'{{{NS["m"]}}}row'):
        vals = {}
        for c in row.findall('m:c', NS):
            ref = c.get('r') or ''
            letters = re.match(r'[A-Z]+', ref)
            idx = 0
            if letters:
                for ch in letters.group(0):
                    idx = idx * 26 + (ord(ch) - 64)
                idx -= 1
            else:
                idx = len(vals)
            t = c.get('t')
            v = c.find('m:v', NS)
            if t == 's' and v is not None:
                val = shared[int(v.text)]
            elif t == 'inlineStr':
                val = ''.join(x.text or '' for x in c.iter(f'{{{NS["m"]}}}t'))
            elif v is not None:
                val = v.text
                if t not in ('str', 'b', 'e'):
                    try:
                        f = float(val)
                        val = int(f) if f.is_integer() else f
                    except (TypeError, ValueError):
                        pass
            else:
                val = ''
            vals[idx] = val
        if vals:
            out.append([vals.get(i, '') for i in range(max(vals) + 1)])
    return out


def excel_date(v):
    if isinstance(v, (int, float)):
        return (dt.date(1899, 12, 30) + dt.timedelta(days=int(v))).isoformat()
    s = str(v).strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d'):
        try:
            return dt.datetime.strptime(s[:10], fmt).date().isoformat()
        except ValueError:
            pass
    return s


# ------------------------------------------------------------------- docx

def build_docx(doc):
    """doc: {title, subtitle, blocks:[{type:'h1'|'h2'|'p'|'table'|'pagebreak', text, columns, types, rows, total}]}"""
    body = []

    def run(text, bold=False, size=20, color=None, italic=False):
        rpr = '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>' + ('<w:b/>' if bold else '') + \
              ('<w:i/>' if italic else '') + (f'<w:color w:val="{color}"/>' if color else '') + \
              f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
        parts = str(text).split('\n')
        out = ''
        for i, p in enumerate(parts):
            if i:
                out += '<w:r><w:br/></w:r>'
            out += f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{_x(p)}</w:t></w:r>'
        return out

    def para(text, bold=False, size=20, align=None, color=None, space_after=120, italic=False, keep=False):
        ppr = f'<w:spacing w:after="{space_after}"/>' + (f'<w:jc w:val="{align}"/>' if align else '') + ('<w:keepNext/>' if keep else '')
        return f'<w:p><w:pPr>{ppr}</w:pPr>{run(text, bold, size, color, italic)}</w:p>'

    def money(v):
        if not isinstance(v, (int, float)):
            return str(v if v is not None else '')
        s = f"{abs(v):,.0f}"
        return f"({s})" if v < 0 else ('-' if v == 0 else s)

    if doc.get('title'):
        body.append(para(doc['title'], True, 32, 'center', '0B1F3A', 60))
    if doc.get('subtitle'):
        body.append(para(doc['subtitle'], False, 20, 'center', '555555', 240, italic=True))
    for b in doc.get('blocks', []):
        t = b.get('type')
        if t == 'h1':
            body.append(para(b['text'], True, 26, None, '0B1F3A', 120, keep=True))
        elif t == 'h2':
            body.append(para(b['text'], True, 22, None, '7A5C12', 80, keep=True))
        elif t == 'p':
            for chunk in str(b.get('text', '')).split('\n\n'):
                body.append(para(chunk, size=20, align='both'))
        elif t == 'pagebreak':
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        elif t == 'table':
            cols = b.get('columns', [])
            types = b.get('types') or ['text'] * len(cols)
            grid = ''.join('<w:gridCol/>' for _ in cols)
            rows_xml = []

            def tr(cells, bold=False, header=False):
                tcs = ''
                for i, v in enumerate(cells):
                    kind = types[i] if i < len(types) else 'text'
                    is_num = kind in ('money', 'pct')
                    if kind == 'pct' and isinstance(v, (int, float)):
                        txt = f"{v:,.1f}%"
                    else:
                        txt = money(v) if kind == 'money' else ('' if v is None else str(v))
                    shade = '<w:shd w:val="clear" w:color="auto" w:fill="0B1F3A"/>' if header else ''
                    jc = '<w:jc w:val="right"/>' if is_num and not header else ''
                    tcs += (f'<w:tc><w:tcPr>{shade}</w:tcPr><w:p><w:pPr><w:spacing w:after="0"/>'
                            f'{jc}</w:pPr>'
                            f'{run(txt, bold or header, 18, "FFFFFF" if header else None)}</w:p></w:tc>')
                return f'<w:tr>{"<w:trPr><w:tblHeader/></w:trPr>" if header else ""}{tcs}</w:tr>'
            rows_xml.append(tr(cols, header=True))
            for r in b.get('rows', []):
                rows_xml.append(tr(r))
            if b.get('total'):
                rows_xml.append(tr(b['total'], bold=True))
            if b.get('title'):
                body.append(para(b['title'], True, 20, None, '333333', 60, keep=True))
            body.append('<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>'
                        '<w:top w:val="single" w:sz="4" w:color="999999"/><w:bottom w:val="single" w:sz="4" w:color="999999"/>'
                        '<w:insideH w:val="single" w:sz="2" w:color="DDDDDD"/></w:tblBorders>'
                        '<w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr>'
                        f'<w:tblGrid>{grid}</w:tblGrid>' + ''.join(rows_xml) + '</w:tbl>')
            body.append(para('', space_after=120))
    sect = ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" '
            'w:left="1134" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr>')
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>' + ''.join(body) + sect + '</w:body></w:document>')
    buf = io.BytesIO()
    z = zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED)
    z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    z.writestr('word/document.xml', document)
    z.close()
    return buf.getvalue()

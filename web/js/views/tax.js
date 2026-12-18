import { reset, state, capi, esc, $, on, can, modal, formData, money, qs, setQs, toast, errToast, MONTHS, MONTHS_LONG, todayStr, exportXlsx, tableToSheet,
  printHead, printView, options, accountsPostable, download, fmtDate } from '../core.js';
import { barChart } from '../charts.js';

const SCHEMES = { NORMAL: 'Tarif umum Pasal 17 (22%)', PASAL_31E: 'Fasilitas Pasal 31E (peredaran bruto ≤ Rp 50 M)', PP55_FINAL: 'PPh Final PP 55/2022 (UMKM, 0,5% peredaran bruto)' };
const WHT = { WHT_PPH21: 'PPh 21', WHT_PPH23: 'PPh 23', WHT_PPH4_2: 'PPh 4(2)' };

export async function render(view) {
  reset(view);
  const q = qs();
  const today = todayStr();
  const year = +(q.get('year') || today.slice(0, 4));
  const tab = q.get('tab') || 'ppn';
  const d = await capi(`/tax?year=${year}`);
  const years = []; for (let y = +today.slice(0, 4); y >= 2025; y--) years.push(y);
  view.innerHTML = `
  ${printHead('Tax Management', `Tahun pajak ${year}`)}
  <div class="page-head"><div><h1>Tax Management</h1><div class="sub">PPN, PPh withholding and corporate income tax (PPh Badan) derived from the ledger · tahun pajak ${year}</div></div>
    <div class="actions"><button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="filters"><label>Tax year<select id="f-year">${years.map((y) => `<option ${y === year ? 'selected' : ''}>${y}</option>`).join('')}</select></label>
    <span class="dim small">Rates and treatments are configured per company — no single treatment is assumed for every transaction.</span></div>
  <div class="tabs" id="tabs">${[['ppn', 'PPN (VAT)'], ['wht', 'Withholding taxes'], ['efaktur', 'e-Faktur & e-Bupot'], ['pph', 'Fiscal reconciliation & PPh Badan'], ['codes', 'Tax codes & configuration']].map(([k, l]) => `<a data-t="${k}" class="${k === tab ? 'on' : ''}">${l}</a>`).join('')}</div>
  <div id="tb"></div>`;
  $('#f-year', view).onchange = (e) => { setQs({ year: e.target.value, tab }); render(view); };
  on($('#tabs', view), 'click', 'a', (e, a) => { setQs({ year, tab: a.dataset.t }); render(view); });
  $('#pdf', view).onclick = printView;
  const box = $('#tb', view);
  const cur = year === +today.slice(0, 4) ? +today.slice(5, 7) : 12;

  if (tab === 'ppn') {
    const rows = d.ppn;
    const tOut = rows.reduce((a, r) => a + r.output, 0), tIn = rows.reduce((a, r) => a + r.input, 0);
    box.innerHTML = `<div class="card" style="margin-bottom:16px"><div class="card-head"><h3>PPN Keluaran vs PPN Masukan per masa pajak</h3><span class="sub">Click a month for the VAT ledger</span></div><div id="ch"></div></div>
    <div class="table-wrap"><table class="t" id="tx-t"><thead><tr><th>Masa pajak</th><th class="num">PPN Keluaran (output)</th><th class="num">PPN Masukan (input)</th><th class="num">Kurang / (lebih) bayar</th><th>Status</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${MONTHS_LONG[r.month - 1]} ${year}</td><td class="num" data-v="${r.output}">${money(r.output)}</td><td class="num" data-v="${r.input}">${money(r.input)}</td><td class="num" data-v="${r.net}">${money(r.net)}</td>
      <td>${r.month > cur ? '<span class="dim">—</span>' : r.net > 0 ? '<span class="badge b-submitted">Kurang bayar · setor &amp; lapor SPT Masa</span>' : r.net < 0 ? '<span class="badge b-open">Lebih bayar · kompensasi</span>' : '<span class="badge b-draft">Nihil</span>'}</td></tr>`).join('')}
    </tbody><tfoot><tr><td>Total ${year}</td><td class="num" data-v="${tOut}">${money(tOut)}</td><td class="num" data-v="${tIn}">${money(tIn)}</td><td class="num" data-v="${tOut - tIn}">${money(tOut - tIn)}</td><td></td></tr></tfoot></table></div>`;
    barChart($('#ch', box), { labels: MONTHS, series: [{ name: 'PPN Keluaran', values: rows.map((r) => r.output) }, { name: 'PPN Masukan', values: rows.map((r) => r.input), color: 'var(--s3)' }],
      onClick: (i) => { location.hash = `#/ledger?account=1-1401&account_to=2-1201&from=${year}-${String(i + 1).padStart(2, '0')}-01&to=${new Date(Date.UTC(year, i + 1, 0)).toISOString().slice(0, 10)}`; } });
  } else if (tab === 'wht') {
    const keys = Object.keys(WHT);
    box.innerHTML = `<div class="alert info">ℹ Tax withheld from employees, vendors and landlords (credited to the withholding liability accounts) per masa pajak. Due date: deposit by the 15th and report by the 20th of the following month (PMK 81/2024).</div>
    <div class="table-wrap"><table class="t" id="tx-t"><thead><tr><th>Masa pajak</th>${keys.map((k) => `<th class="num">${WHT[k]}</th>`).join('')}<th class="num">Total</th></tr></thead><tbody>
    ${d.ppn.map((r) => `<tr><td>${MONTHS_LONG[r.month - 1]} ${year}</td>${keys.map((k) => `<td class="num" data-v="${r.withholding[k] || 0}">${money(r.withholding[k] || 0)}</td>`).join('')}<td class="num" data-v="${keys.reduce((a, k) => a + (r.withholding[k] || 0), 0)}">${money(keys.reduce((a, k) => a + (r.withholding[k] || 0), 0))}</td></tr>`).join('')}
    </tbody></table></div>`;
  } else if (tab === 'efaktur') {
    const masa = +(q.get('month') || Math.max(1, cur === +today.slice(5, 7) && year === +today.slice(0, 4) ? cur - 1 || 1 : cur));
    const [ef, wh] = await Promise.all([capi(`/tax/efaktur?year=${year}&month=${masa}`), capi(`/tax/withholding?year=${year}&month=${masa}`)]);
    const issue = (list) => (list.length ? list.map((x) => `<div class="small neg">⚠ ${esc(x)}</div>`).join('') : '<span class="check ok">✓</span>');
    box.innerHTML = `
    <div class="filters"><label>Masa pajak<select id="f-masa">${MONTHS_LONG.map((m, i) => `<option value="${i + 1}" ${i + 1 === masa ? 'selected' : ''}>${m} ${year}</option>`).join('')}</select></label>
      <span class="spacer"></span><button class="btn btn-gold" id="dl-xml" ${ef.invoices.length && !ef.seller_issue ? '' : 'disabled'}>⬇ e-Faktur XML (Coretax import)</button><button class="btn" id="dl-wh">⬇ Bukti potong (Excel)</button></div>
    <div class="alert info">ℹ Prepared from posted journals: every journal crediting PPN Keluaran is one faktur, its revenue lines are the goods / services (with item, quantity and unit when tagged). The XML follows Coretax's bulk import layout (TaxInvoiceBulk); DJP revises the schema and reference codes, so validate the file with the current converter and review every flagged faktur before uploading. Nothing is sent to DJP from here.</div>
    ${ef.seller_issue ? `<div class="alert err">${esc(ef.seller_issue)}</div>` : ''}
    <div class="kpis">
      <div class="kpi static" style="--kpi-accent:var(--s1)"><div class="lbl">Faktur keluaran</div><div class="val">${ef.totals.count}</div><div class="foot"><span>${MONTHS_LONG[masa - 1]} ${year}</span></div></div>
      <div class="kpi static" style="--kpi-accent:var(--s3)"><div class="lbl">DPP</div><div class="val">${money(ef.totals.tax_base)}</div><div class="foot"><span>harga jual</span></div></div>
      <div class="kpi static" style="--kpi-accent:var(--s2)"><div class="lbl">PPN</div><div class="val">${money(ef.totals.vat)}</div><div class="foot"><span>= PPN Keluaran of the month${ef.skipped.length ? ' less returns' : ''}</span></div></div>
      <div class="kpi static" style="--kpi-accent:var(--s4)"><div class="lbl">Need review</div><div class="val">${ef.totals.with_issues}</div><div class="foot"><span>faktur with a flag</span></div></div>
      <div class="kpi static" style="--kpi-accent:var(--s5)"><div class="lbl">Bukti potong</div><div class="val">${wh.totals.count}</div><div class="foot"><span>${money(wh.totals.withheld)} withheld</span></div></div>
    </div>
    <div class="card" style="margin-bottom:16px"><div class="card-head"><h3>Faktur pajak keluaran</h3><span class="sub">Click a row for its goods / services</span></div>
    <div class="table-wrap"><table class="t" id="tx-t"><thead><tr><th>Date</th><th>Journal</th><th>Reference</th><th>Buyer</th><th>NPWP (16)</th><th>Trx code</th><th class="num">Lines</th><th class="num">DPP</th><th class="num">PPN</th><th>Check</th></tr></thead><tbody>
    ${ef.invoices.map((i, n) => `<tr class="clickable" data-i="${n}"><td>${fmtDate(i.date)}</td><td><a href="#/journals/${i.journal_id}">${esc(i.number)}</a></td><td>${esc(i.reference)}</td><td>${esc(i.buyer_name || '')}</td>
      <td class="mono small">${esc(i.buyer_tin || '—')}</td><td title="${esc(i.trx_label)}">${esc(i.trx_code)}</td><td class="num">${i.goods.length}</td><td class="num" data-v="${i.tax_base}">${money(i.tax_base)}</td><td class="num" data-v="${i.vat}">${money(i.vat)}</td><td>${issue(i.issues)}</td></tr>
      <tr class="gd" data-g="${n}" hidden><td></td><td colspan="9"><table class="t"><thead><tr><th>A/B</th><th>Name</th><th>Code</th><th>Unit</th><th class="num">Qty</th><th class="num">Price</th><th class="num">DPP</th><th class="num">DPP nilai lain</th><th class="num">PPN</th></tr></thead><tbody>
      ${i.goods.map((g) => `<tr><td>${g.opt === 'A' ? 'Barang' : 'Jasa'}</td><td>${esc(g.name)}</td><td class="mono small">${esc(g.code)}</td><td class="mono small">${esc(g.unit)}</td><td class="num">${g.qty}</td><td class="num">${money(g.price, { unit: 1 })}</td><td class="num">${money(g.tax_base, { unit: 1 })}</td><td class="num">${money(g.other_tax_base, { unit: 1 })}</td><td class="num">${money(g.vat, { unit: 1 })}</td></tr>`).join('')}</tbody></table></td></tr>`).join('') || '<tr><td colspan="10" class="empty">No output VAT in this masa.</td></tr>'}
    </tbody><tfoot><tr><td colspan="7">Total</td><td class="num" data-v="${ef.totals.tax_base}">${money(ef.totals.tax_base)}</td><td class="num" data-v="${ef.totals.vat}">${money(ef.totals.vat)}</td><td></td></tr></tfoot></table></div>
    ${ef.skipped.length ? `<h4 style="margin:12px 0 6px">Not exported</h4><table class="t"><tbody>${ef.skipped.map((x) => `<tr><td>${fmtDate(x.date)}</td><td>${esc(x.number)}</td><td class="num">${money(x.vat)}</td><td class="small">${esc(x.reason)}</td></tr>`).join('')}</tbody></table>` : ''}</div>
    <div class="card"><div class="card-head"><h3>Bukti potong PPh 23 / 4(2) (e-Bupot)</h3><span class="sub">Tax withheld from suppliers and landlords · create the slips in Coretax from this register</span></div>
    <div class="table-wrap"><table class="t" id="wh-t"><thead><tr><th>Date</th><th>Journal</th><th>Recipient</th><th>NPWP (16)</th><th>Tax</th><th class="num">Rate</th><th class="num">DPP (derived)</th><th class="num">Withheld</th><th>Check</th></tr></thead><tbody>
    ${wh.slips.map((x) => `<tr><td>${fmtDate(x.date)}</td><td><a href="#/journals/${x.journal_id}">${esc(x.number)}</a></td><td>${esc(x.recipient || '—')}</td><td class="mono small">${esc(x.recipient_tin || '—')}</td><td>${esc(x.tax)}${x.tax_code ? ` <span class="dim small">${esc(x.tax_code)}</span>` : ''}</td>
      <td class="num">${x.rate}%</td><td class="num" data-v="${x.tax_base}">${money(x.tax_base)}</td><td class="num" data-v="${x.withheld}">${money(x.withheld)}</td><td>${issue(x.issues)}</td></tr>`).join('') || '<tr><td colspan="9" class="empty">No PPh 23 / 4(2) withheld in this masa.</td></tr>'}
    </tbody><tfoot><tr><td colspan="6">Total</td><td class="num" data-v="${wh.totals.tax_base}">${money(wh.totals.tax_base)}</td><td class="num" data-v="${wh.totals.withheld}">${money(wh.totals.withheld)}</td><td></td></tr></tfoot></table></div></div>`;
    $('#f-masa', box).onchange = (e) => { setQs({ year, tab, month: e.target.value }); render(view); };
    on(box, 'click', 'tr[data-i]', (e, tr) => { if (e.target.closest('a')) return; const g = $(`tr[data-g="${tr.dataset.i}"]`, box); g.hidden = !g.hidden; });
    $('#dl-xml', box).onclick = async () => {
      if (ef.totals.with_issues && !window.confirm(`${ef.totals.with_issues} faktur are flagged for review. Download anyway?`)) return;
      try { await download(`/api/c/${state.cid}/tax/efaktur.xml?year=${year}&month=${masa}`); toast('XML downloaded — validate it before uploading to Coretax', 'ok'); } catch (err) { errToast(err); }
    };
    $('#dl-wh', box).onclick = () => exportXlsx(`bukti-potong-${year}-${String(masa).padStart(2, '0')}`, [{
      name: 'Bukti potong', title: `Daftar bukti potong PPh 23 / 4(2) — masa ${MONTHS_LONG[masa - 1]} ${year}`, subtitle: `NPWP pemotong ${wh.withholder_tin}`,
      columns: [{ label: 'Tanggal' }, { label: 'Jurnal' }, { label: 'Referensi' }, { label: 'Penerima', width: 34 }, { label: 'NPWP penerima' }, { label: 'Jenis pajak' }, { label: 'Kode pajak' }, { label: 'Tarif %' },
        { label: 'DPP', type: 'money' }, { label: 'PPh dipotong', type: 'money' }, { label: 'Catatan', width: 50 }],
      rows: wh.slips.map((x) => [x.date, x.number, x.reference || '', x.recipient || '', x.recipient_tin, x.tax, x.tax_code || '', x.rate, x.tax_base, x.withheld, x.issues.join(' ')]),
    }]);
  } else if (tab === 'pph') {
    const f = d.fiscal;
    const item = (x, sign = 1) => `<tr><td style="padding-left:30px"><span class="mono">${esc(x.code)}</span> ${esc(x.name)}</td><td class="dim small">${esc(x.treatment)}</td><td class="num" data-v="${x.amount * sign}">${money(x.amount * sign)}</td></tr>`;
    box.innerHTML = `
    <div class="grid g4" style="margin-bottom:16px">
      <div class="card"><div class="dim small">Scheme</div><div style="font-weight:650;margin-top:4px">${esc(SCHEMES[d.scheme] || d.scheme)}</div></div>
      <div class="card"><div class="dim small">Taxable income (PKP)</div><div style="font-size:20px;font-weight:700">${money(f.taxable_income)}</div></div>
      <div class="card"><div class="dim small">PPh Badan terutang</div><div style="font-size:20px;font-weight:700">${money(f.tax_due)}</div><div class="small dim">Book current tax expense ${money(f.book_tax_expense)}</div></div>
      <div class="card"><div class="dim small">PPh Pasal 29 kurang / (lebih) bayar</div><div style="font-size:20px;font-weight:700" class="${f.pph29 < 0 ? 'pos' : ''}">${money(f.pph29)}</div></div>
    </div>
    ${year === +today.slice(0, 4) ? '<div class="alert warn">⚠ Tax year in progress — the reconciliation uses year-to-date figures and is an estimate.</div>' : ''}
    <div class="table-wrap"><table class="t" id="tx-t"><thead><tr><th data-w="60">Rekonsiliasi fiskal</th><th>Treatment</th><th class="num">Amount</th></tr></thead><tbody>
      <tr class="subtotal"><td>Laba sebelum pajak menurut laporan keuangan komersial</td><td></td><td class="num" data-v="${f.pbt}">${money(f.pbt)}</td></tr>
      <tr class="section"><td colspan="3">Koreksi fiskal positif (beda tetap)</td></tr>${f.positive.map((x) => item(x)).join('') || '<tr><td colspan="3" class="dim">—</td></tr>'}
      <tr class="section"><td colspan="3">Beda temporer (positif)</td></tr>${f.temporary.map((x) => item(x)).join('') || '<tr><td colspan="3" class="dim">—</td></tr>'}
      <tr class="section"><td colspan="3">Koreksi fiskal negatif (penghasilan final / bukan objek)</td></tr>${f.negative.map((x) => item(x, -1)).join('') || '<tr><td colspan="3" class="dim">—</td></tr>'}
      <tr class="subtotal"><td>Penghasilan neto fiskal</td><td></td><td class="num" data-v="${f.fiscal_income}">${money(f.fiscal_income)}</td></tr>
      <tr class="total"><td>Penghasilan Kena Pajak (dibulatkan ke ribuan penuh)</td><td></td><td class="num" data-v="${f.taxable_income}">${money(f.taxable_income)}</td></tr>
      ${f.calculation.map((c) => `<tr><td>${esc(c.label)}</td><td></td><td class="num" data-v="${c.amount}">${money(c.amount)}</td></tr>`).join('')}
      <tr class="subtotal"><td>PPh Badan terutang</td><td></td><td class="num" data-v="${f.tax_due}">${money(f.tax_due)}</td></tr>
      <tr class="section"><td colspan="3">Kredit pajak</td></tr>${f.credits.map((x) => `<tr><td style="padding-left:30px"><span class="mono">${esc(x.code)}</span> ${esc(x.name)}</td><td></td><td class="num" data-v="${-x.amount}">${money(-x.amount)}</td></tr>`).join('')}
      <tr class="grand"><td>PPh Pasal 29 kurang / (lebih) bayar</td><td></td><td class="num" data-v="${f.pph29}">${money(f.pph29)}</td></tr>
      <tr><td class="dim">Aset pajak tangguhan atas beda temporer tahun berjalan (informasi, PSAK 212)</td><td></td><td class="num dim">${money(f.deferred_tax_asset_movement)}</td></tr>
    </tbody></table></div>`;
  } else {
    const st = state.lookups.settings;
    box.innerHTML = `
    <form class="card" id="setf" style="margin-bottom:16px"><div class="card-head"><h3>Corporate income tax configuration</h3><span class="sub">${can.admin() ? 'Administrator only' : 'Read only'}</span></div>
      <div class="form-grid">
        <label class="span2">PPh Badan scheme<select name="pph_badan_scheme" ${can.admin() ? '' : 'disabled'}>${Object.entries(SCHEMES).map(([k, v]) => `<option value="${k}" ${st.pph_badan_scheme === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        <label>General rate (%)<input name="pph_badan_rate" class="num" value="${esc(st.pph_badan_rate || '22')}" ${can.admin() ? '' : 'disabled'}></label>
        <label>PP 55 final rate (%)<input name="pp55_rate" class="num" value="${esc(st.pp55_rate || '0.5')}" ${can.admin() ? '' : 'disabled'}></label>
      </div>${can.admin() ? '<div class="row" style="margin-top:12px"><span class="spacer"></span><button class="btn btn-gold">Save</button></div>' : ''}</form>
    <div class="card"><div class="card-head"><h3>Tax codes</h3><span class="sub">Used by the automatic journal templates · rate × DPP factor = effective rate</span><div class="right">${can.config() ? '<button class="btn btn-sm" id="add-code">+ Tax code</button>' : ''}</div></div>
    <div class="table-wrap"><table class="t" id="tx-t"><thead><tr><th>Code</th><th data-w="40">Name</th><th>Type</th><th class="num">Rate %</th><th class="num">DPP factor</th><th class="num">Effective %</th><th>GL account</th><th data-w="30">Legal basis</th><th></th></tr></thead><tbody>
    ${d.tax_codes.map((t) => `<tr><td class="mono">${esc(t.code)}</td><td>${esc(t.name)}</td><td>${esc(t.tax_type)}</td><td class="num">${t.rate}</td><td class="num">${(+t.dpp_factor).toFixed(4)}</td><td class="num">${(t.rate * t.dpp_factor).toFixed(2)}</td>
      <td class="small"><span class="mono">${esc(t.account_code || '')}</span> ${esc(t.account_name || '')}</td><td class="small dim">${esc(t.legal_basis || '')}</td><td>${can.config() ? `<button class="btn btn-sm" data-edit="${t.id}">Edit</button>` : ''}</td></tr>`).join('')}
    </tbody></table></div></div>`;
    $('#setf', box).addEventListener('submit', async (e) => {
      e.preventDefault();
      try { await capi('/settings', { method: 'PUT', body: formData(e.target) }); state.lookups = await capi('/lookups'); toast('Tax configuration saved', 'ok'); render(view); } catch (err) { errToast(err); }
    });
    const edit = (t) => modal({
      title: t ? `Edit tax code ${t.code}` : 'New tax code',
      body: `<form id="tf" class="form-grid">${t ? '' : `<label>Code<input name="code" required></label><label>Type<select name="tax_type">${options(['PPN_OUT', 'PPN_IN', 'PPH21', 'PPH22', 'PPH23', 'PPH4_2', 'PPH15', 'PPH26', 'PPH25', 'PPH_BADAN'], 'PPN_OUT')}</select></label>`}
        <label class="full">Name<input name="name" value="${esc(t?.name || '')}" required></label>
        <label>Rate (%)<input name="rate" class="num" value="${t?.rate ?? ''}" required></label><label>DPP factor<input name="dpp_factor" class="num" value="${t?.dpp_factor ?? 1}"></label>
        <label class="span2">GL account<select name="account_id">${options(accountsPostable(), t?.account_id, { label: (a) => `${a.code} · ${a.name}`, empty: '—' })}</select></label>
        <label class="full">Legal basis<input name="legal_basis" value="${esc(t?.legal_basis || '')}"></label>
        <label class="inline"><input type="checkbox" name="is_active" ${!t || t.is_active ? 'checked' : ''}> Active</label></form><div class="form-error" id="tf-err"></div>`,
      foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="tf-save">Save</button>',
      onOpen: (el, close) => {
        $('#tf-save', el).onclick = async () => {
          const f = formData($('#tf', el));
          f.account_id = f.account_id ? +f.account_id : null;
          try {
            if (t) await capi(`/tax-codes/${t.id}`, { method: 'PUT', body: f }); else await capi('/tax-codes', { method: 'POST', body: f });
            state.lookups = await capi('/lookups'); close(); toast('Tax code saved', 'ok'); render(view);
          } catch (err) { $('#tf-err', el).textContent = err.message; }
        };
      },
    });
    on(box, 'click', '[data-edit]', (e, b) => edit(d.tax_codes.find((x) => x.id === +b.dataset.edit)));
    $('#add-code', box)?.addEventListener('click', () => edit(null));
  }
  $('#xls', view).onclick = () => exportXlsx(`Tax-${tab}-${year}`, [tableToSheet($('#tx-t', view), tab.toUpperCase(), `Tax Management — ${state.lookups.company.name}`, `Tahun pajak ${year}`)]);
}

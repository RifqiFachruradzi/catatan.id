import { reset, state, capi, esc, $, on, money, pct, fmtDate, go, qs, setQs, exportXlsx, exportDocx, tableToSheet, printHead, printView,
  checkBadge, todayStr, MONTHS, unitLabel, change, deltaHtml, resizableColumns } from '../core.js';
import { barChart } from '../charts.js';

const TABS = [['bs', 'Balance Sheet'], ['is', 'Income Statement'], ['cf', 'Cash Flow Statement'], ['sce', 'Changes in Equity']];

export async function render(view, { parts }) {
  const tab = parts[0] || 'bs';
  view.innerHTML = `<div class="tabs">${TABS.map(([k, l]) => `<a href="#/fs/${k}" class="${k === tab ? 'on' : ''}">${l}</a>`).join('')}</div><div id="fs"></div>`;
  const box = $('#fs', view);
  ({ bs: balanceSheet, is: incomeStatement, cf: cashFlow, sce: equity }[tab] || balanceSheet)(box);
}

const head = (title, sub, extra = '') => `${printHead(title, sub)}<div class="page-head"><div><h1>${esc(title)}</h1><div class="sub">${sub} · in ${esc(unitLabel())}</div></div>
  <div class="actions">${extra}<button class="btn" data-x="xls">⬇ Excel</button><button class="btn" data-x="doc">⬇ Word</button><button class="btn" data-x="pdf">⎙ PDF</button></div></div>`;

function wireExports(box, name, title, subtitle) {
  // every table of the statement: drag a header edge to resize a column (saved per statement), double-click to reset
  box.querySelectorAll('table.t').forEach((t, n) => resizableColumns(t, `fs:${title}:${n}`));
  on(box, 'click', '[data-x]', (e, b) => {
    const t = $('table.t.stmt', box);
    if (b.dataset.x === 'pdf') return printView();
    if (b.dataset.x === 'xls') return exportXlsx(`${name}`, [tableToSheet(t, title.slice(0, 30), `${title} — ${state.lookups.company.name}`, subtitle)]);
    const sheet = tableToSheet(t, title, title, subtitle);
    exportDocx(name, { title: state.lookups.company.name, subtitle: `${title} — ${subtitle} (dalam Rupiah)`, blocks: [{ type: 'table', columns: sheet.columns.map((c) => c.label), types: sheet.columns.map((c) => c.type),
      rows: sheet.rows.map((r) => r.cells.map((v, i) => sheet.columns[i].type === 'money' && typeof v === 'number' ? v / 100 : v)) }] });
  });
}

const toggle = (id) => `<span class="toggle" data-tg="${id}">▸</span>`;
function wireToggles(box) {
  on(box, 'click', '[data-tg]', (e, t) => {
    const id = t.dataset.tg;
    const rows = box.querySelectorAll(`tr[data-p="${id}"]`);
    const open = t.textContent === '▸';
    rows.forEach((r) => { r.style.display = open ? '' : 'none'; r.classList.toggle('no-export', !open); });
    t.textContent = open ? '▾' : '▸';
  });
  on(box, 'click', '[data-expand]', () => box.querySelectorAll('[data-tg]').forEach((t) => { if (t.textContent === '▸') t.click(); }));
  on(box, 'click', '[data-collapse]', () => box.querySelectorAll('[data-tg]').forEach((t) => { if (t.textContent === '▾') t.click(); }));
}
const acctRow = (pid, a, cols, link) => `<tr class="acct no-export ${link ? 'clickable' : ''}" data-p="${pid}" style="display:none" data-href="${link}"><td></td><td>${a.code ? `<span class="mono">${esc(a.code)}</span> ` : ''}${esc(a.name)}</td><td></td>${cols}</tr>`;

// ======================================================== BALANCE SHEET
async function balanceSheet(box) {
  reset(box);
  const q = qs();
  const today = todayStr();
  const asOf = q.get('as_of') || today;
  const cmp = q.get('compare_to') || `${+asOf.slice(0, 4) - 1}-12-31`;
  const d = await capi(`/balance-sheet?as_of=${asOf}&compare_to=${cmp}`);
  const sub = `As at ${fmtDate(d.as_of)} and ${fmtDate(d.compare_to)}`;
  const glFrom = `${asOf.slice(0, 4)}-01-01`;
  let html = '';
  const line = (l, i) => {
    if (l.subtotal) return `<tr class="subtotal"><td></td><td>${esc(l.label)}</td><td></td><td class="num" data-v="${l.amount}">${money(l.amount)}</td><td class="num" data-v="${l.compare}">${money(l.compare)}</td><td class="num">${deltaHtml(l.amount, l.compare)}</td></tr>`;
    const pid = `l${i}`;
    return `<tr class="${l.accounts.length ? 'clickable' : ''}"><td>${l.accounts.length ? toggle(pid) : ''}</td><td>${esc(l.label)}</td>
      <td>${l.note_no ? `<a class="note-ref" href="#/calk?as_of=${asOf}#note-${l.note_no}">${l.note_no}</a>` : ''}</td>
      <td class="num" data-v="${l.amount}">${money(l.amount)}</td><td class="num" data-v="${l.compare}">${money(l.compare)}</td><td class="num">${deltaHtml(l.amount, l.compare)}</td></tr>
      ${l.accounts.map((a) => acctRow(pid, a, `<td class="num" data-v="${a.amount}">${money(a.amount)}</td><td class="num" data-v="${a.compare}">${money(a.compare)}</td><td></td>`, a.code ? `#/ledger?account=${encodeURIComponent(a.code)}&from=${glFrom}&to=${asOf}` : '')).join('')}`;
  };
  let i = 0;
  const secs = Object.fromEntries(d.sections.map((s) => [s.key, s]));
  const amtRow = (cls, label, v, c, delta) => `<tr class="${cls}"><td></td><td>${label}</td><td></td><td class="num" data-v="${v}">${money(v)}</td><td class="num" data-v="${c}">${money(c)}</td><td class="num">${delta ? deltaHtml(v, c) : ''}</td></tr>`;
  const heading = (label, cls = 'section') => `<tr class="${cls}"><td></td><td colspan="5">${label}</td></tr>`;
  const block = (k) => {
    const s = secs[k];
    html += heading(esc(s.label), 'subsection') + s.lines.map((l) => line(l, i++)).join('') + amtRow('subtotal', `Total ${esc(s.label_id)}`, s.total, s.compare_total);
  };
  const t = d.totals;
  html += heading('ASET');
  block('CA'); block('NCA');
  html += amtRow('total', 'TOTAL ASET', t.assets, t.compare_assets, true);
  html += heading('LIABILITAS DAN EKUITAS');
  block('CL'); block('NCL');
  html += amtRow('total', 'TOTAL LIABILITAS', t.liabilities, t.compare_liabilities, true);
  block('EQ');
  html += amtRow('grand', 'TOTAL LIABILITAS DAN EKUITAS', t.liabilities_equity, t.compare_liabilities_equity, true);

  const rc = d.tb_check;
  const tbLink = `#/tb?from=${asOf.slice(0, 4)}-01-01&to=${asOf}`;
  const diffCell = (v) => `<td class="num ${v ? 'ob-diff-bad' : ''}">${money(v)}</td>`;
  const recHtml = `<div class="card" style="margin-bottom:12px">
    <div class="row" style="justify-content:space-between;align-items:center;margin-bottom:8px">
      <b>Rekonsiliasi dengan Trial Balance</b>
      <a class="btn btn-ghost btn-sm" href="${tbLink}">Lihat di Trial Balance →</a></div>
    ${rc.ok ? `<div class="alert ok">Balance Sheet sama dengan Saldo Akhir Setelah Adj. di Trial Balance per ${fmtDate(d.as_of)} dan ${fmtDate(d.compare_to)} — tidak ada selisih.</div>`
    : `<div class="alert err">Ada perbedaan antara Balance Sheet dan Trial Balance. Periksa baris yang berwarna merah dan daftar akun di bawah.</div>`}
    <table class="t" style="margin-top:8px"><thead><tr><th>Pos</th><th class="num">Balance Sheet ${fmtDate(d.as_of)}</th><th class="num">Trial Balance</th><th class="num">Selisih</th>
      <th class="num">Balance Sheet ${fmtDate(d.compare_to)}</th><th class="num">Trial Balance</th><th class="num">Selisih</th></tr></thead><tbody>
      ${rc.rows.map((r) => `<tr><td>${esc(r.label)}</td><td class="num">${money(r.bs)}</td><td class="num">${money(r.tb)}</td>${diffCell(r.diff)}
        <td class="num">${money(r.compare_bs)}</td><td class="num">${money(r.compare_tb)}</td>${diffCell(r.compare_diff)}</tr>`).join('')}</tbody></table>
    ${rc.missing.length ? `<div style="margin-top:10px"><b class="ob-diff-bad">Akun bersaldo di Trial Balance yang tidak masuk Balance Sheet (${rc.missing.length})</b>
      <table class="t" style="margin-top:6px"><thead><tr><th>Akun</th><th>Penyebab</th><th class="num">${fmtDate(d.as_of)}</th><th class="num">${fmtDate(d.compare_to)}</th></tr></thead><tbody>
      ${rc.missing.map((m) => `<tr class="clickable" data-href="#/coa?q=${encodeURIComponent(m.code)}"><td><span class="mono">${esc(m.code)}</span> ${esc(m.name)}</td><td>${esc(m.reason)}</td>
        <td class="num">${money(m.amount)}</td><td class="num">${money(m.compare)}</td></tr>`).join('')}</tbody></table>
      <div class="dim small" style="margin-top:4px">Klik akun untuk membuka Chart of Accounts dan memperbaiki mapping-nya.</div></div>` : ''}
  </div>`;
  box.innerHTML = `${head('Balance Sheet', sub)}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><label>Compare with<input type="date" id="f-cmp" value="${cmp}"></label>
    <button class="btn btn-primary" id="apply">Apply</button><span class="spacer"></span><button class="btn btn-ghost btn-sm" data-expand>Expand all</button><button class="btn btn-ghost btn-sm" data-collapse>Collapse</button></div>
  <div class="row" style="margin-bottom:10px">${checkBadge(d.balanced, 'Total Aset = Total Liabilitas dan Ekuitas', `Tidak seimbang, selisih ${money(d.difference)}`)}
    <span class="dim small">Saldo Laba sudah termasuk laba (rugi) tahun berjalan dari Laba Rugi — klik baris untuk melihat rincian akun.</span></div>
  <div class="no-export no-print">${recHtml}</div>
  <div class="table-wrap"><table class="t stmt"><thead><tr><th class="no-export" style="width:24px"></th><th data-w="48">Description</th><th>Note</th><th class="num">${fmtDate(d.as_of)}</th><th class="num">${fmtDate(d.compare_to)}</th><th class="num no-export">Change</th></tr></thead><tbody>${html}</tbody></table></div>`;
  wireToggles(box);
  on(box, 'click', 'tr[data-href]', (e, tr) => tr.dataset.href && go(tr.dataset.href));
  $('#apply', box).onclick = () => { setQs({ as_of: $('#f-asof', box).value, compare_to: $('#f-cmp', box).value }); balanceSheet(box); };
  wireExports(box, `Balance-Sheet-${asOf}`, 'Balance Sheet', sub);
}

// ===================================================== INCOME STATEMENT
async function incomeStatement(box) {
  reset(box);
  const q = qs();
  const today = todayStr();
  const mode = q.get('mode') || 'cmp';
  if (mode === 'monthly') return incomeMonthly(box);
  const from = q.get('from') || `${today.slice(0, 4)}-01-01`, to = q.get('to') || today;
  const branch = q.get('branch') || '', cc = q.get('cc') || '';
  const d = await capi(`/income-statement?from=${from}&to=${to}${branch ? `&branch=${branch}` : ''}${cc ? `&cc=${cc}` : ''}`);
  const sub = `For the period ${fmtDate(d.from)} – ${fmtDate(d.to)} · comparative ${fmtDate(d.compare_from)} – ${fmtDate(d.compare_to)}`;
  const L = Object.fromEntries(d.layout.filter((x) => x.key).map((x) => [x.key, x.values]));
  const rev = L.rev.amount || 1;
  let i = 0, html = '';
  // amounts are signed: income +, expense − (shown in brackets); variance > 0 is always favourable
  const cols = (v) => `<td class="num" data-v="${v.amount}">${money(v.amount)}</td><td class="num" data-v="${v.compare}">${money(v.compare)}</td><td class="num">${deltaHtml(v.amount, v.compare)}</td>
    <td class="num" data-v="${v.budget}">${money(v.budget)}</td><td class="num" data-v="${v.amount - v.budget}"><span class="${v.amount < v.budget ? 'neg' : 'pos'}">${money(v.amount - v.budget)}</span></td><td class="num">${pct(v.amount / rev * 100)}</td>`;
  d.layout.forEach((r) => {
    if (r.kind === 'heading') { html += `<tr class="section"><td></td><td colspan="8">${esc(r.label)}</td></tr>`; return; }
    if (r.kind === 'subtotal') { html += `<tr class="${r.key === 'total_ci_after_nci' ? 'grand' : 'total'}"><td></td><td>${esc(r.label)}</td><td></td>${cols(r.values)}</tr>`; return; }
    const pid = `i${i++}`;
    html += `<tr class="${r.accounts.length ? 'clickable' : ''}"><td>${r.accounts.length ? toggle(pid) : ''}</td><td>${esc(r.label)}</td><td></td>${cols(r.values)}</tr>
      ${r.accounts.map((a) => acctRow(pid, a, cols(a.values), `#/ledger?account=${encodeURIComponent(a.code)}&from=${from}&to=${to}`)).join('')}`;
  });

  const P = Object.fromEntries(d.layout.filter((x) => x.key).map((x) => [x.key, x.values.compare]));
  const z = (v) => v || 0;   // no "-0,0%"
  const r = { gross_margin: z(L.gross_profit.amount / rev * 100), cogs_ratio: z(-L.cogs.amount / rev * 100),
    opex_ratio: z(-(L.selling.amount + L.gna.amount) / rev * 100), net_margin: z(L.profit.amount / rev * 100) };
  const card = (l, v, p, inv) => `<div class="card"><div class="dim small">${l}</div><div style="font-size:22px;font-weight:700;margin:4px 0">${pct(v)}</div><div class="small">${p !== undefined ? `PY ${pct(p)} · ${v - p >= 0 === !inv ? '<span class="pos">' : '<span class="neg">'}${v - p >= 0 ? '+' : ''}${(v - p).toFixed(1)} pp</span>` : ''}</div></div>`;
  const pr = P.rev || 1;
  box.innerHTML = `${head('Income Statement', sub)}
  <div class="filters"><div class="seg"><button class="on">Comparative</button><button id="to-monthly">Monthly trend</button></div>
    <label>From<input type="date" id="f-from" value="${from}"></label><label>To<input type="date" id="f-to" value="${to}"></label>
    <label>Branch<select id="f-branch"><option value="">All</option>${state.lookups.branches.map((b) => `<option value="${b.id}" ${String(b.id) === branch ? 'selected' : ''}>${esc(b.name)}</option>`).join('')}</select></label>
    <label>Cost center<select id="f-cc"><option value="">All</option>${state.lookups.cost_centers.map((b) => `<option value="${b.id}" ${String(b.id) === cc ? 'selected' : ''}>${esc(b.code)}</option>`).join('')}</select></label>
    <button class="btn btn-primary" id="apply">Apply</button><span class="spacer"></span><button class="btn btn-ghost btn-sm" data-expand>Expand all</button><button class="btn btn-ghost btn-sm" data-collapse>Collapse</button></div>
  <div class="grid g4" style="margin-bottom:16px">
    ${card('Gross profit margin', r.gross_margin, P.gross_profit / pr * 100)}${card('COGS ratio', r.cogs_ratio, z(-P.cogs / pr * 100), true)}${card('OPEX ratio', r.opex_ratio, z(-(P.selling + P.gna) / pr * 100), true)}${card('Net profit margin', r.net_margin, P.profit / pr * 100)}
  </div>
  ${d.layout_ok ? '' : '<div class="alert err">Laba tahun berjalan di laporan ini tidak sama dengan laba yang masuk ke Saldo Laba di Balance Sheet. Periksa kategori akun di Chart of Accounts.</div>'}
  <div class="dim small" style="margin-bottom:8px">Disajikan sesuai PSAK 118: kategori operasi, investasi, pendanaan dan pajak penghasilan. Angka dalam kurung = beban / pengurang laba. EBIT = Laba sebelum pendanaan dan pajak penghasilan; EBITDA = EBIT + penyusutan dan amortisasi (ukuran kinerja manajemen).</div>
  <div class="table-wrap"><table class="t stmt"><thead><tr><th class="no-export" style="width:24px"></th><th data-w="44">Description</th><th>Note</th><th class="num">Actual</th><th class="num">Prior year</th><th class="num no-export">YoY</th><th class="num">Budget</th><th class="num">Var. vs budget</th><th class="num no-export">% of revenue</th></tr></thead><tbody>${html}</tbody></table></div>`;
  wireToggles(box);
  on(box, 'click', 'tr[data-href]', (e, tr) => go(tr.dataset.href));
  $('#to-monthly', box).onclick = () => { setQs({ mode: 'monthly', year: from.slice(0, 4) }); incomeStatement(box); };
  $('#apply', box).onclick = () => { setQs({ from: $('#f-from', box).value, to: $('#f-to', box).value, branch: $('#f-branch', box).value, cc: $('#f-cc', box).value }); incomeStatement(box); };
  wireExports(box, `Income-Statement-${from}-${to}`, 'Income Statement', sub);
}

async function incomeMonthly(box) {
  reset(box);
  const q = qs();
  const year = +(q.get('year') || todayStr().slice(0, 4));
  const d = await capi(`/income-statement?mode=monthly&year=${year}`);
  const sum = (a) => a.reduce((x, y) => x + y, 0);
  let html = '', i = 0;
  const S = d.summaries;
  const mcols = (arr) => arr.map((v) => `<td class="num" data-v="${v}">${money(v)}</td>`).join('') + `<td class="num" data-v="${sum(arr)}"><b>${money(sum(arr))}</b></td>`;
  d.layout.forEach((r) => {
    if (r.kind === 'heading') { html += `<tr class="section"><td></td><td colspan="14">${esc(r.label)}</td></tr>`; return; }
    if (r.kind === 'subtotal') { html += `<tr class="${r.key === 'total_ci_after_nci' ? 'grand' : 'total'}"><td></td><td>${esc(r.label)}</td>${mcols(r.months)}</tr>`; return; }
    const pid = `m${i++}`;
    html += `<tr><td>${r.accounts.length ? toggle(pid) : ''}</td><td>${esc(r.label)}</td>${mcols(r.months)}</tr>${r.accounts.map((a) => `<tr class="acct no-export" data-p="${pid}" style="display:none"><td></td><td><span class="mono">${esc(a.code)}</span> ${esc(a.name)}</td>${mcols(a.months)}</tr>`).join('')}`;
  });
  const ratio = (label, k) => `<tr class="no-export"><td></td><td class="dim">${label}</td>${S.map((x) => `<td class="num dim">${x.revenue ? pct(x[k] / x.revenue * 100) : '–'}</td>`).join('')}<td class="num dim">${pct(sum(S.map((x) => x[k])) / (sum(S.map((x) => x.revenue)) || 1) * 100)}</td></tr>`;
  html += ratio('Gross margin %', 'gross_profit') + ratio('COGS ratio %', 'cogs') + ratio('OPEX ratio %', 'opex') + ratio('Net margin %', 'net_profit');
  const years = []; for (let y = +todayStr().slice(0, 4); y >= 2025; y--) years.push(y);
  const sub = `Monthly trend for fiscal year ${year}`;
  box.innerHTML = `${head('Income Statement', sub)}
  <div class="filters"><div class="seg"><button id="to-cmp">Comparative</button><button class="on">Monthly trend</button></div>
    <label>Fiscal year<select id="f-year">${years.map((y) => `<option ${y === year ? 'selected' : ''}>${y}</option>`).join('')}</select></label><span class="spacer"></span><button class="btn btn-ghost btn-sm" data-expand>Expand all</button></div>
  <div class="card" style="margin-bottom:16px"><div class="card-head"><h3>Revenue, gross profit and net profit by month</h3></div><div id="mchart"></div></div>
  <div class="table-wrap"><table class="t stmt"><thead><tr><th class="no-export"></th><th data-w="36">Description</th>${MONTHS.map((m) => `<th class="num">${m}</th>`).join('')}<th class="num">Total</th></tr></thead><tbody>${html}</tbody></table></div>`;
  wireToggles(box);
  barChart($('#mchart', box), { labels: MONTHS, series: [{ name: 'Revenue', values: S.map((x) => x.revenue) }, { name: 'Gross profit', values: S.map((x) => x.gross_profit), color: 'var(--s3)' }, { name: 'Net profit', values: S.map((x) => x.net_profit), color: 'var(--s6)' }],
    onClick: (i) => { setQs({ from: `${year}-${String(i + 1).padStart(2, '0')}-01`, to: new Date(Date.UTC(year, i + 1, 0)).toISOString().slice(0, 10) }); incomeStatement(box); } });
  $('#to-cmp', box).onclick = () => { setQs({ from: `${year}-01-01`, to: year === +todayStr().slice(0, 4) ? todayStr() : `${year}-12-31` }); incomeStatement(box); };
  $('#f-year', box).onchange = (e) => { setQs({ mode: 'monthly', year: e.target.value }); incomeMonthly(box); };
  wireExports(box, `Income-Statement-Monthly-${year}`, 'Income Statement (monthly)', sub);
}

// ============================================================ CASH FLOW
async function cashFlow(box) {
  reset(box);
  const q = qs();
  const today = todayStr();
  const from = q.get('from') || `${today.slice(0, 4)}-01-01`, to = q.get('to') || today;
  const d = await capi(`/cash-flow?from=${from}&to=${to}`);
  const c = d.compare;
  const cmap = {};
  if (c) c.sections.forEach((s) => { cmap[`S:${s.key}`] = s.total; s.items.forEach((it) => { cmap[`${s.key}:${it.key}`] = it.amount; }); });
  const sub = `For the period ${fmtDate(from)} – ${fmtDate(to)} · indirect method`;
  let html = '', i = 0;
  d.sections.forEach((s) => {
    html += `<tr class="section"><td></td><td colspan="3">${esc(s.label)}</td></tr>`;
    s.items.forEach((it) => {
      const pid = `c${i++}`;
      html += `<tr><td>${it.accounts.length ? toggle(pid) : ''}</td><td>${esc(it.label)}</td><td class="num" data-v="${it.amount}">${money(it.amount)}</td><td class="num" data-v="${cmap[`${s.key}:${it.key}`] ?? ''}">${c ? money(cmap[`${s.key}:${it.key}`] || 0) : ''}</td></tr>
        ${it.accounts.map((a) => `<tr class="acct no-export clickable" data-p="${pid}" style="display:none" data-href="#/ledger?account=${encodeURIComponent(a.code)}&from=${from}&to=${to}"><td></td><td><span class="mono">${esc(a.code)}</span> ${esc(a.name)}</td><td class="num">${money(a.amount)}</td><td></td></tr>`).join('')}`;
    });
    html += `<tr class="subtotal"><td></td><td>Net cash from ${esc(s.label.toLowerCase())}</td><td class="num" data-v="${s.total}">${money(s.total)}</td><td class="num" data-v="${cmap[`S:${s.key}`] ?? ''}">${c ? money(cmap[`S:${s.key}`]) : ''}</td></tr>`;
  });
  html += `<tr class="total"><td></td><td>NET INCREASE / (DECREASE) IN CASH</td><td class="num" data-v="${d.net_change}">${money(d.net_change)}</td><td class="num" data-v="${c?.net_change ?? ''}">${c ? money(c.net_change) : ''}</td></tr>
    ${d.fx_effect || c?.fx_effect ? `<tr><td></td><td>Effect of exchange rate changes on cash and cash equivalents</td><td class="num" data-v="${d.fx_effect}">${money(d.fx_effect)}</td><td class="num" data-v="${c?.fx_effect ?? ''}">${c ? money(c.fx_effect) : ''}</td></tr>` : ''}
    <tr><td></td><td>Cash and cash equivalents at beginning of period</td><td class="num" data-v="${d.beginning_cash}">${money(d.beginning_cash)}</td><td class="num" data-v="${c?.beginning_cash ?? ''}">${c ? money(c.beginning_cash) : ''}</td></tr>
    <tr class="grand"><td></td><td>CASH AND CASH EQUIVALENTS AT END OF PERIOD</td><td class="num" data-v="${d.ending_cash}">${money(d.ending_cash)}</td><td class="num" data-v="${c?.ending_cash ?? ''}">${c ? money(c.ending_cash) : ''}</td></tr>`;
  box.innerHTML = `${head('Cash Flow Statement', sub)}
  <div class="filters"><label>From<input type="date" id="f-from" value="${from}"></label><label>To<input type="date" id="f-to" value="${to}"></label><button class="btn btn-primary" id="apply">Apply</button><span class="spacer"></span><button class="btn btn-ghost btn-sm" data-expand>Expand all</button></div>
  <div class="row" style="margin-bottom:10px">${checkBadge(d.reconciled, `Ending cash reconciles to Balance Sheet cash (${money(d.ending_cash_bs)})`, `Does not reconcile to Balance Sheet cash (${money(d.ending_cash_bs)})`)}</div>
  <div class="table-wrap"><table class="t stmt"><thead><tr><th class="no-export" style="width:24px"></th><th data-w="56">Description</th><th class="num">${fmtDate(from)} – ${fmtDate(to)}</th><th class="num">${c ? `${fmtDate(c.from)} – ${fmtDate(c.to)}` : 'Prior period'}</th></tr></thead><tbody>${html}</tbody></table></div>
  <div class="card" style="margin-top:16px"><div class="card-head"><h3>Cash &amp; cash equivalents by account</h3></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Account</th><th class="num">Beginning</th><th class="num">Ending</th><th class="num">Change</th></tr></thead><tbody>
    ${d.cash_accounts.map((a) => `<tr class="clickable" data-href="#/ledger?account=${encodeURIComponent(a.code)}&from=${from}&to=${to}"><td><span class="mono">${esc(a.code)}</span> ${esc(a.name)}</td><td class="num">${money(a.beginning)}</td><td class="num">${money(a.ending)}</td><td class="num">${money(a.ending - a.beginning)}</td></tr>`).join('')}
    </tbody></table></div></div>`;
  wireToggles(box);
  on(box, 'click', '[data-href]', (e, tr) => go(tr.dataset.href));
  $('#apply', box).onclick = () => { setQs({ from: $('#f-from', box).value, to: $('#f-to', box).value }); cashFlow(box); };
  wireExports(box, `Cash-Flow-${from}-${to}`, 'Cash Flow Statement', sub);
}

// ===================================================== CHANGES IN EQUITY
async function equity(box) {
  reset(box);
  const q = qs();
  const today = todayStr();
  const from = q.get('from') || `${today.slice(0, 4)}-01-01`, to = q.get('to') || today;
  const d = await capi(`/equity?from=${from}&to=${to}`);
  const sub = `For the period ${fmtDate(from)} – ${fmtDate(to)}`;
  const html = d.rows.map((r) => `<tr class="${r.key === 'beginning' ? 'subtotal' : r.key === 'ending' ? 'grand' : ''}"><td>${esc(r.label)}</td>${d.columns.map((c) => `<td class="num" data-v="${r[c.key]}">${money(r[c.key])}</td>`).join('')}<td class="num" data-v="${r.total}"><b>${money(r.total)}</b></td></tr>`).join('');
  box.innerHTML = `${head('Statement of Changes in Equity', sub)}
  <div class="filters"><label>From<input type="date" id="f-from" value="${from}"></label><label>To<input type="date" id="f-to" value="${to}"></label><button class="btn btn-primary" id="apply">Apply</button></div>
  <div class="row" style="margin-bottom:10px">${checkBadge(d.ties_to_bs, 'Ending equity agrees to the Balance Sheet', 'Ending equity does NOT agree to the Balance Sheet')}</div>
  <div class="table-wrap"><table class="t stmt"><thead><tr><th data-w="40">Description</th>${d.columns.map((c) => `<th class="num">${esc(c.label)}</th>`).join('')}<th class="num">Total equity</th></tr></thead><tbody>${html}</tbody></table></div>`;
  $('#apply', box).onclick = () => { setQs({ from: $('#f-from', box).value, to: $('#f-to', box).value }); equity(box); };
  wireExports(box, `Changes-in-Equity-${from}-${to}`, 'Statement of Changes in Equity', sub);
}

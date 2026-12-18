import { reset, state, capi, esc, $, on, money, pct, fmtDate, go, qs, setQs, exportXlsx, exportDocx, tableToSheet, printHead, printView,
  checkBadge, todayStr, MONTHS, unitLabel, change, deltaHtml } from '../core.js';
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
    const pid = `l${i}`;
    return `<tr class="${l.accounts.length ? 'clickable' : ''}"><td>${l.accounts.length ? toggle(pid) : ''}</td><td>${esc(l.label)} <span class="dim small">· ${esc(l.label_id)}</span></td>
      <td>${l.note_no ? `<a class="note-ref" href="#/calk?as_of=${asOf}#note-${l.note_no}">${l.note_no}</a>` : ''}</td>
      <td class="num" data-v="${l.amount}">${money(l.amount)}</td><td class="num" data-v="${l.compare}">${money(l.compare)}</td><td class="num">${deltaHtml(l.amount, l.compare)}</td></tr>
      ${l.accounts.map((a) => acctRow(pid, a, `<td class="num" data-v="${a.amount}">${money(a.amount)}</td><td class="num" data-v="${a.compare}">${money(a.compare)}</td><td></td>`, a.code ? `#/ledger?account=${encodeURIComponent(a.code)}&from=${glFrom}&to=${asOf}` : '')).join('')}`;
  };
  let i = 0;
  const secs = Object.fromEntries(d.sections.map((s) => [s.key, s]));
  const block = (keys, totalLabel, tot, ctot) => {
    keys.forEach((k) => {
      const s = secs[k];
      html += `<tr class="section"><td></td><td colspan="5">${esc(s.label)} · ${esc(s.label_id)}</td></tr>${s.lines.map((l) => line(l, i++)).join('')}
        <tr class="subtotal"><td></td><td>Total ${esc(s.label)}</td><td></td><td class="num" data-v="${s.total}">${money(s.total)}</td><td class="num" data-v="${s.compare_total}">${money(s.compare_total)}</td><td></td></tr>`;
    });
    html += `<tr class="total"><td></td><td>${totalLabel}</td><td></td><td class="num" data-v="${tot}">${money(tot)}</td><td class="num" data-v="${ctot}">${money(ctot)}</td><td class="num">${deltaHtml(tot, ctot)}</td></tr>`;
  };
  const t = d.totals;
  block(['CA', 'NCA'], 'TOTAL ASSETS', t.assets, t.compare_assets);
  block(['CL', 'NCL'], 'TOTAL LIABILITIES', t.liabilities, t.compare_liabilities);
  block(['EQ'], 'TOTAL EQUITY', t.equity, t.compare_equity);
  html += `<tr class="grand"><td></td><td>TOTAL LIABILITIES &amp; EQUITY</td><td></td><td class="num" data-v="${t.liabilities_equity}">${money(t.liabilities_equity)}</td><td class="num" data-v="${t.compare_liabilities_equity}">${money(t.compare_liabilities_equity)}</td><td></td></tr>`;

  box.innerHTML = `${head('Balance Sheet', sub)}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><label>Compare with<input type="date" id="f-cmp" value="${cmp}"></label>
    <button class="btn btn-primary" id="apply">Apply</button><span class="spacer"></span><button class="btn btn-ghost btn-sm" data-expand>Expand all</button><button class="btn btn-ghost btn-sm" data-collapse>Collapse</button></div>
  <div class="row" style="margin-bottom:10px">${checkBadge(d.balanced, 'Total Assets = Total Liabilities + Equity', `Out of balance by ${money(d.difference)}`)}
    <span class="dim small">Retained earnings and current-year profit are derived from the P&amp;L — net income is always linked to equity.</span></div>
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
  const S = d.summary, P = d.compare_summary, B = d.budget_summary, rev = S.revenue || 1;
  const sub = `For the period ${fmtDate(d.from)} – ${fmtDate(d.to)} · comparative ${fmtDate(d.compare_from)} – ${fmtDate(d.compare_to)}`;
  const secs = Object.fromEntries(d.sections.map((s) => [s.key, s]));
  let i = 0, html = '';
  const cols = (cur, prv, bud, isExp) => `<td class="num" data-v="${cur}">${money(cur)}</td><td class="num" data-v="${prv}">${money(prv)}</td><td class="num">${deltaHtml(cur, prv, { invert: isExp })}</td>
    <td class="num" data-v="${bud}">${money(bud)}</td><td class="num" data-v="${cur - bud}"><span class="${(isExp ? cur > bud : cur < bud) ? 'neg' : 'pos'}">${money(cur - bud)}</span></td><td class="num">${pct(cur / rev * 100)}</td>`;
  const section = (k, isExp) => {
    const s = secs[k];
    if (!s) return;
    html += `<tr class="section"><td></td><td colspan="8">${esc(s.label)} · ${esc(s.label_id)}</td></tr>`;
    s.lines.forEach((l) => {
      const pid = `i${i++}`;
      html += `<tr><td>${toggle(pid)}</td><td>${esc(l.label)}</td><td>${l.note_no ? `<a class="note-ref" href="#/calk?as_of=${to}#note-${l.note_no}">${l.note_no}</a>` : ''}</td>${cols(l.amount, l.compare, l.budget, isExp)}</tr>
        ${l.accounts.map((a) => acctRow(pid, a, cols(a.amount, a.compare, a.budget, isExp), `#/ledger?account=${encodeURIComponent(a.code)}&from=${from}&to=${to}`)).join('')}`;
    });
    html += `<tr class="subtotal"><td></td><td>Total ${esc(s.label)}</td><td></td>${cols(s.total, s.compare_total, s.budget_total, isExp)}</tr>`;
  };
  const sumRow = (label, k, cls = 'total') => `<tr class="${cls}"><td></td><td>${label}</td><td></td>${cols(S[k], P[k], B[k], false)}</tr>`;
  section('REV'); section('COGS', true); html += sumRow('GROSS PROFIT', 'gross_profit');
  section('OPEX', true); html += sumRow('OPERATING PROFIT', 'operating_profit');
  section('OI'); section('OE', true); html += sumRow('PROFIT BEFORE TAX', 'pbt');
  section('TAX', true); html += sumRow('NET PROFIT AFTER TAX', 'net_profit', 'grand');

  const r = d.ratios;
  const card = (l, v, p, inv) => `<div class="card"><div class="dim small">${l}</div><div style="font-size:22px;font-weight:700;margin:4px 0">${pct(v)}</div><div class="small">${p !== undefined ? `PY ${pct(p)} · ${v - p >= 0 === !inv ? '<span class="pos">' : '<span class="neg">'}${v - p >= 0 ? '+' : ''}${(v - p).toFixed(1)} pp</span>` : ''}</div></div>`;
  const pr = P.revenue || 1;
  box.innerHTML = `${head('Income Statement', sub)}
  <div class="filters"><div class="seg"><button class="on">Comparative</button><button id="to-monthly">Monthly trend</button></div>
    <label>From<input type="date" id="f-from" value="${from}"></label><label>To<input type="date" id="f-to" value="${to}"></label>
    <label>Branch<select id="f-branch"><option value="">All</option>${state.lookups.branches.map((b) => `<option value="${b.id}" ${String(b.id) === branch ? 'selected' : ''}>${esc(b.name)}</option>`).join('')}</select></label>
    <label>Cost center<select id="f-cc"><option value="">All</option>${state.lookups.cost_centers.map((b) => `<option value="${b.id}" ${String(b.id) === cc ? 'selected' : ''}>${esc(b.code)}</option>`).join('')}</select></label>
    <button class="btn btn-primary" id="apply">Apply</button><span class="spacer"></span><button class="btn btn-ghost btn-sm" data-expand>Expand all</button><button class="btn btn-ghost btn-sm" data-collapse>Collapse</button></div>
  <div class="grid g4" style="margin-bottom:16px">
    ${card('Gross profit margin', r.gross_margin, P.gross_profit / pr * 100)}${card('COGS ratio', r.cogs_ratio, P.cogs / pr * 100, true)}${card('OPEX ratio', r.opex_ratio, P.opex / pr * 100, true)}${card('Net profit margin', r.net_margin, P.net_profit / pr * 100)}
  </div>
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
  const secRow = (k) => {
    const s = d.sections.find((x) => x.key === k);
    html += `<tr class="section"><td></td><td colspan="14">${esc(s.label)}</td></tr>`;
    s.lines.forEach((l) => {
      const pid = `m${i++}`;
      html += `<tr><td>${toggle(pid)}</td><td>${esc(l.label)}</td>${mcols(l.months)}</tr>${l.accounts.map((a) => `<tr class="acct no-export" data-p="${pid}" style="display:none"><td></td><td><span class="mono">${esc(a.code)}</span> ${esc(a.name)}</td>${mcols(a.months)}</tr>`).join('')}`;
    });
  };
  const tot = (label, k, cls = 'total') => { html += `<tr class="${cls}"><td></td><td>${label}</td>${mcols(S.map((x) => x[k]))}</tr>`; };
  secRow('REV'); secRow('COGS'); tot('GROSS PROFIT', 'gross_profit'); secRow('OPEX'); tot('OPERATING PROFIT', 'operating_profit');
  secRow('OI'); secRow('OE'); tot('PROFIT BEFORE TAX', 'pbt'); secRow('TAX'); tot('NET PROFIT AFTER TAX', 'net_profit', 'grand');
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

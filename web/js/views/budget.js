import { reset, state, capi, esc, $, $$, on, can, money, pct, qs, setQs, toast, errToast, MONTHS, todayStr, exportXlsx, tableToSheet, printHead, printView, confirmDialog } from '../core.js';
import { barChart } from '../charts.js';

const CAT = { REVENUE: 'Revenue', COGS: 'Cost of Goods Sold', OPEX: 'Operating Expenses', OTHER_INCOME: 'Other Income', OTHER_EXPENSE: 'Other Expenses', TAX_EXPENSE: 'Income Tax' };
const INCOME = new Set(['REVENUE', 'OTHER_INCOME']);

export async function render(view) {
  reset(view);
  const q = qs();
  const today = todayStr();
  const year = +(q.get('year') || today.slice(0, 4));
  const mode = q.get('mode') || 'bva';
  const d = await capi(`/budget?year=${year}`);
  const cutoff = year < +today.slice(0, 4) ? 12 : year > +today.slice(0, 4) ? 0 : +today.slice(5, 7);
  const sum = (a, n = 12) => a.slice(0, n).reduce((x, y) => x + y, 0);
  const years = []; for (let y = +today.slice(0, 4) + 1; y >= 2025; y--) years.push(y);
  view.innerHTML = `
  ${printHead('Budget vs Actual', `Fiscal year ${year}`)}
  <div class="page-head"><div><h1>Budget &amp; Forecast</h1><div class="sub">Fiscal year ${year} · actuals through ${cutoff ? MONTHS[cutoff - 1] : '—'} · forecast = actual YTD + remaining budget</div></div>
    <div class="actions"><button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="filters"><div class="seg" id="mode"><button data-m="bva" class="${mode === 'bva' ? 'on' : ''}">Budget vs Actual</button>${can.write() ? `<button data-m="edit" class="${mode === 'edit' ? 'on' : ''}">Edit budget</button>` : ''}</div>
    <label>Fiscal year<select id="f-year">${years.map((y) => `<option ${y === year ? 'selected' : ''}>${y}</option>`).join('')}</select></label></div>
  <div id="body"></div>`;
  on($('#mode', view), 'click', 'button', (e, b) => { setQs({ year, mode: b.dataset.m }); render(view); });
  $('#f-year', view).onchange = (e) => { setQs({ year: e.target.value, mode }); render(view); };
  $('#pdf', view).onclick = printView;
  const body = $('#body', view);

  if (mode === 'edit') return editGrid(body, d, year, view);

  // ---------- budget vs actual
  const groups = Object.keys(CAT).map((cat) => ({ cat, rows: d.accounts.filter((a) => a.category === cat && (sum(a.budget) || sum(a.actual))) })).filter((g) => g.rows.length);
  const tot = (cat, key, n) => d.accounts.filter((a) => a.category === cat).reduce((x, a) => x + sum(a[key], n), 0);
  const np = (key, n) => ['REVENUE', 'OTHER_INCOME'].reduce((x, c) => x + tot(c, key, n), 0) - ['COGS', 'OPEX', 'OTHER_EXPENSE', 'TAX_EXPENSE'].reduce((x, c) => x + tot(c, key, n), 0);
  const row = (label, bY, aY, bF, fc, income, cls = '') => {
    const v = aY - bY, good = income ? v >= 0 : v <= 0;
    return `<tr class="${cls}"><td>${label}</td><td class="num" data-v="${bY}">${money(bY)}</td><td class="num" data-v="${aY}">${money(aY)}</td>
      <td class="num" data-v="${v}"><span class="${good ? 'pos' : 'neg'}">${money(v)}</span></td><td class="num">${bY ? pct(aY / bY * 100) : '–'}</td>
      <td class="num" data-v="${bF}">${money(bF)}</td><td class="num" data-v="${fc}">${money(fc)}</td><td class="num" data-v="${fc - bF}"><span class="${(income ? fc >= bF : fc <= bF) ? 'pos' : 'neg'}">${money(fc - bF)}</span></td></tr>`;
  };
  let html = '';
  groups.forEach((g) => {
    const inc = INCOME.has(g.cat);
    html += `<tr class="section"><td colspan="8">${CAT[g.cat]}</td></tr>`;
    g.rows.forEach((a) => {
      const fc = sum(a.actual, cutoff) + a.budget.slice(cutoff).reduce((x, y) => x + y, 0);
      html += row(`<span class="mono">${esc(a.code)}</span> ${esc(a.name)}`, sum(a.budget, cutoff), sum(a.actual, cutoff), sum(a.budget), fc, inc);
    });
    const fcT = tot(g.cat, 'actual', cutoff) + d.accounts.filter((a) => a.category === g.cat).reduce((x, a) => x + a.budget.slice(cutoff).reduce((p, y) => p + y, 0), 0);
    html += row(`Total ${CAT[g.cat]}`, tot(g.cat, 'budget', cutoff), tot(g.cat, 'actual', cutoff), tot(g.cat, 'budget', 12), fcT, inc, 'subtotal');
  });
  const npFc = np('actual', cutoff) + (np('budget', 12) - np('budget', cutoff));
  html += row('NET PROFIT', np('budget', cutoff), np('actual', cutoff), np('budget', 12), npFc, true, 'grand');
  const revB = tot('REVENUE', 'budget', cutoff), revA = tot('REVENUE', 'actual', cutoff);
  body.innerHTML = `
  <div class="grid g4" style="margin-bottom:16px">
    <div class="card"><div class="dim small">Revenue YTD vs budget</div><div style="font-size:20px;font-weight:700">${pct(revA / (revB || 1) * 100)}</div><div class="small dim">${money(revA)} / ${money(revB)}</div></div>
    <div class="card"><div class="dim small">Net profit YTD vs budget</div><div style="font-size:20px;font-weight:700">${pct(np('actual', cutoff) / (np('budget', cutoff) || 1) * 100)}</div><div class="small dim">${money(np('actual', cutoff))} / ${money(np('budget', cutoff))}</div></div>
    <div class="card"><div class="dim small">Full-year revenue forecast</div><div style="font-size:20px;font-weight:700">${money(revA + tot('REVENUE', 'budget', 12) - revB)}</div><div class="small dim">budget ${money(tot('REVENUE', 'budget', 12))}</div></div>
    <div class="card"><div class="dim small">Full-year net profit forecast</div><div style="font-size:20px;font-weight:700">${money(npFc)}</div><div class="small dim">budget ${money(np('budget', 12))}</div></div>
  </div>
  <div class="card" style="margin-bottom:16px"><div class="card-head"><h3>Monthly net profit: actual vs budget</h3></div><div id="bchart"></div></div>
  <div class="table-wrap"><table class="t" id="bva"><thead><tr><th data-w="44">Account</th><th class="num">Budget YTD</th><th class="num">Actual YTD</th><th class="num">Variance</th><th class="num">Achievement</th><th class="num">Budget FY</th><th class="num">Forecast FY</th><th class="num">Forecast vs budget</th></tr></thead><tbody>${html}</tbody></table></div>`;
  const npM = (key) => MONTHS.map((_, i) => d.accounts.reduce((x, a) => x + (INCOME.has(a.category) ? 1 : -1) * a[key][i], 0));
  barChart($('#bchart', body), { labels: MONTHS, series: [{ name: 'Actual', values: npM('actual').map((v, i) => (i < cutoff ? v : null)), color: 'var(--s6)' }, { name: 'Budget', values: npM('budget'), color: 'var(--s4)' }] });
  $('#xls', view).onclick = () => exportXlsx(`Budget-vs-Actual-${year}`, [tableToSheet($('#bva', view), 'Budget vs Actual', `Budget vs Actual — ${state.lookups.company.name}`, `FY ${year}, actuals through ${cutoff ? MONTHS[cutoff - 1] : '-'}`)]);
}

function editGrid(body, d, year, view) {
  const fmt = (v) => (v / 100).toFixed(0);
  body.innerHTML = `
  <div class="alert info">ℹ Enter budgets in Rupiah on the account's normal side (revenue and expenses as positive amounts). Changes are saved together and recorded in the audit trail.</div>
  <div class="row" style="margin-bottom:10px"><label class="inline">Generate from prior-year actuals × growth <input id="g" class="num" value="10" style="width:70px">%</label><button class="btn btn-sm" id="gen">Generate</button><span class="spacer"></span><button class="btn btn-gold" id="save">Save budget</button></div>
  <div class="table-wrap tall"><table class="t je-lines" id="bud"><thead><tr><th>Account</th>${MONTHS.map((m) => `<th class="num">${m}</th>`).join('')}<th class="num">Total</th></tr></thead><tbody>
  ${d.accounts.map((a) => `<tr data-a="${a.id}"><td style="white-space:nowrap"><span class="mono">${esc(a.code)}</span> ${esc(a.name)}</td>${a.budget.map((v, i) => `<td><input class="num" data-m="${i + 1}" value="${fmt(v)}" style="width:110px"></td>`).join('')}<td class="num tot"></td></tr>`).join('')}
  </tbody></table></div>`;
  const recalc = () => $$('tr[data-a]', body).forEach((tr) => { $('.tot', tr).textContent = money($$('input', tr).reduce((x, i) => x + (Number(i.value) || 0), 0) * 100); });
  recalc();
  body.addEventListener('input', recalc);
  $('#gen', body).onclick = async () => {
    if (!await confirmDialog('Generate budget', `Overwrite the grid with ${year - 1} actuals × (1 + growth)?`, { okText: 'Generate' })) return;
    const prev = await capi(`/budget?year=${year - 1}`);
    const g = 1 + Number($('#g', body).value || 0) / 100;
    const byId = Object.fromEntries(prev.accounts.map((a) => [a.id, a.actual]));
    $$('tr[data-a]', body).forEach((tr) => {
      const act = byId[tr.dataset.a] || Array(12).fill(0);
      $$('input', tr).forEach((inp, i) => { inp.value = Math.round(act[i] * g / 100 / 100000) * 100000; });
    });
    recalc();
  };
  $('#save', body).onclick = async () => {
    const cells = [];
    $$('tr[data-a]', body).forEach((tr) => $$('input', tr).forEach((inp) => cells.push({ account_id: +tr.dataset.a, month: +inp.dataset.m, amount: Number(inp.value) || 0 })));
    try { const r = await capi('/budget', { method: 'PUT', body: { year, cells } }); toast(`${r.saved} budget cells saved`, 'ok'); setQs({ year, mode: 'bva' }); render(view); } catch (err) { errToast(err); }
  };
  $('#xls', view).onclick = () => exportXlsx(`Budget-${year}`, [{ name: `Budget ${year}`, title: `Budget ${year} — ${state.lookups.company.name}`,
    columns: [{ label: 'Code' }, { label: 'Account', width: 36 }, ...MONTHS.map((m) => ({ label: m, type: 'money' })), { label: 'Total', type: 'money' }],
    rows: d.accounts.map((a) => [a.code, a.name, ...a.budget, a.budget.reduce((x, y) => x + y, 0)]) }]);
}

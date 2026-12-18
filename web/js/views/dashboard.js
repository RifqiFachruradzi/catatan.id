import { state, capi, esc, compact, money, pct, deltaHtml, change, MONTHS, MONTHS_LONG, monthEnd, go, qs, setQs,
  options, exportXlsx, printView, printHead, ratioStatus, ratioFmt, checkBadge, todayStr, $, on } from '../core.js';
import { lineChart, barChart, donutChart, sparkline, SERIES } from '../charts.js';

const KPI_DEFS = [
  ['revenue', 'Total Revenue', 'var(--s1)', 'revenue', 'is'],
  ['gross_profit', 'Gross Profit', 'var(--s3)', 'gross_profit', 'is'],
  ['ebitda', 'EBITDA', 'var(--s7)', 'ebitda', 'is'],
  ['operating_profit', 'Operating Profit', 'var(--s4)', null, 'is'],
  ['net_profit', 'Net Profit', 'var(--good)', 'net_profit', 'is'],
  ['total_assets', 'Total Assets', 'var(--s1)', 'assets', 'bs'],
  ['total_liabilities', 'Total Liabilities', 'var(--s2)', 'liabilities', 'bs', true],
  ['total_equity', 'Total Equity', 'var(--s3)', 'equity', 'bs'],
  ['cash', 'Cash Balance', 'var(--gold)', 'cash', 'cf'],
];

export async function render(view) {
  const q = qs();
  const today = todayStr();
  const cy = +today.slice(0, 4);
  const year = +(q.get('year') || cy);
  const fm = +(q.get('from_m') || 1);
  const tm = +(q.get('to_m') || (year === cy ? +today.slice(5, 7) : 12));
  const branch = q.get('branch') || '';
  const years = []; for (let y = cy; y >= 2025; y--) years.push(y);

  view.innerHTML = `
  ${printHead('Financial Dashboard', `${MONTHS_LONG[fm - 1]} – ${MONTHS_LONG[tm - 1]} ${year}`)}
  <div class="page-head"><div><h1>Financial Dashboard</h1><div class="sub">Management overview · ${esc(MONTHS_LONG[fm - 1])} – ${esc(MONTHS_LONG[tm - 1])} ${year} vs same period ${year - 1}</div></div>
    <div class="actions"><button class="btn" id="dl-xlsx">⬇ Excel</button><button class="btn" id="dl-pdf">⎙ PDF</button></div></div>
  <div class="filters">
    <label>Fiscal year<select id="f-year">${options(years, year)}</select></label>
    <label>From<select id="f-from">${MONTHS.map((m, i) => `<option value="${i + 1}" ${i + 1 === fm ? 'selected' : ''}>${m}</option>`).join('')}</select></label>
    <label>To<select id="f-to">${MONTHS.map((m, i) => `<option value="${i + 1}" ${i + 1 === tm ? 'selected' : ''}>${m}</option>`).join('')}</select></label>
    <label>Branch<select id="f-branch">${options(state.lookups.branches, branch, { empty: 'All branches' })}</select></label>
    <div class="seg" id="presets">
      <button data-p="ytd">YTD</button><button data-p="mtd">This month</button><button data-p="q1">Q1</button><button data-p="q2">Q2</button><button data-p="q3">Q3</button><button data-p="q4">Q4</button><button data-p="fy">Full year</button>
    </div>
  </div>
  <div id="dash-body"><div class="empty">Loading dashboard…</div></div>`;

  const apply = (p) => { setQs({ year: p.year ?? year, from_m: p.from_m ?? fm, to_m: p.to_m ?? tm, branch: p.branch ?? branch }); render(view); };
  $('#f-year', view).onchange = (e) => apply({ year: e.target.value, from_m: 1, to_m: +e.target.value === cy ? +today.slice(5, 7) : 12 });
  $('#f-from', view).onchange = (e) => apply({ from_m: e.target.value, to_m: Math.max(+e.target.value, tm) });
  $('#f-to', view).onchange = (e) => apply({ to_m: e.target.value, from_m: Math.min(+e.target.value, fm) });
  $('#f-branch', view).onchange = (e) => apply({ branch: e.target.value });
  on($('#presets', view), 'click', 'button', (e, b) => {
    const cur = year === cy ? +today.slice(5, 7) : 12;
    const map = { ytd: [1, cur], mtd: [cur, cur], q1: [1, 3], q2: [4, 6], q3: [7, 9], q4: [10, 12], fy: [1, 12] };
    const [a, z] = map[b.dataset.p];
    apply({ from_m: a, to_m: z });
  });

  const d = await capi(`/dashboard?year=${year}&from_m=${fm}&to_m=${tm}${branch ? `&branch=${branch}` : ''}`);
  const body = $('#dash-body', view);
  const curM = year === cy ? +today.slice(5, 7) : 12;
  const mask = (arr, futureNull = true) => arr.map((v, i) => (futureNull && i + 1 > curM ? null : v));
  const labels = MONTHS;
  const monthRange = (i) => `from=${year}-${String(i + 1).padStart(2, '0')}-01&to=${monthEnd(year, i + 1)}`;
  const isLink = `#/fs/is?from=${d.from}&to=${d.to}`;
  const bsLink = `#/fs/bs?as_of=${d.to > today ? today : d.to}`;

  const kpiHtml = KPI_DEFS.map(([key, label, color, spark, target, invert]) => {
    const [cur, prev] = d.kpis[key];
    const s = spark ? sparkline(mask(d.monthly[spark]), color) : '';
    const margin = ['gross_profit', 'operating_profit', 'net_profit', 'ebitda'].includes(key) && d.kpis.revenue[0]
      ? `<span>${pct(cur / d.kpis.revenue[0] * 100)} margin</span>` : '';
    return `<div class="kpi" style="--kpi-accent:${color}" data-target="${target}" data-key="${key}" tabindex="0" title="Click to drill down">
      <div class="lbl">${esc(label)}</div><div class="val">${compact(cur)}</div>
      <div class="foot">${deltaHtml(cur, prev, { invert })}<span>vs ${compact(prev)}</span>${margin}</div>${s}</div>`;
  }).join('');

  const pendingAlert = d.pending ? `<div class="alert warn">⏳ <span><b>${d.pending}</b> journal(s) are awaiting approval and are not yet reflected in these figures.</span><a class="spacer"></a><a href="#/journals?status=SUBMITTED">Review approvals →</a></div>` : '';
  const mom = d.mom;
  const momRows = mom ? [['Revenue', 'revenue'], ['Gross Profit', 'gross_profit'], ['Operating Profit', 'operating_profit'], ['EBITDA', 'ebitda'], ['Net Profit', 'net_profit']]
    .map(([l, k]) => `<tr><td>${l}</td><td class="num" data-v="${mom.current[k]}">${money(mom.current[k])}</td><td class="num" data-v="${mom.previous[k]}">${money(mom.previous[k])}</td><td class="num">${deltaHtml(mom.current[k], mom.previous[k])}</td></tr>`).join('') : '';
  const prevMonthName = mom ? (mom.month > 1 ? MONTHS[mom.month - 2] : `${MONTHS[11]} ${year - 1}`) : '';

  const s = d.summary, ps = d.compare_summary;
  body.innerHTML = `
  ${pendingAlert}
  <div class="row" style="margin-bottom:12px">${checkBadge(d.balanced, 'Balance Sheet balanced', 'Balance Sheet NOT balanced')}
    <span class="dim small">Figures from posted journals only · General Ledger is the single source of truth · Amounts in Rupiah</span></div>
  <div class="kpis">${kpiHtml}</div>
  <div class="grid g2">
    <div class="card"><div class="card-head"><h3>Revenue vs Expenses</h3><span class="sub">Monthly · click a month for its journals</span></div><div id="c-revexp"></div></div>
    <div class="card"><div class="card-head"><h3>Monthly Revenue Trend</h3><span class="sub">${year} vs ${year - 1} · click to drill into revenue ledger</span></div><div id="c-rev"></div></div>
    <div class="card"><div class="card-head"><h3>Gross Profit Trend</h3><span class="sub">${year} vs ${year - 1}</span></div><div id="c-gp"></div></div>
    <div class="card"><div class="card-head"><h3>Net Profit Trend</h3><span class="sub">${year} vs ${year - 1}</span></div><div id="c-np"></div></div>
    <div class="card"><div class="card-head"><h3>COGS vs OPEX Composition</h3><span class="sub">Selected period · click a slice</span></div><div id="c-cost"></div></div>
    <div class="card"><div class="card-head"><h3>Asset Composition</h3><span class="sub">As at ${esc(d.to > today ? today : d.to)}</span></div><div id="c-assets"></div></div>
    <div class="card"><div class="card-head"><h3>Liabilities vs Equity</h3><span class="sub">Month-end balances ${year}</span></div><div id="c-le"></div></div>
    <div class="card"><div class="card-head"><h3>Cash Flow Trend</h3><span class="sub">Monthly net cash flow by activity (indirect method)</span></div><div id="c-cf"></div></div>
    <div class="card"><div class="card-head"><h3>Actual vs Budget — Revenue</h3><span class="sub">${year} · YTD achievement ${pct(sumTo(d.monthly.revenue, tm) / (sumTo(d.monthly.budget_revenue, tm) || 1) * 100)}</span></div><div id="c-bud"></div></div>
    <div class="card"><div class="card-head"><h3>Actual vs Budget — Net Profit</h3><span class="sub">${year} · YTD achievement ${pct(sumTo(d.monthly.net_profit, tm) / (sumTo(d.monthly.budget_net_profit, tm) || 1) * 100)}</span></div><div id="c-budnp"></div></div>
  </div>
  <div class="grid g2" style="margin-top:16px">
    <div class="card"><div class="card-head"><h3>Financial Ratios</h3><span class="sub">As at period end · thresholds configurable</span><div class="right"><a href="#/analysis">Full analysis →</a></div></div>
      <div class="ratio-strip">${d.ratios.map((r) => `<div class="ratio-chip" data-href="#/analysis"><div class="n">${esc(r.name)}</div><div class="v">${ratioFmt(r.value, r.unit)}</div>${ratioStatus(r.status)}</div>`).join('')}</div></div>
    <div class="stack">
      <div class="card"><div class="card-head"><h3>Month-to-Month</h3><span class="sub">${mom ? `${MONTHS_LONG[mom.month - 1]} vs ${prevMonthName}` : ''}</span></div>
        <div class="table-wrap"><table class="t"><thead><tr><th></th><th class="num">${mom ? MONTHS[mom.month - 1] : ''}</th><th class="num">${prevMonthName}</th><th class="num">Δ</th></tr></thead><tbody>${momRows}</tbody></table></div></div>
      <div class="card"><div class="card-head"><h3>Year-over-Year (selected period)</h3></div>
        <div class="table-wrap"><table class="t"><thead><tr><th></th><th class="num">${year}</th><th class="num">${year - 1}</th><th class="num">% of Rev</th><th class="num">YoY</th></tr></thead><tbody>
        ${[['Revenue', 'revenue'], ['COGS', 'cogs'], ['Gross Profit', 'gross_profit'], ['Operating Expenses', 'opex'], ['Operating Profit', 'operating_profit'], ['Profit Before Tax', 'pbt'], ['Income Tax', 'tax_expense'], ['Net Profit', 'net_profit']]
          .map(([l, k]) => `<tr class="${['gross_profit', 'operating_profit', 'net_profit'].includes(k) ? 'subtotal' : ''}"><td>${l}</td><td class="num">${money(s[k])}</td><td class="num">${money(ps[k])}</td><td class="num">${pct(s[k] / (s.revenue || 1) * 100)}</td><td class="num">${deltaHtml(s[k], ps[k], { invert: ['cogs', 'opex', 'tax_expense'].includes(k) })}</td></tr>`).join('')}
        </tbody></table></div></div>
    </div>
  </div>
  <div class="card" style="margin-top:16px"><div class="card-head"><h3>Top Cost Drivers</h3><span class="sub">Click an account to open its ledger</span></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Account</th><th>Category</th><th class="num">Amount</th><th class="num">% of Revenue</th></tr></thead><tbody>
    ${d.top_expenses.map((x) => `<tr class="clickable" data-href="#/ledger?account=${encodeURIComponent(x.code)}&from=${d.from}&to=${d.to}"><td><span class="mono">${esc(x.code)}</span> ${esc(x.name)}</td><td>${esc(x.category)}</td><td class="num">${money(x.amount)}</td><td class="num">${pct(x.amount / (s.revenue || 1) * 100)}</td></tr>`).join('')}
    </tbody></table></div></div>`;

  on(body, 'click', '[data-href]', (e, el) => go(el.dataset.href));
  on(body, 'click', '.kpi', (e, el) => {
    const t = el.dataset.target;
    if (t === 'is') go(isLink);
    else if (t === 'bs') go(bsLink);
    else go(`#/fs/cf?from=${d.from}&to=${d.to > today ? today : d.to}`);
  });
  on(body, 'keydown', '.kpi', (e, el) => { if (e.key === 'Enter') el.click(); });

  barChart($('#c-revexp', body), {
    labels, series: [{ name: 'Revenue', values: mask(d.monthly.revenue) }, { name: 'Expenses (COGS+OPEX+other+tax)', values: mask(d.monthly.expenses) }],
    onClick: (i) => go(`#/journals?status=POSTED&${monthRange(i)}`),
  });
  lineChart($('#c-rev', body), {
    labels, series: [{ name: `Revenue ${year}`, values: mask(d.monthly.revenue) }, { name: `Revenue ${year - 1}`, values: d.monthly.revenue_py, color: 'var(--text-3)', dash: true }],
    onClick: (i) => go(`#/ledger?account=4-0000&account_to=4-9999&${monthRange(i)}`),
  });
  lineChart($('#c-gp', body), {
    labels, series: [{ name: `Gross profit ${year}`, values: mask(d.monthly.gross_profit), color: 'var(--s3)' }, { name: `Gross profit ${year - 1}`, values: d.monthly.gross_profit_py, color: 'var(--text-3)', dash: true }],
    onClick: (i) => go(`#/fs/is?${monthRange(i)}`),
  });
  lineChart($('#c-np', body), {
    labels, series: [{ name: `Net profit ${year}`, values: mask(d.monthly.net_profit), color: 'var(--s6)' }, { name: `Net profit ${year - 1}`, values: d.monthly.net_profit_py, color: 'var(--text-3)', dash: true }],
    onClick: (i) => go(`#/fs/is?${monthRange(i)}`),
  });
  donutChart($('#c-cost', body), {
    items: [{ label: 'Cost of Goods Sold', value: d.composition.cogs, link: `#/ledger?account=5-0000&account_to=5-9999&from=${d.from}&to=${d.to}` },
      ...d.composition.opex_lines.map((x) => ({ label: `OPEX · ${x.label}`, value: x.amount, link: `#/ledger?account=${x.codes[0]}&account_to=${x.codes[x.codes.length - 1]}&from=${d.from}&to=${d.to}` }))],
    centerLabel: 'Total cost', onClick: (x) => x.link && go(x.link),
  });
  donutChart($('#c-assets', body), {
    items: d.composition.assets.map((x) => ({ label: x.label, value: x.amount, link: `#/ledger?account=${x.codes[0]}&account_to=${x.codes[x.codes.length - 1]}&from=${year}-01-01&to=${d.to > today ? today : d.to}` })),
    centerLabel: 'Total assets', onClick: (x) => go(x.link),
  });
  barChart($('#c-le', body), {
    labels, stacked: true,
    series: [{ name: 'Liabilities', values: mask(d.monthly.liabilities), color: 'var(--s2)' }, { name: 'Equity', values: mask(d.monthly.equity), color: 'var(--s1)' }],
    onClick: (i) => go(`#/fs/bs?as_of=${monthEnd(year, i + 1) > today ? today : monthEnd(year, i + 1)}`),
  });
  barChart($('#c-cf', body), {
    labels, series: [{ name: 'Operating', values: mask(d.monthly.cf_operating), color: 'var(--s1)' }, { name: 'Investing', values: mask(d.monthly.cf_investing), color: 'var(--s2)' }, { name: 'Financing', values: mask(d.monthly.cf_financing), color: 'var(--s3)' }],
    onClick: (i) => go(`#/fs/cf?${monthRange(i)}`),
  });
  barChart($('#c-bud', body), {
    labels, series: [{ name: 'Actual revenue', values: mask(d.monthly.revenue) }, { name: 'Budget revenue', values: d.monthly.budget_revenue, color: 'var(--s4)' }],
    onClick: () => go(`#/budget?year=${year}`),
  });
  barChart($('#c-budnp', body), {
    labels, series: [{ name: 'Actual net profit', values: mask(d.monthly.net_profit), color: 'var(--s6)' }, { name: 'Budget net profit', values: d.monthly.budget_net_profit, color: 'var(--s4)' }],
    onClick: () => go(`#/budget?year=${year}`),
  });

  $('#dl-pdf', view).onclick = printView;
  $('#dl-xlsx', view).onclick = () => exportXlsx(`Dashboard-${year}-${fm}-${tm}`, [
    { name: 'KPI', title: `Financial Dashboard ${MONTHS_LONG[fm - 1]}–${MONTHS_LONG[tm - 1]} ${year}`, subtitle: state.companies.find((c) => c.id === state.cid).name,
      columns: [{ label: 'KPI', width: 26 }, { label: `${year}`, type: 'money' }, { label: `${year - 1}`, type: 'money' }, { label: 'Change %', type: 'pct' }],
      rows: KPI_DEFS.map(([k, l]) => [l, d.kpis[k][0], d.kpis[k][1], change(d.kpis[k][0], d.kpis[k][1])]) },
    { name: 'Monthly', title: `Monthly data ${year}`, columns: [{ label: 'Month' }, ...['Revenue', 'Revenue PY', 'COGS', 'OPEX', 'Gross profit', 'EBITDA', 'Net profit', 'Budget revenue', 'Budget net profit', 'Assets', 'Liabilities', 'Equity', 'Cash', 'CF operating', 'CF investing', 'CF financing'].map((l) => ({ label: l, type: 'money' }))],
      rows: MONTHS.map((m, i) => [m, ...['revenue', 'revenue_py', 'cogs', 'opex', 'gross_profit', 'ebitda', 'net_profit', 'budget_revenue', 'budget_net_profit', 'assets', 'liabilities', 'equity', 'cash', 'cf_operating', 'cf_investing', 'cf_financing'].map((k) => d.monthly[k][i])]) },
    { name: 'Ratios', title: 'Financial ratios', columns: [{ label: 'Ratio', width: 30 }, { label: 'Value' }, { label: 'Status' }, { label: 'Formula', width: 50 }],
      rows: d.ratios.map((r) => [r.name, r.value === null ? '' : +r.value.toFixed(2), { green: 'Healthy', yellow: 'Attention', red: 'Critical' }[r.status] || 'N/A', r.formula]) },
  ]);
}

function sumTo(arr, m) { return arr.slice(0, m).reduce((a, b) => a + (b || 0), 0); }

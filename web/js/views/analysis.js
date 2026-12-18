import { reset, state, capi, api, esc, $, on, can, modal, formData, toast, errToast, qs, setQs, ratioFmt, ratioStatus, fmtDate, todayStr,
  MONTHS, exportXlsx, printHead, printView, compact } from '../core.js';
import { lineChart } from '../charts.js';

const VAR_HELP = {
  revenue: 'Revenue (YTD)', cogs: 'Cost of goods sold', gross_profit: 'Gross profit', opex: 'Operating expenses', operating_profit: 'Operating profit',
  ebitda: 'Operating profit + depreciation', depreciation: 'Depreciation', other_income: 'Other income', other_expense: 'Other expenses', pbt: 'Profit before tax',
  tax_expense: 'Income tax expense', net_profit: 'Net profit after tax', current_assets: 'Current assets', non_current_assets: 'Non-current assets',
  total_assets: 'Total assets', current_liabilities: 'Current liabilities', non_current_liabilities: 'Non-current liabilities', total_liabilities: 'Total liabilities',
  total_equity: 'Total equity', cash: 'Cash & equivalents', receivables: 'Receivables', inventory: 'Inventories', avg_total_assets: 'Average total assets (opening/closing)',
  avg_equity: 'Average equity', annual_factor: '12 ÷ months elapsed (annualisation)', months: 'Months elapsed in fiscal year',
};

export async function render(view) {
  reset(view);
  const q = qs();
  const asOf = q.get('as_of') || todayStr();
  const d = await capi(`/ratios?as_of=${asOf}`);
  const counts = { green: 0, yellow: 0, red: 0 };
  d.ratios.forEach((r) => { counts[r.status] = (counts[r.status] || 0) + 1; });
  const v = d.variables;
  view.innerHTML = `
  ${printHead('Financial Analysis', `As at ${fmtDate(asOf)}`)}
  <div class="page-head"><div><h1>Financial Analysis</h1><div class="sub">Profitability, liquidity, leverage and efficiency · as at ${fmtDate(asOf)} · formulas &amp; thresholds are configurable</div></div>
    <div class="actions">${can.config() ? '<button class="btn" id="add">+ Custom ratio</button>' : ''}<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Analyse</button>
    <span class="spacer"></span><span class="status st-green"><span class="dot"></span>${counts.green || 0} Healthy</span><span class="status st-yellow"><span class="dot"></span>${counts.yellow || 0} Attention</span><span class="status st-red"><span class="dot"></span>${counts.red || 0} Critical</span></div>
  <div class="grid g4" style="margin-bottom:16px">
    <div class="card"><div class="dim small">Revenue YTD</div><div style="font-size:20px;font-weight:700">${compact(v.revenue * 100)}</div></div>
    <div class="card"><div class="dim small">Net profit YTD</div><div style="font-size:20px;font-weight:700">${compact(v.net_profit * 100)}</div></div>
    <div class="card"><div class="dim small">Total assets</div><div style="font-size:20px;font-weight:700">${compact(v.total_assets * 100)}</div></div>
    <div class="card"><div class="dim small">Total equity</div><div style="font-size:20px;font-weight:700">${compact(v.total_equity * 100)}</div></div>
  </div>
  <div class="grid g3">${d.ratios.map((r) => `
    <div class="card ratio-card">
      <div class="row"><h3>${esc(r.name)}</h3><span class="spacer"></span>${ratioStatus(r.status)}</div>
      <div class="row" style="align-items:baseline"><span class="rv">${ratioFmt(r.value, r.unit)}</span><span class="dim small">prior year ${ratioFmt(r.previous, r.unit)}</span></div>
      <div class="formula">${esc(r.formula)}</div>
      <div class="small muted">${esc(r.description || '')}</div>
      <div class="small">Healthy ${r.direction === 'HIGHER' ? '≥' : '≤'} <b>${r.healthy}${r.unit === '%' ? '%' : '×'}</b> · Attention ${r.direction === 'HIGHER' ? '≥' : '≤'} <b>${r.attention}${r.unit === '%' ? '%' : '×'}</b> · otherwise Critical</div>
      ${r.error ? `<div class="alert err">${esc(r.error)}</div>` : ''}
      <div id="tr-${r.key}"></div>
      ${can.config() ? `<div><button class="btn btn-sm" data-cfg="${r.id}">⚙ Configure</button></div>` : ''}
    </div>`).join('')}</div>
  <div class="card" style="margin-top:16px"><div class="card-head"><h3>Formula variables</h3><span class="sub">Values available to ratio formulas (Rupiah) · arithmetic + − × ÷ and parentheses only</span></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Variable</th><th>Meaning</th><th class="num">Current value</th></tr></thead><tbody>
    ${Object.entries(VAR_HELP).map(([k, l]) => `<tr><td><code>${k}</code></td><td>${esc(l)}</td><td class="num">${new Intl.NumberFormat('id-ID', { maximumFractionDigits: 2 }).format(v[k])}</td></tr>`).join('')}</tbody></table></div></div>`;

  d.ratios.forEach((r) => {
    const t = d.trend[r.key] || [];
    if (t.length > 1) lineChart($(`#tr-${r.key}`, view), { labels: MONTHS.slice(0, t.length), series: [{ name: r.name, values: t }], height: 120, fmt: (x) => ratioFmt(x, r.unit), tipFmt: (x) => ratioFmt(x, r.unit) });
  });
  $('#apply', view).onclick = () => { setQs({ as_of: $('#f-asof', view).value }); render(view); };
  $('#pdf', view).onclick = printView;
  $('#xls', view).onclick = () => exportXlsx(`Financial-Analysis-${asOf}`, [{ name: 'Ratios', title: `Financial Analysis — ${state.lookups.company.name}`, subtitle: `As at ${asOf}`,
    columns: [{ label: 'Ratio', width: 32 }, { label: 'Value' }, { label: 'Prior year' }, { label: 'Status' }, { label: 'Formula', width: 50 }, { label: 'Direction' }, { label: 'Healthy' }, { label: 'Attention' }],
    rows: d.ratios.map((r) => [r.name, r.value === null ? '' : +r.value.toFixed(4), r.previous === null ? '' : +r.previous.toFixed(4), { green: 'Healthy', yellow: 'Attention', red: 'Critical' }[r.status] || 'N/A', r.formula, r.direction, r.healthy, r.attention]) }]);
  const cfg = (r) => modal({
    title: r ? `Configure ${r.name}` : 'New custom ratio',
    body: `<form id="rf" class="form-grid">
      ${r ? '' : '<label>Key<input name="key" required placeholder="e.g. cash_ratio"></label>'}
      <label class="span2">Name<input name="name" value="${esc(r?.name || '')}" required></label>
      <label class="full">Formula<input name="formula" class="mono" value="${esc(r?.formula || '')}" required placeholder="cash / current_liabilities"></label>
      <label>Unit<select name="unit"><option value="%" ${r?.unit === '%' ? 'selected' : ''}>% (percent)</option><option value="x" ${r?.unit === 'x' ? 'selected' : ''}>× (times)</option></select></label>
      <label>Better when<select name="direction"><option value="HIGHER" ${r?.direction !== 'LOWER' ? 'selected' : ''}>Higher</option><option value="LOWER" ${r?.direction === 'LOWER' ? 'selected' : ''}>Lower</option></select></label>
      <label>Healthy threshold (green)<input name="healthy" class="num" value="${r?.healthy ?? ''}" required></label>
      <label>Attention threshold (yellow)<input name="attention" class="num" value="${r?.attention ?? ''}" required></label>
      ${r ? '' : '<label class="full">Description<input name="description"></label>'}
      </form><div class="form-error" id="rf-err"></div>`,
    foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="rf-save">Save</button>',
    onOpen: (el, close) => {
      $('#rf-save', el).onclick = async () => {
        const f = formData($('#rf', el));
        try {
          if (r) await api(`/api/ratios/${r.id}`, { method: 'PUT', body: f }); else await api('/api/ratios', { method: 'POST', body: f });
          close(); toast('Ratio configuration saved', 'ok'); render(view);
        } catch (err) { $('#rf-err', el).textContent = err.message; }
      };
    },
  });
  on(view, 'click', '[data-cfg]', (e, b) => cfg(d.ratios.find((x) => x.id === +b.dataset.cfg)));
  $('#add', view)?.addEventListener('click', () => cfg(null));
}

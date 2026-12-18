import {
  reset, state, capi, esc, $, money, compact, qs, setQs, go, fmtDate, todayStr, can, toast, errToast, modal, formData, options,
  exportXlsx, printHead, printView, checkBadge, unitLabel, dataTable, setCrumbs, statusBadge, confirmDialog, MONTHS_LONG, fmtDateTime,
} from '../core.js';
import { lineChart } from '../charts.js';

const TABS = [['register', 'Asset register'], ['depreciation', 'Monthly depreciation'], ['fiscal', 'Commercial vs fiscal']];
const METHOD = { SL: 'Straight-line', DDB: 'Declining balance', NONE: 'Not depreciated' };
const STATUS = { ACTIVE: ['b-posted', 'Active'], DISPOSED: ['b-void', 'Disposed'], DISPOSAL_PENDING: ['b-submitted', 'Disposal pending'], NOT_YET_ACQUIRED: ['b-draft', 'Not yet acquired'] };
const statusPill = (s) => `<span class="badge ${STATUS[s]?.[0] || ''}">${STATUS[s]?.[1] || esc(s)}</span>`;
const lifeTxt = (a) => (a.method === 'NONE' ? '—' : `${a.useful_life_months % 12 ? `${a.useful_life_months} mo` : `${a.useful_life_months / 12} yr`}`);

export async function render(view) {
  reset(view);
  const path = location.hash.replace(/^#\//, '').split('?')[0].split('/');
  setCrumbs(state.companies.find((c) => c.id === state.cid)?.code || '', 'Fixed Assets');
  if (path[1]) return detail(view, +path[1]);
  const tab = qs().get('tab') || 'register';
  view.innerHTML = `
  <div class="page-head"><div><h1>Fixed Assets</h1><div class="sub">Asset register (PSAK 216) · depreciation booked through journals · in ${esc(unitLabel())}</div></div>
    <div class="actions" id="acts"></div></div>
  <div class="tabs" id="tabs">${TABS.map(([k, l]) => `<a data-t="${k}" class="${k === tab ? 'on' : ''}">${l}</a>`).join('')}</div><div id="box"></div>`;
  $('#tabs', view).addEventListener('click', (e) => { const a = e.target.closest('a[data-t]'); if (a) { setQs({ tab: a.dataset.t }); render(view); } });
  const box = $('#box', view);
  if (tab === 'depreciation') return depreciation(box, view);
  if (tab === 'fiscal') return fiscal(box, view);
  return register(box, view);
}

// --------------------------------------------------------------- register
async function register(box, view) {
  const asOf = qs().get('as_of') || todayStr();
  const d = await capi(`/assets?as_of=${asOf}`);
  const live = d.assets.filter((a) => ['ACTIVE', 'DISPOSAL_PENDING'].includes(a.status));
  const sum = (k) => live.reduce((t, a) => t + a[k], 0);
  const monthly = live.filter((a) => a.method !== 'NONE').reduce((t, a) => t + (a.monthly || 0), 0);
  const kpi = (label, val, foot, accent) => `<div class="kpi static" style="--kpi-accent:${accent}"><div class="lbl">${label}</div><div class="val">${val}</div><div class="foot">${foot}</div></div>`;
  $('#acts', view).innerHTML = `${can.write() ? '<button class="btn btn-gold" id="add">+ Register asset</button>' : ''}<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button>`;
  const rc = d.reconciliation;
  box.innerHTML = `
  ${printHead('Daftar Aset Tetap', `Per ${fmtDate(asOf)} · ${unitLabel()}`)}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Apply</button>
    <label>Search<input id="s" placeholder="Code or name"></label><span class="spacer"></span>
    ${checkBadge(rc.ok, 'Register = General Ledger', 'Register differs from General Ledger')}</div>
  <div class="kpis">
    ${kpi('Acquisition cost', compact(sum('cost')), `<span>${live.length} assets in use</span>`, 'var(--s1)')}
    ${kpi('Accumulated depreciation', compact(sum('accum')), `<span>${sum('cost') ? Math.round(sum('accum') / sum('cost') * 100) : 0}% of cost</span>`, 'var(--s4)')}
    ${kpi('Net book value', compact(sum('nbv')), '<span>posted basis</span>', 'var(--s3)')}
    ${kpi('Monthly depreciation', compact(monthly), `<span>run rate in ${MONTHS_LONG[+asOf.slice(5, 7) - 1]}</span>`, 'var(--s2)')}
    ${kpi('Unposted depreciation', compact(sum('pending_depr')), '<span>in draft / submitted journals</span>', 'var(--s5)')}
  </div>
  <div id="tbl" style="margin-bottom:16px"></div>
  <div class="card"><div class="card-head"><h3>Reconciliation to the General Ledger</h3><span class="sub">Posted journals only. Assets whose purchase journal is not yet posted are excluded from the register side.</span></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Account</th><th class="num">General Ledger</th><th class="num">Register</th><th class="num">Difference</th></tr></thead><tbody>
    ${rc.lines.map((l) => `<tr><td><a href="#/ledger?account=${encodeURIComponent(l.code)}&to=${asOf}"><span class="mono">${esc(l.code)}</span></a> ${esc(l.name)}</td><td class="num">${money(l.gl)}</td><td class="num">${money(l.register)}</td><td class="num ${l.difference ? 'neg' : ''}">${money(l.difference)}</td></tr>`).join('')}
    </tbody></table></div></div>`;
  const cols = [
    { key: 'code', label: 'Code', render: (a) => `<span class="mono">${esc(a.code)}</span>` },
    { key: 'name', label: 'Asset', render: (a) => `${esc(a.name)}<div class="dim small">${esc(a.asset_account_code)} · ${esc(a.location || a.branch_name || '')}</div>` },
    { key: 'acquisition_date', label: 'Acquired', render: (a) => fmtDate(a.acquisition_date) },
    { key: 'method', label: 'Method · life', render: (a) => `${METHOD[a.method]}${a.method !== 'NONE' ? ` · ${lifeTxt(a)}` : ''}` },
    { key: 'cost', label: 'Cost', money: true },
    { key: 'accum', label: 'Accum. depreciation', money: true },
    { key: 'nbv', label: 'Net book value', money: true, render: (a) => `<b>${money(a.nbv)}</b>` },
    { key: 'remaining_life', label: 'Life left', num: true, render: (a) => (a.method === 'NONE' ? '—' : `${a.remaining_life} mo`) },
    { key: 'status', label: 'Status', render: (a) => `${statusPill(a.status)}${a.acquisition_journal_id && a.acquisition_status !== 'POSTED' ? ' <span class="badge b-submitted" title="Purchase journal not yet posted">purchase unposted</span>' : ''}` },
  ];
  const tbl = dataTable($('#tbl', box), { columns: cols, rows: d.assets, pageSize: 50, onRow: (a) => go(`#/assets/${a.id}`), rowClass: (a) => (a.status === 'DISPOSED' ? 'dim' : '') });
  $('#s', box).oninput = (e) => { const s = e.target.value.toLowerCase(); tbl.redraw(d.assets.filter((a) => `${a.code} ${a.name}`.toLowerCase().includes(s))); };
  $('#apply', box).onclick = () => { setQs({ as_of: $('#f-asof', box).value }); register(box, view); };
  $('#pdf', view).onclick = printView;
  const add = $('#add', view);
  if (add) add.onclick = () => assetForm(null, () => register(box, view));
  $('#xls', view).onclick = () => exportXlsx(`Fixed-assets-${asOf}`, [{
    name: 'Register', title: `Daftar aset tetap per ${asOf}`,
    columns: [{ label: 'Code' }, { label: 'Asset', width: 36 }, { label: 'Account' }, { label: 'Acquired' }, { label: 'Method' }, { label: 'Life (months)' }, { label: 'Fiscal group' },
      { label: 'Cost', type: 'money' }, { label: 'Residual', type: 'money' }, { label: 'Accumulated', type: 'money' }, { label: 'Net book value', type: 'money' }, { label: 'Status' }],
    rows: d.assets.map((a) => [a.code, a.name, a.asset_account_code, a.acquisition_date, METHOD[a.method], a.useful_life_months, a.fiscal_group, a.cost, a.residual, a.accum, a.nbv, a.status]),
  }]);
}

// ------------------------------------------------------------ depreciation
async function depreciation(box, view) {
  const q = qs();
  const t = todayStr();
  const year = +(q.get('year') || t.slice(0, 4)), month = +(q.get('month') || t.slice(5, 7));
  const d = await capi(`/depreciation?year=${year}&month=${month}`);
  $('#acts', view).innerHTML = '';
  const years = []; for (let y = +t.slice(0, 4); y >= 2025; y--) years.push(y);
  const ex = d.existing_run;
  box.innerHTML = `
  <div class="filters"><label>Year<select id="y">${years.map((y) => `<option ${y === year ? 'selected' : ''}>${y}</option>`).join('')}</select></label>
    <label>Month<select id="m">${MONTHS_LONG.map((n, i) => `<option value="${i + 1}" ${i + 1 === month ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
    <span class="spacer"></span>
    ${ex ? `<span class="badge b-posted">✓ Run done</span> <a href="#/journals/${ex.journal_id}">${esc(ex.number)}</a> ${statusBadge(ex.status)}`
    : can.write() && d.items.length ? `<button class="btn btn-gold" id="run">Run depreciation for ${MONTHS_LONG[month - 1]} ${year}</button>` : ''}</div>
  <div class="alert info">ℹ The run books, per asset, the scheduled depreciation up to the end of the month less what is already booked, so a skipped month is caught up and nothing is booked twice. One journal (type FA, dated ${fmtDate(d.date)}) goes through the normal approval workflow.</div>
  <div class="grid g2" style="margin-bottom:16px">
    <div class="card"><div class="card-head"><h3>Journal preview</h3><span class="sub">Total ${money(d.total)}</span></div>
      <table class="t"><thead><tr><th>Debit (expense)</th><th>Credit (accumulated)</th><th class="num">Amount</th></tr></thead><tbody>
      ${d.by_account.map((b) => `<tr><td class="mono">${esc(b.expense)}</td><td class="mono">${esc(b.accum)}</td><td class="num">${money(b.amount)}</td></tr>`).join('') || '<tr><td colspan="3" class="empty">Nothing to depreciate for this month.</td></tr>'}
      </tbody></table></div>
    <div class="card"><div class="card-head"><h3>Previous runs</h3></div>
      <div class="table-wrap" style="max-height:260px"><table class="t"><thead><tr><th>Period</th><th>Journal</th><th>Status</th></tr></thead><tbody>
      ${d.runs.map((r) => `<tr><td>${MONTHS_LONG[r.month - 1]} ${r.year}</td><td><a href="#/journals/${r.journal_id}">${esc(r.number)}</a></td><td>${statusBadge(r.status)}</td></tr>`).join('') || '<tr><td colspan="3" class="empty">No runs yet.</td></tr>'}
      </tbody></table></div></div>
  </div>
  <div id="tbl"></div>`;
  dataTable($('#tbl', box), {
    columns: [
      { key: 'code', label: 'Code', render: (r) => `<a href="#/assets/${r.id}" class="mono">${esc(r.code)}</a>` },
      { key: 'name', label: 'Asset' },
      { key: 'expense_account_code', label: 'Expense', cls: 'mono' },
      { key: 'accum_account_code', label: 'Accumulated', cls: 'mono' },
      { key: 'scheduled_month', label: 'Scheduled this month', money: true },
      { key: 'catch_up', label: 'Catch-up', money: true },
      { key: 'amount', label: 'To book', money: true, render: (r) => `<b>${money(r.amount)}</b>` },
    ],
    rows: d.items, pageSize: 0, emptyText: ex ? 'Already booked for this month.' : 'Nothing to depreciate.',
    footer: d.items.length ? `<tr><td colspan="6">Total</td><td class="num"><b>${money(d.total)}</b></td></tr>` : '',
  });
  const nav = () => { setQs({ tab: 'depreciation', year: $('#y', box).value, month: $('#m', box).value }); depreciation(box, view); };
  $('#y', box).onchange = nav; $('#m', box).onchange = nav;
  const run = $('#run', box);
  if (run) {
    run.onclick = async () => {
      if (!await confirmDialog('Run depreciation', `Create and submit the depreciation journal for ${MONTHS_LONG[month - 1]} ${year} (${d.items.length} assets, ${money(d.total, { unit: 1 })})?`, { okText: 'Run & submit' })) return;
      try {
        const r = await capi('/depreciation/run', { method: 'POST', body: { year, month, submit: true } });
        toast('Depreciation journal created and submitted for approval', 'ok');
        window.dispatchEvent(new Event('app:pending'));
        go(`#/journals/${r.journal_id}`);
      } catch (err) { errToast(err); }
    };
  }
}

// ------------------------------------------------------------------ fiscal
async function fiscal(box, view) {
  const t = todayStr();
  const year = +(qs().get('year') || t.slice(0, 4));
  const d = await capi(`/assets-fiscal?year=${year}`);
  const years = []; for (let y = +t.slice(0, 4); y >= 2025; y--) years.push(y);
  $('#acts', view).innerHTML = '<button class="btn" id="xls">⬇ Excel</button>';
  box.innerHTML = `
  <div class="filters"><label>Tax year<select id="y">${years.map((y) => `<option ${y === year ? 'selected' : ''}>${y}</option>`).join('')}</select></label><span class="spacer"></span>
    <a href="#/tax?tab=pph&year=${year}">Fiscal reconciliation →</a></div>
  <div class="alert info">ℹ Fiscal depreciation follows UU PPh Pasal 11 (groups 1–4, buildings 20/10 years; land is not depreciated) and starts in the month of acquisition. ${d.applies
    ? `The difference of <b>${money(d.difference)}</b> enters the PPh Badan fiscal reconciliation as a temporary difference.`
    : 'The depreciation expense account is not set as fully deductible, so the difference is not added automatically.'}</div>
  <div id="tbl"></div>`;
  dataTable($('#tbl', box), {
    columns: [
      { key: 'code', label: 'Code', render: (r) => `<a href="#/assets/${r.id}" class="mono">${esc(r.code)}</a>` },
      { key: 'name', label: 'Asset' },
      { key: 'fiscal_group', label: 'Fiscal group' },
      { key: 'fiscal_method', label: 'Fiscal method', render: (r) => METHOD[r.fiscal_method] },
      { key: 'commercial', label: 'Commercial (booked)', money: true },
      { key: 'fiscal', label: 'Fiscal', money: true },
      { key: 'difference', label: 'Difference (positive = add back)', money: true },
    ],
    rows: d.assets, pageSize: 0,
    footer: `<tr><td colspan="4">Total ${year}</td><td class="num">${money(d.commercial)}</td><td class="num">${money(d.fiscal)}</td><td class="num"><b>${money(d.difference)}</b></td></tr>`,
  });
  $('#y', box).onchange = (e) => { setQs({ tab: 'fiscal', year: e.target.value }); fiscal(box, view); };
  $('#xls', view).onclick = () => exportXlsx(`Fiscal-depreciation-${year}`, [{
    name: `Fiscal ${year}`, title: `Penyusutan komersial vs fiskal ${year}`,
    columns: [{ label: 'Code' }, { label: 'Asset', width: 36 }, { label: 'Fiscal group' }, { label: 'Fiscal method' }, { label: 'Commercial', type: 'money' }, { label: 'Fiscal', type: 'money' }, { label: 'Difference', type: 'money' }],
    rows: d.assets.map((r) => [r.code, r.name, r.fiscal_group, r.fiscal_method, r.commercial, r.fiscal, r.difference]),
  }]);
}

// ------------------------------------------------------------------ detail
async function detail(view, id) {
  const a = await capi(`/assets/${id}`);
  const active = ['ACTIVE', 'NOT_YET_ACQUIRED'].includes(a.status);
  const locked = a.entries.length > 0;
  view.innerHTML = `
  ${printHead(`Kartu Aset Tetap ${a.code}`, a.name)}
  <div class="page-head"><div><h1>${esc(a.code)} · ${esc(a.name)} ${statusPill(a.status)}</h1><div class="sub">${esc(a.asset_account_code)} ${esc(a.asset_account_name)} · ${esc(a.location || a.branch_name || '')} · in ${esc(unitLabel())}</div></div>
    <div class="actions"><a class="btn btn-ghost" href="#/assets">← Register</a>
      ${can.write() && active ? '<button class="btn" id="edit">Edit</button><button class="btn btn-danger" id="dispose">Dispose…</button>' : ''}
      <button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="grid g2" style="margin-bottom:16px">
    <div class="card"><table class="t"><tbody>
      <tr><td class="dim">Acquired</td><td>${fmtDate(a.acquisition_date)}${a.acquisition_journal_id ? ` · <a href="#/journals/${a.acquisition_journal_id}">${esc(a.acquisition_number)}</a> ${statusBadge(a.acquisition_status)}` : ''}</td></tr>
      <tr><td class="dim">Cost / residual</td><td>${money(a.cost)} / ${money(a.residual)}</td></tr>
      <tr><td class="dim">Commercial</td><td>${METHOD[a.method]}${a.method !== 'NONE' ? ` · ${lifeTxt(a)} · from ${esc(a.depr_start)}` : ''}</td></tr>
      <tr><td class="dim">Fiscal</td><td>${esc(a.fiscal_group_label)} · ${METHOD[a.fiscal_method]}</td></tr>
      <tr><td class="dim">Accounts</td><td class="mono small">${esc(a.accum_account_code || '—')} · ${esc(a.expense_account_code || '—')} · ${esc(a.cost_center_code || '')}</td></tr>
      ${a.opening_accum ? `<tr><td class="dim">Migrated at go-live</td><td>accumulated ${money(a.opening_accum)} (fiscal ${money(a.fiscal_opening_accum)})</td></tr>` : ''}
      ${a.disposal_journal_id ? `<tr><td class="dim">Disposal</td><td>${fmtDate(a.disposal_date)} · proceeds ${money(a.disposal_proceeds)} · <a href="#/journals/${a.disposal_journal_id}">${esc(a.disposal_number)}</a> ${statusBadge(a.disposal_status)}</td></tr>` : ''}
      <tr class="subtotal"><td>Net book value (posted)</td><td><b>${money(a.nbv)}</b> · accumulated ${money(a.accum)}</td></tr>
    </tbody></table>${locked ? '<div class="dim small" style="margin-top:8px">🔒 Depreciation has been booked: cost, life, method, residual, start and accounts are locked.</div>' : ''}</div>
    <div class="card"><div class="card-head"><h3>Book value: commercial vs fiscal</h3><span class="sub">Remaining life from go-live / acquisition</span></div><div id="c-nbv"></div></div>
  </div>
  <div class="grid g2">
    <div class="card"><div class="card-head"><h3>Depreciation booked</h3><span class="sub">${a.entries.length} entries</span></div>
      <div class="table-wrap" style="max-height:380px"><table class="t"><thead><tr><th>Period</th><th>Journal</th><th>Type</th><th>Status</th><th class="num">Amount</th></tr></thead><tbody>
      ${a.entries.slice().reverse().map((e) => `<tr><td>${MONTHS_LONG[e.month - 1]} ${e.year}</td><td><a href="#/journals/${e.jid}">${esc(e.number)}</a></td><td class="small">${e.kind === 'DISPOSAL' ? 'Disposal catch-up' : 'Monthly run'}</td><td>${statusBadge(e.status)}</td><td class="num">${money(e.amount)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">Nothing booked yet.</td></tr>'}
      </tbody></table></div></div>
    <div class="card"><div class="card-head"><h3>Schedule by year</h3></div><div class="table-wrap" style="max-height:380px"><table class="t"><thead><tr><th>Year</th><th class="num">Commercial</th><th class="num">NBV (end)</th><th class="num">Fiscal</th><th class="num">Fiscal NBV (end)</th></tr></thead><tbody id="sch"></tbody></table></div></div>
  </div>
  ${a.history.length ? `<div class="card" style="margin-top:16px"><div class="card-head"><h3>Audit trail</h3></div><ul class="timeline">${a.history.map((h) => `<li><b>${esc(h.action)}</b> · ${esc(h.user || '')} · ${fmtDateTime(h.ts)}</li>`).join('')}</ul></div>` : ''}`;
  const years = {};
  a.schedule.forEach((s) => { const y = s.ym.slice(0, 4); years[y] = years[y] || { c: 0, f: 0 }; years[y].c += s.commercial; years[y].f += s.fiscal; years[y].nbv = s.nbv; years[y].fnbv = s.fiscal_nbv; });
  $('#sch', view).innerHTML = Object.entries(years).map(([y, v]) => `<tr><td>${y}</td><td class="num">${money(v.c)}</td><td class="num">${money(v.nbv)}</td><td class="num">${money(v.f)}</td><td class="num">${money(v.fnbv)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">Not depreciated.</td></tr>';
  const ys = Object.entries(years);
  if (ys.length) {
    // one point per year end, starting from the book value before the first scheduled year
    const first = a.schedule[0];
    const labels = [`Start ${first.ym.slice(0, 4)}`, ...ys.map(([y]) => `End ${y}`)];
    lineChart($('#c-nbv', view), { labels, height: 220,
      series: [{ name: 'Commercial NBV', values: [first.nbv + first.commercial, ...ys.map(([, v]) => v.nbv)] },
        { name: 'Fiscal NBV', values: [first.fiscal_nbv + first.fiscal, ...ys.map(([, v]) => v.fnbv)], dash: true }] });
  } else $('#c-nbv', view).innerHTML = '<div class="empty">No depreciation schedule (e.g. land).</div>';
  $('#pdf', view).onclick = printView;
  const ed = $('#edit', view);
  if (ed) ed.onclick = () => assetForm(a, () => detail(view, id), locked);
  const dp = $('#dispose', view);
  if (dp) dp.onclick = () => disposeForm(a, () => detail(view, id));
}

// ------------------------------------------------------------------- forms
function acctOpts(pred, value) {
  return options(state.lookups.accounts.filter((x) => !x.is_header && x.is_active && pred(x)), value, { label: (x) => `${x.code} · ${x.name}`, empty: '—' });
}
const byType = (t) => state.lookups.accounts.find((x) => x.account_type === t && !x.is_header && x.is_active);
const num = (v) => Number(String(v ?? '').replace(/\./g, '').replace(',', '.')) || 0;

function assetForm(a, done, locked = false) {
  const L = state.lookups;
  const dis = locked ? 'disabled' : '';
  const goLive = L.company.go_live_date;
  const vat = L.tax_codes.find((t) => t.code === 'PPN-M-12');
  modal({
    title: a ? `Edit ${a.code}` : 'Register fixed asset', wide: true,
    body: `<form id="af" class="form-grid">
      <label>Code<input name="code" value="${esc(a?.code || '')}" required></label>
      <label class="span2">Name<input name="name" value="${esc(a?.name || '')}" required></label>
      <label>Asset account<select name="asset_account_id" ${dis}>${acctOpts((x) => x.account_type === 'FIXED_ASSET', a?.asset_account_id)}</select></label>
      <label>Accumulated depreciation<select name="accum_account_id" ${dis}>${acctOpts((x) => x.account_type === 'ACCUM_DEPRECIATION', a?.accum_account_id)}</select></label>
      <label>Depreciation expense<select name="expense_account_id">${acctOpts((x) => ['OPEX', 'COGS'].includes(x.category), a?.expense_account_id ?? byType('DEPRECIATION')?.id)}</select></label>
      <label>Acquisition date<input type="date" name="acquisition_date" value="${a?.acquisition_date || todayStr()}" ${dis} required></label>
      <label>Depreciation starts (month)<input type="month" name="depr_start" value="${a?.depr_start || todayStr().slice(0, 7)}" ${dis}></label>
      <label>Cost (Rp)<input name="cost" class="num" value="${a ? a.cost / 100 : ''}" ${dis} required></label>
      <label>Method<select name="method" ${dis}>${Object.entries(METHOD).map(([k, v]) => `<option value="${k}" ${(a?.method || 'SL') === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label>Useful life (months)<input name="useful_life_months" class="num" value="${a?.useful_life_months ?? 48}" ${dis}></label>
      <label>Residual value (Rp)<input name="residual" class="num" value="${a ? a.residual / 100 : 0}" ${dis}></label>
      <label>Fiscal group<select name="fiscal_group">${L.fiscal_groups.map((g) => `<option value="${g.key}" ${(a?.fiscal_group || 'K1') === g.key ? 'selected' : ''}>${esc(g.label)}</option>`).join('')}</select></label>
      <label>Fiscal method<select name="fiscal_method"><option value="SL" ${a?.fiscal_method !== 'DDB' ? 'selected' : ''}>Straight-line</option><option value="DDB" ${a?.fiscal_method === 'DDB' ? 'selected' : ''}>Declining balance</option></select></label>
      <label>Branch<select name="branch_id">${options(L.branches, a?.branch_id, { empty: '—' })}</select></label>
      <label>Cost center<select name="cost_center_id">${options(L.cost_centers, a?.cost_center_id, { empty: '—', label: (c) => `${c.code} · ${c.name}` })}</select></label>
      <label>Location<input name="location" value="${esc(a?.location || '')}"></label>
      <fieldset class="full" id="mig" style="display:none"><legend>Migrated asset (acquired before go-live ${fmtDate(goLive)})</legend><div class="form-grid">
        <label>Accumulated depreciation at go-live (Rp)<input name="opening_accum" class="num" value="${a ? a.opening_accum / 100 : 0}" ${dis}></label>
        <label>Fiscal accumulated at go-live (Rp)<input name="fiscal_opening_accum" class="num" value="${a ? a.fiscal_opening_accum / 100 : 0}"></label></div></fieldset>
      ${a ? '' : `<fieldset class="full"><legend>Acquisition journal</legend><div class="form-grid">
        <label>Posting<select name="acq_mode"><option value="none">Purchase already journalised (register only)</option><option value="gen">Generate purchase journal (FA)</option></select></label>
        <label>Paid from / payable<select name="credit_account_id">${acctOpts((x) => ['BANK', 'CASH', 'AP'].includes(x.account_type))}</select></label>
        <label>Supplier (if payable)<select name="partner_id">${options((L.partners || []).filter((p) => p.kind !== 'CUSTOMER' && p.is_active), null, { empty: '—', label: (p) => `${p.code} · ${p.name}` })}</select></label>
        <label>PPN Masukan (Rp)<input name="vat" class="num" placeholder="${vat ? `${vat.rate}% × ${Math.round(vat.dpp_factor * 1000) / 1000} of cost` : ''}"></label>
        <label class="inline"><input type="checkbox" name="submit" checked> Submit for approval</label></div></fieldset>`}
      <label class="full">Notes<input name="notes" value="${esc(a?.notes || '')}"></label>
    </form><div class="form-error" id="af-err"></div>`,
    foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="af-save">Save</button>',
    onOpen: (el, close) => {
      const f = $('#af', el);
      const mig = () => { $('#mig', el).style.display = f.acquisition_date.value < goLive ? '' : 'none'; };
      f.acquisition_date.addEventListener('change', () => { mig(); if (!locked && !a) f.depr_start.value = f.acquisition_date.value.slice(0, 7); });
      mig();
      if (f.vat && vat) f.cost.addEventListener('change', () => { if (!f.vat.value) f.vat.value = Math.round(num(f.cost.value) * vat.rate / 100 * vat.dpp_factor); });
      $('#af-save', el).onclick = async () => {
        const v = formData(f);
        const body = { ...v, cost: num(v.cost), residual: num(v.residual), useful_life_months: +num(v.useful_life_months),
          opening_accum: num(v.opening_accum), fiscal_opening_accum: num(v.fiscal_opening_accum) };
        if (locked) FIN.forEach((k) => delete body[k]);
        delete body.acq_mode; delete body.credit_account_id; delete body.partner_id; delete body.vat; delete body.submit;
        if (!a && v.acq_mode === 'gen') body.acquisition = { credit_account_id: +v.credit_account_id || null, partner_id: v.partner_id || null, vat: num(v.vat), submit: v.submit };
        try {
          const r = await capi(a ? `/assets/${a.id}` : '/assets', { method: a ? 'PUT' : 'POST', body });
          close();
          toast(r.journal_id ? 'Asset registered; purchase journal created' : 'Saved', 'ok');
          if (r.journal_id) window.dispatchEvent(new Event('app:pending'));
          done();
        } catch (err) { $('#af-err', el).textContent = err.message; }
      };
    },
  });
}
const FIN = ['asset_account_id', 'accum_account_id', 'acquisition_date', 'depr_start', 'cost', 'residual', 'useful_life_months', 'method', 'opening_accum'];

function disposeForm(a, done) {
  const L = state.lookups;
  modal({
    title: `Dispose ${a.code} · ${a.name}`,
    body: `<p class="dim">The journal books depreciation up to the disposal month, removes cost (${money(a.cost)}) and accumulated depreciation, and recognises the gain or loss against the proceeds. PPN on the sale, if any, is journalised separately.</p>
    <form id="df" class="form-grid">
      <label>Disposal date<input type="date" name="date" value="${todayStr()}" required></label>
      <label>Proceeds excl. PPN (Rp, 0 = scrapped)<input name="proceeds" class="num" value="0"></label>
      <label>Proceeds received in<select name="proceeds_account_id">${acctOpts((x) => ['BANK', 'CASH', 'AR'].includes(x.account_type), byType('BANK')?.id)}</select></label>
      <label>Buyer (if on credit)<select name="partner_id">${options((L.partners || []).filter((p) => p.kind !== 'SUPPLIER' && p.is_active), null, { empty: '—', label: (p) => `${p.code} · ${p.name}` })}</select></label>
      <label>Gain account<select name="gain_account_id">${acctOpts((x) => x.category === 'OTHER_INCOME', byType('GAIN_DISPOSAL')?.id)}</select></label>
      <label>Loss account<select name="loss_account_id">${acctOpts((x) => x.category === 'OTHER_EXPENSE', byType('LOSS_DISPOSAL')?.id)}</select></label>
      <label class="full">Reason<input name="reason" placeholder="e.g. sold, scrapped, lost"></label>
      <label class="inline"><input type="checkbox" name="submit" checked> Submit for approval</label>
    </form><div class="form-error" id="df-err"></div>`,
    foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-danger" id="df-save">Create disposal journal</button>',
    onOpen: (el, close) => {
      $('#df-save', el).onclick = async () => {
        const v = formData($('#df', el));
        try {
          const r = await capi(`/assets/${a.id}/dispose`, { method: 'POST', body: { ...v, proceeds: num(v.proceeds), partner_id: v.partner_id || null } });
          close();
          toast(`Disposal journal created · book value ${money(r.nbv, { unit: 1 })} · ${r.gain >= 0 ? 'gain' : 'loss'} ${money(Math.abs(r.gain), { unit: 1 })}`, 'ok');
          window.dispatchEvent(new Event('app:pending'));
          done();
        } catch (err) { $('#df-err', el).textContent = err.message; }
      };
    },
  });
}

import { state, capi, esc, $, on, money, money2, fmtDate, go, qs, setQs, options, exportXlsx, tableToSheet, printHead, printView,
  checkBadge, todayStr, accountsPostable } from '../core.js';

export async function render(view, { sub }) {
  return sub === 'tb' ? trialBalance(view) : generalLedger(view);
}

function dimFilters(q) {
  const L = state.lookups;
  return `<label>Branch<select id="f-branch">${options(L.branches, q.get('branch'), { empty: 'All branches' })}</select></label>
    <label>Cost center<select id="f-cc">${options(L.cost_centers, q.get('cc'), { label: (c) => `${c.code} · ${c.name}`, empty: 'All cost centers' })}</select></label>`;
}

// =============================================================== GL
async function generalLedger(view) {
  const q = qs();
  const today = todayStr();
  const p = { account: q.get('account') || '', account_to: q.get('account_to') || '', from: q.get('from') || `${today.slice(0, 7)}-01`, to: q.get('to') || today,
    branch: q.get('branch') || '', cc: q.get('cc') || '' };
  const accts = accountsPostable();
  view.innerHTML = `
  ${printHead('General Ledger', `${fmtDate(p.from)} – ${fmtDate(p.to)}`)}
  <div class="page-head"><div><h1>General Ledger</h1><div class="sub">Posted entries with running balances · ${fmtDate(p.from)} – ${fmtDate(p.to)}</div></div>
    <div class="actions"><button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="filters">
    <datalist id="gl-accts">${accts.map((a) => `<option value="${esc(a.code)}">${esc(a.name)}</option>`).join('')}</datalist>
    <label>Account (from)<input id="f-acct" list="gl-accts" value="${esc(p.account)}" placeholder="All accounts" style="width:150px"></label>
    <label>Account (to)<input id="f-acct2" list="gl-accts" value="${esc(p.account_to)}" placeholder="(single)" style="width:150px"></label>
    <label>From<input type="date" id="f-from" value="${p.from}"></label><label>To<input type="date" id="f-to" value="${p.to}"></label>
    ${dimFilters(q)}
    <button class="btn btn-primary" id="apply">Show ledger</button>
  </div>
  <div id="gl"><div class="empty">Loading…</div></div>`;
  $('#apply', view).onclick = () => {
    setQs({ account: $('#f-acct', view).value.trim(), account_to: $('#f-acct2', view).value.trim(), from: $('#f-from', view).value, to: $('#f-to', view).value, branch: $('#f-branch', view).value, cc: $('#f-cc', view).value });
    generalLedger(view);
  };
  $('#pdf', view).onclick = printView;
  const r = await capi(`/ledger?${new URLSearchParams(Object.entries(p).filter(([, v]) => v))}`);
  const box = $('#gl', view);
  if (!r.accounts.length) { box.innerHTML = '<div class="empty">No postings for the selection.</div>'; return; }
  box.innerHTML = `${(p.branch || p.cc) ? '<div class="alert info">ℹ Dimension filter applied: opening balances are shown as zero because COA openings are not allocated to branches / cost centers.</div>' : ''}
  <div class="table-wrap tall"><table class="t" id="gl-t"><thead><tr><th>Date</th><th>Journal</th><th>Type</th><th data-w="50">Description</th><th>CC</th><th class="num">Debit</th><th class="num">Credit</th><th class="num">Balance</th></tr></thead><tbody>
  ${r.accounts.map((a) => `<tr class="section"><td colspan="8">${esc(a.code)} · ${esc(a.name)} <span class="dim" style="text-transform:none">(${a.normal_balance === 'D' ? 'debit' : 'credit'} normal)</span></td></tr>
    <tr class="subtotal"><td>${fmtDate(r.from)}</td><td></td><td></td><td>Opening balance</td><td></td><td class="num"></td><td class="num"></td><td class="num" data-v="${a.opening}">${money2(a.opening)}</td></tr>
    ${a.entries.map((e) => `<tr class="clickable" data-j="${e.journal_id}"><td>${fmtDate(e.date)}</td><td class="mono">${esc(e.number)}</td><td>${e.journal_type}</td><td class="wrap">${esc(e.jdesc)}${e.description ? `<div class="dim small">${esc(e.description)}</div>` : ''}</td><td>${esc(e.cc || '')}</td>
      <td class="num" data-v="${e.debit || ''}">${e.debit ? money2(e.debit) : ''}</td><td class="num" data-v="${e.credit || ''}">${e.credit ? money2(e.credit) : ''}</td><td class="num" data-v="${e.balance}">${money2(e.balance)}</td></tr>`).join('')}
    <tr class="total"><td></td><td></td><td></td><td>Movement & closing balance · ${a.entries.length} entries</td><td></td><td class="num" data-v="${a.debit}">${money2(a.debit)}</td><td class="num" data-v="${a.credit}">${money2(a.credit)}</td><td class="num" data-v="${a.closing}">${money2(a.closing)}</td></tr>`).join('')}
  </tbody></table></div>`;
  on(box, 'click', 'tr[data-j]', (e, tr) => go(`#/journals/${tr.dataset.j}`));
  $('#xls', view).onclick = () => exportXlsx(`General-Ledger-${p.from}-${p.to}`, [tableToSheet($('#gl-t', view), 'General Ledger', `General Ledger — ${state.lookups.company.name}`, `${p.from} to ${p.to}`)]);
}

// =============================================================== TB
async function trialBalance(view) {
  const q = qs();
  const today = todayStr();
  const p = { from: q.get('from') || `${today.slice(0, 4)}-01-01`, to: q.get('to') || today, branch: q.get('branch') || '', cc: q.get('cc') || '' };
  const hier = q.get('hier') !== '0', hideZero = q.get('zero') !== '1';
  view.innerHTML = `
  ${printHead('Trial Balance', `${fmtDate(p.from)} – ${fmtDate(p.to)}`)}
  <div class="page-head"><div><h1>Trial Balance</h1><div class="sub">Opening · period movement · ending balance — derived directly from the General Ledger</div></div>
    <div class="actions"><button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="filters">
    <label>From<input type="date" id="f-from" value="${p.from}"></label><label>To<input type="date" id="f-to" value="${p.to}"></label>
    <div class="seg" id="presets"><button data-p="m">This month</button><button data-p="y">YTD</button><button data-p="py">Prior year</button></div>
    ${dimFilters(q)}
    <label class="inline"><input type="checkbox" id="hier" ${hier ? 'checked' : ''}> Hierarchy (headers)</label>
    <label class="inline"><input type="checkbox" id="zero" ${hideZero ? 'checked' : ''}> Hide zero rows</label>
    <button class="btn btn-primary" id="apply">Apply</button>
  </div>
  <div id="tb"><div class="empty">Loading…</div></div>`;
  const apply = (patch = {}) => {
    setQs({ from: $('#f-from', view).value, to: $('#f-to', view).value, branch: $('#f-branch', view).value, cc: $('#f-cc', view).value,
      hier: $('#hier', view).checked ? '' : '0', zero: $('#zero', view).checked ? '' : '1', ...patch });
    trialBalance(view);
  };
  $('#apply', view).onclick = () => apply();
  on($('#presets', view), 'click', 'button', (e, b) => {
    const y = +today.slice(0, 4);
    const m = { m: [`${today.slice(0, 7)}-01`, today], y: [`${y}-01-01`, today], py: [`${y - 1}-01-01`, `${y - 1}-12-31`] }[b.dataset.p];
    apply({ from: m[0], to: m[1] });
  });
  $('#pdf', view).onclick = printView;
  const r = await capi(`/trial-balance?${new URLSearchParams(Object.entries(p).filter(([, v]) => v))}`);
  const dc = (v) => v === 0 ? '–' : `${money(Math.abs(v))} ${v > 0 ? 'Dr' : 'Cr'}`;
  const rows = r.accounts.filter((a) => (hier || !a.is_header) && (!hideZero || a.opening || a.debit || a.credit || a.ending));
  const t = r.totals;
  $('#tb', view).innerHTML = `
  <div class="row" style="margin-bottom:10px">${checkBadge(r.balanced, 'Trial Balance balanced (Σ debit = Σ credit)', 'Trial Balance NOT balanced')}
    ${r.filtered ? '<span class="dim small">Filtered by branch / cost center: period movements only; openings excluded.</span>' : ''}</div>
  <div class="table-wrap tall"><table class="t" id="tb-t"><thead><tr><th>Account code</th><th data-w="42">Account name</th><th class="num">Opening balance</th><th class="num">Debit</th><th class="num">Credit</th><th class="num">Ending balance</th></tr></thead>
  <tbody>${rows.map((a) => `<tr class="${a.is_header ? 'header-acct' : 'clickable'}" data-code="${esc(a.code)}" data-h="${a.is_header}">
    <td class="mono">${esc(a.code)}</td><td style="padding-left:${12 + (hier ? a.level * 16 : 0)}px">${esc(a.name)}</td>
    <td class="num" data-v="${a.opening}">${dc(a.opening)}</td><td class="num" data-v="${a.debit}">${money(a.debit)}</td><td class="num" data-v="${a.credit}">${money(a.credit)}</td><td class="num" data-v="${a.ending}">${dc(a.ending)}</td></tr>`).join('')}</tbody>
  <tfoot><tr><td></td><td>Total (postable accounts)</td><td class="num">Dr ${money(t.opening_debit)} / Cr ${money(t.opening_credit)}</td><td class="num" data-v="${t.debit}">${money(t.debit)}</td><td class="num" data-v="${t.credit}">${money(t.credit)}</td><td class="num">Dr ${money(t.ending_debit)} / Cr ${money(t.ending_credit)}</td></tr></tfoot></table></div>`;
  on($('#tb', view), 'click', 'tr[data-code]', (e, tr) => {
    if (tr.dataset.h === '1') return;
    go(`#/ledger?account=${encodeURIComponent(tr.dataset.code)}&from=${p.from}&to=${p.to}${p.branch ? `&branch=${p.branch}` : ''}${p.cc ? `&cc=${p.cc}` : ''}`);
  });
  $('#xls', view).onclick = () => exportXlsx(`Trial-Balance-${p.from}-${p.to}`, [{
    name: 'Trial Balance', title: `Trial Balance — ${state.lookups.company.name}`, subtitle: `${p.from} to ${p.to}`,
    columns: [{ label: 'Account code' }, { label: 'Account name', width: 42 }, { label: 'Opening Dr', type: 'money' }, { label: 'Opening Cr', type: 'money' }, { label: 'Debit', type: 'money' }, { label: 'Credit', type: 'money' }, { label: 'Ending Dr', type: 'money' }, { label: 'Ending Cr', type: 'money' }],
    rows: [...rows.map((a) => ({ cells: [a.code, a.name, Math.max(a.opening, 0), Math.max(-a.opening, 0), a.debit, a.credit, Math.max(a.ending, 0), Math.max(-a.ending, 0)], style: a.is_header ? 'bold' : '' })),
      { cells: ['', 'TOTAL', t.opening_debit, t.opening_credit, t.debit, t.credit, t.ending_debit, t.ending_credit], style: 'total' }],
  }]);
}

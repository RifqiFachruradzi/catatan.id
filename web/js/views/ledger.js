import { state, capi, esc, $, on, money, money2, fmtDate, go, qs, setQs, options, exportXlsx, tableToSheet, printHead, printView,
  checkBadge, todayStr, accountsPostable } from '../core.js';

export async function render(view) {
  return generalLedger(view);   // the Trial Balance lives in opening.js (with the opening-balance input)
}

function dimFilters(q) {
  const L = state.lookups;
  // Business Area / Segment are attributes of the branches (Master Data Perusahaan → Cabang)
  const distinct = (k) => [...new Set(L.branches.map((b) => b[k]).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'id'));
  const pick = (id, k, empty) => `<select id="${id}"><option value="">${empty}</option>${distinct(k).map((x) => `<option value="${esc(x)}" ${x === q.get(id === 'f-ba' ? 'ba' : 'seg') ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`;
  return `<label>Branch<select id="f-branch">${options(L.branches, q.get('branch'), { empty: 'All branches' })}</select></label>
    <label>Business Area${pick('f-ba', 'business_area', 'All business areas')}</label>
    <label>Segment${pick('f-seg', 'segment', 'All segments')}</label>
    <label>Cost center<select id="f-cc">${options(L.cost_centers, q.get('cc'), { label: (c) => `${c.code} · ${c.name}`, empty: 'All cost centers' })}</select></label>`;
}

// =============================================================== GL
async function generalLedger(view) {
  const q = qs();
  const today = todayStr();
  const p = { account: q.get('account') || '', account_to: q.get('account_to') || '', from: q.get('from') || `${today.slice(0, 7)}-01`, to: q.get('to') || today,
    branch: q.get('branch') || '', ba: q.get('ba') || '', seg: q.get('seg') || '', cc: q.get('cc') || '' };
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
    setQs({ account: $('#f-acct', view).value.trim(), account_to: $('#f-acct2', view).value.trim(), from: $('#f-from', view).value, to: $('#f-to', view).value, branch: $('#f-branch', view).value, ba: $('#f-ba', view).value, seg: $('#f-seg', view).value, cc: $('#f-cc', view).value });
    generalLedger(view);
  };
  $('#pdf', view).onclick = printView;
  const r = await capi(`/ledger?${new URLSearchParams(Object.entries(p).filter(([, v]) => v))}`);
  const box = $('#gl', view);
  if (!r.accounts.length) { box.innerHTML = '<div class="empty">No postings for the selection.</div>'; return; }
  box.innerHTML = `${(p.branch || p.ba || p.seg || p.cc) ? '<div class="alert info">ℹ Dimension filter applied: opening balances are shown as zero because COA openings are not allocated to branches / business areas / segments / cost centers.</div>' : ''}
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

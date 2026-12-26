import { reset, state, capi, api, esc, $, $$, on, h, can, modal, toast, errToast, options, money, money2, fmtDate, fmtDateTime, go, qs, setQs,
  statusBadge, pager, confirmDialog, fileToBase64, download, exportXlsx, todayStr, accountsPostable, printHead, printView } from '../core.js';

export async function render(view, { parts }) {
  if (parts[0] === 'new') return editor(view, null);
  if (parts[0] && parts[1] === 'edit') return editor(view, +parts[0]);
  if (parts[0]) return detail(view, +parts[0]);
  return list(view);
}

// ============================================================== LIST
async function list(view) {
  reset(view);
  const q = qs();
  const status = q.get('status') || '';
  const params = { status, type: q.get('type') || '', from: q.get('from') || '', to: q.get('to') || '', q: q.get('q') || '',
    account: q.get('account') || '', page: +(q.get('page') || 1), sort: q.get('sort') || 'date', dir: q.get('dir') || 'desc', size: 25 };
  const types = state.journalTypes;
  view.innerHTML = `
  <div class="page-head"><div><h1>Transactions</h1><div class="sub">Journal register · double-entry · maker-checker approval workflow</div></div>
    <div class="actions">
      ${can.write() ? `<div class="seg" id="new-type"><button class="on" data-t="GJ">+ General Journal</button></div>
      <select id="new-sel" class="btn"><option value="">+ New by type…</option>${Object.entries(types).filter(([k]) => !['CL', 'EL'].includes(k)).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>
      <button class="btn" id="import">⇪ Import Excel</button>` : ''}
      <button class="btn" id="xls">⬇ Excel</button></div></div>
  <div class="tabs" id="tabs">${[['', 'All'], ['DRAFT', 'Draft'], ['SUBMITTED', 'Awaiting approval'], ['POSTED', 'Posted'], ['REJECTED', 'Rejected'], ['VOID', 'Void']]
    .map(([k, l]) => `<a data-s="${k}" class="${status === k ? 'on' : ''}">${l} <span class="dim" data-count="${k}"></span></a>`).join('')}</div>
  <div class="filters">
    <label style="min-width:220px">Search<input id="f-q" value="${esc(params.q)}" placeholder="Number, description, reference, party"></label>
    <label>Type<select id="f-type"><option value="">All types</option>${Object.entries(types).map(([k, v]) => `<option value="${k}" ${params.type === k ? 'selected' : ''}>${k} · ${esc(v)}</option>`).join('')}</select></label>
    <label>From<input type="date" id="f-from" value="${params.from}"></label>
    <label>To<input type="date" id="f-to" value="${params.to}"></label>
    <label>Account<input id="f-acct" value="${esc(params.account)}" placeholder="e.g. 1-1201" style="width:110px"></label>
    <button class="btn" id="f-apply">Apply</button><button class="btn btn-ghost" id="f-reset">Reset</button>
  </div>
  <div id="bulk" class="row hidden" style="margin-bottom:10px"><span id="bulk-n"></span><button class="btn btn-good btn-sm" id="bulk-approve">✓ Approve selected</button></div>
  <div id="tbl"><div class="empty">Loading…</div></div>`;

  const qstr = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v !== null)).toString();
  const r = await capi(`/journals?${qstr}`);
  Object.entries({ '': Object.entries(r.status_counts).filter(([k]) => k !== 'VOID').reduce((a, [, v]) => a + v, 0), ...r.status_counts })
    .forEach(([k, v]) => { const el = view.querySelector(`[data-count="${k}"]`); if (el) el.textContent = `(${v})`; });
  const showCheck = can.approve() && status === 'SUBMITTED';
  const sortTh = (k, l, cls = '') => `<th class="sortable ${cls}" data-sort="${k}">${l}${params.sort === k ? `<span class="arrow">${params.dir === 'asc' ? '▲' : '▼'}</span>` : ''}</th>`;
  $('#tbl', view).innerHTML = `<div class="table-wrap"><table class="t"><thead><tr>${showCheck ? '<th class="no-export"><input type="checkbox" id="chk-all"></th>' : ''}
    ${sortTh('date', 'Date')}${sortTh('number', 'Number')}${sortTh('type', 'Type')}${sortTh('description', 'Description')}<th>Party / Ref</th><th>Branch</th>${sortTh('total', 'Amount', 'num')}${sortTh('status', 'Status')}<th>📎</th></tr></thead>
    <tbody>${r.items.length ? r.items.map((j) => `<tr class="clickable" data-id="${j.id}">${showCheck ? `<td><input type="checkbox" class="chk" value="${j.id}"></td>` : ''}
      <td>${fmtDate(j.date)}</td><td class="mono">${esc(j.number)}</td><td><span title="${esc(types[j.journal_type])}">${j.journal_type}</span></td>
      <td class="wrap">${esc(j.description)}</td><td class="small">${esc(j.counterparty || '')}<div class="dim">${esc(j.reference || '')}</div></td><td>${esc(j.branch || '')}</td>
      <td class="num" data-v="${j.total}">${money(j.total)}${j.currency !== 'IDR' ? ` <span class="dim small">${j.currency}</span>` : ''}</td><td>${statusBadge(j.status)}</td><td>${j.attachments ? `📎${j.attachments}` : ''}</td></tr>`).join('')
      : `<tr><td colspan="10" class="empty">No journals match the filters.</td></tr>`}</tbody></table></div>`;
  $('#tbl', view).appendChild(pager(r.total, r.page, r.size, (p) => { setQs({ ...params, page: p, size: '' }); list(view); }));

  const nav = (patch) => { setQs({ ...params, ...patch, size: '' }); list(view); };
  on($('#tabs', view), 'click', 'a', (e, a) => nav({ status: a.dataset.s, page: 1 }));
  $('#f-apply', view).onclick = () => nav({ q: $('#f-q', view).value, type: $('#f-type', view).value, from: $('#f-from', view).value, to: $('#f-to', view).value, account: $('#f-acct', view).value.trim(), page: 1 });
  $('#f-q', view).addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#f-apply', view).click(); });
  $('#f-reset', view).onclick = () => { setQs({}); list(view); };
  on($('#tbl', view), 'click', 'th[data-sort]', (e, th) => nav({ sort: th.dataset.sort, dir: params.sort === th.dataset.sort && params.dir === 'desc' ? 'asc' : 'desc' }));
  on($('#tbl', view), 'click', 'tr[data-id]', (e, tr) => { if (e.target.closest('input')) return; go(`#/journals/${tr.dataset.id}`); });
  $('#new-type', view)?.addEventListener('click', () => go('#/journals/new?type=GJ'));
  $('#new-sel', view)?.addEventListener('change', (e) => e.target.value && go(`#/journals/new?type=${e.target.value}`));
  $('#import', view)?.addEventListener('click', () => importDialog(view));
  if (showCheck) {
    const upd = () => { const n = $$('.chk:checked', view).length; $('#bulk', view).classList.toggle('hidden', !n); $('#bulk-n', view).textContent = `${n} selected`; };
    on(view, 'change', '.chk', upd);
    $('#chk-all', view).onchange = (e) => { $$('.chk', view).forEach((c) => { c.checked = e.target.checked; }); upd(); };
    $('#bulk-approve', view).onclick = async () => {
      const ids = $$('.chk:checked', view).map((c) => +c.value);
      try {
        const res = await capi('/journals/bulk-approve', { method: 'POST', body: { ids } });
        toast(`${res.approved.length} approved${res.errors.length ? `, ${res.errors.length} failed: ${res.errors[0].error}` : ''}`, res.errors.length ? 'err' : 'ok');
        window.dispatchEvent(new Event('app:pending')); list(view);
      } catch (err) { errToast(err); }
    };
  }
  $('#xls', view).onclick = async () => {
    const all = await capi(`/journals?${new URLSearchParams({ ...Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '')), size: 500, page: 1 })}`);
    exportXlsx('Journal-Register', [{ name: 'Journals', title: `Journal Register — ${state.lookups.company.name}`, subtitle: `${all.total} journals (first 500)`,
      columns: [{ label: 'Date' }, { label: 'Number', width: 20 }, { label: 'Type' }, { label: 'Description', width: 50 }, { label: 'Counterparty', width: 28 }, { label: 'Reference' }, { label: 'Branch' }, { label: 'Currency' }, { label: 'Amount (IDR)', type: 'money' }, { label: 'Status' }, { label: 'Created by', width: 24 }],
      rows: all.items.map((j) => [j.date, j.number, j.journal_type, j.description, j.counterparty || '', j.reference || '', j.branch || '', j.currency, j.total, j.status, j.created_by_name]) }]);
  };
}

function importDialog(view) {
  modal({
    title: 'Import journals from Excel / CSV', wide: true,
    body: `<p class="muted">One row per journal line. Rows sharing a <code>journal_ref</code> form one journal. Every journal is validated (balanced, postable accounts, open period) and the whole file is rejected if any row fails. Imported journals are created as <b>DRAFT</b> and follow the approval workflow.</p>
      <p><a id="tpl">⬇ Download the Excel template</a> (includes the account list and journal types)</p>
      <div class="dropzone" id="dz">Drop an .xlsx or .csv file here, or click to choose<input type="file" id="file" accept=".xlsx,.csv" class="hidden"></div>
      <div id="imp-res" style="margin-top:12px"></div>`,
    foot: '<button class="btn" data-close>Close</button>',
    onOpen: (el) => {
      $('#tpl', el).onclick = () => download(`/api/c/${state.cid}/journals/import-template`);
      const dz = $('#dz', el), inp = $('#file', el);
      dz.onclick = () => inp.click();
      dz.ondragover = (e) => { e.preventDefault(); dz.classList.add('over'); };
      dz.ondragleave = () => dz.classList.remove('over');
      const send = async (file) => {
        dz.classList.remove('over');
        $('#imp-res', el).innerHTML = '<div class="empty">Validating…</div>';
        try {
          const r = await capi('/journals/import', { method: 'POST', body: { filename: file.name, data: await fileToBase64(file) } });
          $('#imp-res', el).innerHTML = r.errors.length
            ? `<div class="alert err">✕ Import rejected — ${r.errors.length} error(s). Nothing was saved.</div><div class="table-wrap"><table class="t"><thead><tr><th>Row</th><th>Error</th></tr></thead><tbody>${r.errors.map((x) => `<tr><td>${esc(x.row)}</td><td>${esc(x.error)}</td></tr>`).join('')}</tbody></table></div>`
            : `<div class="alert ok">✓ ${r.created} journal(s) imported as DRAFT.</div>`;
          if (!r.errors.length) setTimeout(() => list(view), 300);
        } catch (err) { $('#imp-res', el).innerHTML = `<div class="alert err">${esc(err.message)}</div>`; }
      };
      dz.ondrop = (e) => { e.preventDefault(); if (e.dataTransfer.files[0]) send(e.dataTransfer.files[0]); };
      inp.onchange = () => inp.files[0] && send(inp.files[0]);
    },
  });
}

// ============================================================ DETAIL
async function detail(view, id) {
  reset(view);
  const j = await capi(`/journals/${id}`);
  const type = state.journalTypes[j.journal_type];
  const td = j.lines.reduce((a, l) => a + l.debit, 0), tc = j.lines.reduce((a, l) => a + l.credit, 0);
  const editable = ['DRAFT', 'REJECTED'].includes(j.status) && j.period_status === 'OPEN';
  const btns = [];
  if (can.write() && editable) btns.push(`<a class="btn" href="#/journals/${id}/edit">✎ Edit</a>`, '<button class="btn btn-gold" data-act="submit">Submit for approval</button>', '<button class="btn btn-danger" data-act="void">Void</button>');
  if (can.approve() && j.status === 'SUBMITTED') btns.push('<button class="btn btn-good" data-act="approve">✓ Approve &amp; post</button>', '<button class="btn btn-danger" data-act="reject">✕ Reject</button>');
  if (can.write() && j.status === 'POSTED' && !j.reversed_by.length && !['CL', 'EL', 'RV'].includes(j.journal_type)) btns.push('<button class="btn" data-act="reverse">↺ Reverse</button>');
  view.innerHTML = `
  ${printHead(`Journal Voucher ${j.number}`, fmtDate(j.date))}
  <div class="page-head"><div><h1>${esc(j.number)} ${statusBadge(j.status)}</h1><div class="sub">${esc(type)} · ${fmtDate(j.date)} · period ${j.period_status === 'CLOSED' ? '<span class="badge b-closed">CLOSED</span>' : '<span class="badge b-open">OPEN</span>'}</div></div>
    <div class="actions"><a class="btn btn-ghost" href="#/journals">← Register</a>${btns.join('')}<button class="btn" id="pdf">⎙ Voucher</button></div></div>
  ${j.status === 'REJECTED' ? `<div class="alert err">✕ Rejected: ${esc(j.reject_reason)}</div>` : ''}
  ${j.reversal_of ? `<div class="alert info">↺ This journal reverses <a href="#/journals/${j.reversal_of}">journal #${j.reversal_of}</a>.</div>` : ''}
  ${j.reversed_by.length ? `<div class="alert warn">↺ Reversed by <a href="#/journals/${j.reversed_by[0].id}">${esc(j.reversed_by[0].number)}</a>.</div>` : ''}
  <div class="grid g3" style="margin-bottom:16px">
    <div class="card"><div class="dim small">Description</div><div style="margin-top:4px">${esc(j.description)}</div></div>
    <div class="card"><div class="dim small">Counterparty · Reference</div><div style="margin-top:4px">${j.partner_id ? `<a href="#/${j.lines.some((l) => l.partner_id === j.partner_id && l.account_type === 'AP') ? 'ap' : 'ar'}?tab=statement&partner=${j.partner_id}">${esc(j.partner_code)}</a> ` : ''}${esc(j.counterparty || '—')} · <span class="mono">${esc(j.reference || '—')}</span>${j.due_date ? ` · due <b>${fmtDate(j.due_date)}</b>` : ''}</div>
      <div class="dim small" style="margin-top:8px">Branch · Currency</div><div>${esc(j.branch_name || '—')} · ${esc(j.currency)}${j.currency !== 'IDR' ? ` @ ${new Intl.NumberFormat('id-ID').format(j.rate)}` : ''}</div></div>
    <div class="card"><div class="dim small">Workflow</div><div class="small" style="margin-top:4px;line-height:1.8">
      Prepared: <b>${esc(j.created_by_name || '')}</b> ${fmtDateTime(j.created_at)}<br>Submitted: <b>${esc(j.submitted_by_name || '—')}</b> ${fmtDateTime(j.submitted_at)}<br>Approved/posted: <b>${esc(j.approved_by_name || '—')}</b> ${fmtDateTime(j.posted_at)}</div></div>
  </div>
  <div class="table-wrap"><table class="t"><thead><tr><th>#</th><th>Account</th><th>Cost center</th><th>Line description</th>${j.currency !== 'IDR' ? `<th class="num">Debit ${j.currency}</th><th class="num">Credit ${j.currency}</th>` : ''}<th class="num">Debit (IDR)</th><th class="num">Credit (IDR)</th></tr></thead>
    <tbody>${j.lines.map((l) => `<tr><td>${l.line_no}</td><td><a href="#/ledger?account=${encodeURIComponent(l.account_code)}&from=${j.date.slice(0, 8)}01&to=${j.date}"><span class="mono">${esc(l.account_code)}</span></a> ${esc(l.account_name)}</td>
      <td>${esc(l.cost_center_code || '')}</td><td>${esc(l.description || '')}${l.partner_code ? ` <a class="badge b-open" href="#/${l.account_type === 'AP' ? 'ap' : 'ar'}?tab=statement&partner=${l.partner_id}" title="${esc(l.partner_name)}">${esc(l.partner_code)}</a>` : ''}${l.applies_to ? ` <a class="badge b-posted" href="#/journals/${l.applies_to}" title="Settles this invoice">→ ${esc(l.applies_to_number || l.applies_to)}</a>` : ''}${l.item_code ? ` <a class="badge b-draft" href="#/inventory/${l.item_id}" title="${esc(l.item_name)}">${esc(l.item_code)}${l.qty ? ` · ${new Intl.NumberFormat('id-ID', { maximumFractionDigits: 3 }).format(Math.abs(l.qty))} ${esc(l.item_unit)}` : ''}${l.warehouse_code ? ` @ ${esc(l.warehouse_code)}` : ''}</a>` : ''}</td>${j.currency !== 'IDR' ? `<td class="num">${l.debit_fc ? money2(l.debit_fc) : ''}</td><td class="num">${l.credit_fc ? money2(l.credit_fc) : ''}</td>` : ''}
      <td class="num">${l.debit ? money2(l.debit) : ''}</td><td class="num">${l.credit ? money2(l.credit) : ''}</td></tr>`).join('')}</tbody>
    <tfoot><tr><td colspan="${j.currency !== 'IDR' ? 6 : 4}">Total ${td === tc ? '<span class="check ok">✓ Balanced</span>' : '<span class="check bad">✕ Unbalanced</span>'}</td><td class="num">${money2(td)}</td><td class="num">${money2(tc)}</td></tr></tfoot></table></div>
  <div class="grid g2" style="margin-top:16px">
    <div class="card no-print"><div class="card-head"><h3>Supporting documents</h3><span class="sub">Invoices, receipts, contracts (PDF, image, Excel, Word · max 5 MB)</span></div>
      <div id="atts">${j.attachments.length ? `<div class="table-wrap"><table class="t"><tbody>${j.attachments.map((a) => `<tr><td>📎 <a data-dl="${a.id}">${esc(a.filename)}</a></td><td class="dim small">${(a.size / 1024).toFixed(0)} KB · ${fmtDateTime(a.uploaded_at)}</td><td>${can.write() && j.status !== 'POSTED' ? `<button class="btn btn-sm btn-danger" data-del="${a.id}">Remove</button>` : ''}</td></tr>`).join('')}</tbody></table></div>` : '<div class="dim">No documents attached.</div>'}</div>
      ${can.write() ? '<div class="dropzone" id="dz" style="margin-top:10px">Drop a file or click to attach<input type="file" id="file" class="hidden"></div>' : ''}</div>
    <div class="card"><div class="card-head"><h3>Audit trail</h3><span class="sub">Immutable history of this transaction</span></div>
      <ul class="timeline">${j.history.map((x) => `<li><b>${esc(x.action)}</b> · ${esc(x.user || 'system')} <span class="dim">${fmtDateTime(x.ts)}</span>${x.details ? `<div class="dim small mono" style="word-break:break-all">${esc(x.details).slice(0, 300)}</div>` : ''}</li>`).join('')}</ul></div>
  </div>`;

  $('#pdf', view).onclick = printView;
  on(view, 'click', '[data-dl]', (e, a) => download(`/api/c/${state.cid}/attachments/${a.dataset.dl}`));
  on(view, 'click', '[data-del]', async (e, b) => {
    if (!await confirmDialog('Remove attachment', 'Remove this document from the journal?', { danger: true, okText: 'Remove' })) return;
    try { await api(`/api/c/${state.cid}/attachments/${b.dataset.del}`, { method: 'DELETE', body: {} }); detail(view, id); } catch (err) { errToast(err); }
  });
  const dz = $('#dz', view);
  if (dz) {
    const inp = $('#file', view);
    const send = async (file) => {
      try { await capi(`/journals/${id}/attachments`, { method: 'POST', body: { filename: file.name, mime: file.type, data: await fileToBase64(file) } }); toast('Document attached', 'ok'); detail(view, id); } catch (err) { errToast(err); }
    };
    dz.onclick = () => inp.click();
    dz.ondragover = (e) => { e.preventDefault(); dz.classList.add('over'); };
    dz.ondragleave = () => dz.classList.remove('over');
    dz.ondrop = (e) => { e.preventDefault(); e.dataTransfer.files[0] && send(e.dataTransfer.files[0]); };
    inp.onchange = () => inp.files[0] && send(inp.files[0]);
  }
  on(view, 'click', '[data-act]', async (e, b) => {
    const act = b.dataset.act;
    const body = {};
    if (act === 'reject') { const r = await confirmDialog('Reject journal', `Reject ${j.number} and return it to the preparer?`, { danger: true, okText: 'Reject', input: 'Reason (required)' }); if (!r) return; body.reason = r; }
    if (act === 'void' && !await confirmDialog('Void journal', `Void ${j.number}? It will be kept in the audit trail but excluded from all reports.`, { danger: true, okText: 'Void' })) return;
    if (act === 'approve' && !await confirmDialog('Approve & post', `Post ${j.number} (${money2(td)}) to the General Ledger? Posted journals can only be corrected by reversal.`, { okText: 'Approve & post' })) return;
    if (act === 'reverse') {
      const d = await confirmDialog('Reverse journal', `Create a reversing draft journal for ${j.number}? Enter the reversal date (YYYY-MM-DD):`, { okText: 'Create reversal', input: 'Reversal date' });
      if (!d) return; body.date = d;
    }
    try {
      const r = await capi(`/journals/${id}/${act}`, { method: 'POST', body });
      toast({ submit: 'Submitted for approval', approve: 'Approved and posted to the ledger', reject: 'Journal rejected', void: 'Journal voided', reverse: 'Reversal draft created' }[act], 'ok');
      window.dispatchEvent(new Event('app:pending'));
      if (act === 'reverse') go(`#/journals/${r.id}`); else detail(view, id);
    } catch (err) { errToast(err); }
  });
}

// ============================================================ EDITOR
function acctByType(type, nameHint) {
  const list = accountsPostable().filter((a) => a.account_type === type);
  return (nameHint ? list.find((a) => a.name.toLowerCase().includes(nameHint)) : null) || list[0];
}
const taxRate = (code) => {
  const t = state.lookups.tax_codes.find((x) => x.code === code);
  return t ? t.rate * t.dpp_factor / 100 : 0;
};
const taxOpts = (types, sel) => state.lookups.tax_codes.filter((t) => types.includes(t.tax_type)).map((t) => `<option value="${t.code}" ${t.code === sel ? 'selected' : ''}>${esc(t.name)}</option>`).join('');
const acctOpts = (filter, sel) => accountsPostable().filter(filter).map((a) => `<option value="${a.id}" ${a.id === sel ? 'selected' : ''}>${esc(a.code)} · ${esc(a.name)}</option>`).join('');
const r2 = (v) => Math.round(v * 100) / 100;
// Accepts 1500000 · 1500000.50 · 1.500.000 · 1.500.000,50 (id-ID) · 1,500,000.50 (en)
const num = (v) => {
  let s = String(v ?? '').trim().replace(/\s/g, '');
  if (!s) return 0;
  if (/^-?\d{1,3}(\.\d{3})+(,\d+)?$/.test(s)) s = s.replace(/\./g, '').replace(',', '.');
  else if (/^-?\d+,\d{1,2}$/.test(s)) s = s.replace(',', '.');
  else s = s.replace(/,/g, '');
  const n = Number(s);
  return Number.isFinite(n) ? n : NaN;
};

// item rows inside a quick form: item, quantity, unit price / cost
const qItems = (filter) => (state.lookups.items || []).filter((i) => i.is_active && filter(i));
const itemRowsHtml = (filter, priceLabel) => `<div class="full"><table class="t qitems"><thead><tr><th style="width:40%">Item</th><th class="num">Qty</th><th class="num">${priceLabel} (Rp / unit)</th><th class="num">Amount</th><th></th></tr></thead><tbody>
  ${[0, 1].map(() => qRow(filter)).join('')}</tbody></table><button class="btn btn-sm" data-qadd style="margin-top:6px">+ Item</button></div>`;
const qRow = (filter) => `<tr class="qi"><td><select class="qi-it"><option value="">—</option>${qItems(filter).map((i) => `<option value="${i.id}" data-price="${i.sale_price}">${esc(i.code)} · ${esc(i.name)}</option>`).join('')}</select></td>
  <td><input class="qi-q num" inputmode="decimal"></td><td><input class="qi-p num" inputmode="decimal"></td><td class="num qi-amt dim">–</td><td><button class="btn btn-sm btn-ghost" data-qdel tabindex="-1">✕</button></td></tr>`;
const readItemRows = (form) => [...form.querySelectorAll('tr.qi')].map((tr) => ({
  item: (state.lookups.items || []).find((i) => i.id === +tr.querySelector('.qi-it').value), qty: num(tr.querySelector('.qi-q').value), price: num(tr.querySelector('.qi-p').value),
})).filter((r) => r.item && r.qty > 0);
function initItemRows(box, filter, { fillPrice }) {
  const tb = box.querySelector('table.qitems tbody');
  if (!tb) return;
  const upd = (tr) => { const q = num(tr.querySelector('.qi-q').value), pr = num(tr.querySelector('.qi-p').value); tr.querySelector('.qi-amt').textContent = q > 0 && pr > 0 ? money(r2(q * pr) * 100, { unit: 1 }) : '–'; };
  box.addEventListener('change', (e) => {
    if (!e.target.classList.contains('qi-it')) return;
    const tr = e.target.closest('tr'), opt = e.target.selectedOptions[0];
    if (fillPrice && opt?.dataset.price && !tr.querySelector('.qi-p').value) tr.querySelector('.qi-p').value = +opt.dataset.price / 100;
    upd(tr);
  });
  box.addEventListener('input', (e) => { const tr = e.target.closest('tr.qi'); if (tr) upd(tr); });
  box.addEventListener('click', (e) => {
    if (e.target.closest('[data-qadd]')) { e.preventDefault(); tb.insertAdjacentHTML('beforeend', qRow(filter)); }
    const del = e.target.closest('[data-qdel]');
    if (del) { e.preventDefault(); if (tb.rows.length > 1) del.closest('tr').remove(); }
  });
}
const isGoods = (i) => (state.lookups.accounts.find((a) => a.id === i.account_id)?.account_type === 'INVENTORY') && i.revenue_account_id;
const anyInventory = () => true;
const whList = () => (state.lookups.warehouses || []).filter((w) => w.is_active);
const whSelect = (name, label, { empty } = {}) => (whList().length > 1
  ? `<label>${label}<select name="${name}">${empty ? `<option value="">${empty}</option>` : ''}${whList().map((w) => `<option value="${w.id}">${esc(w.code)} · ${esc(w.name)}</option>`).join('')}</select></label>` : '');
const whQ = (wh) => (wh ? `&warehouse=${wh}` : '');

const QUICK = {
  SJ: {
    title: 'Sales invoice → automatic journal (AR, revenue by item, PPN Keluaran, COGS at moving-average cost)',
    form: () => `${itemRowsHtml(isGoods, 'Unit price')}
      <label>Other revenue (services) account<select name="rev">${acctOpts((a) => a.category === 'REVENUE' && a.account_type !== 'SALES_RETURN')}</select></label>
      <label>Other revenue / DPP (Rp)<input name="dpp" class="num" placeholder="0"></label>
      <label>PPN<select name="ppn"><option value="">No PPN</option>${taxOpts(['PPN_OUT'], 'PPN-K-12')}</select></label>
      <label>Settlement<select name="settle"><option value="ar">On credit (Accounts Receivable)</option><option value="cash">Cash / bank</option></select></label>
      ${whSelect('wh', 'Ship from warehouse')}`,
    init: (box) => initItemRows(box, isGoods, { fillPrice: true }),
    build: async (f, form, ctx) => {
      const rows = readItemRows(form);
      const other = num(f.dpp) || 0;
      if (!rows.length && !other) throw new Error('Enter at least one item line or an other-revenue amount.');
      if (rows.some((r) => !(r.price > 0))) throw new Error('Every item line needs a unit price.');
      const rev = [], cogs = [];
      for (const r of rows) {
        const amt = r2(r.qty * r.price);
        rev.push({ account_id: r.item.revenue_account_id || +f.rev, credit: amt, description: `${r.item.name} (${r.qty} x ${r.price})`, item_id: r.item.id, qty: r.qty });
        const c = await capi(`/items/${r.item.id}/cost?date=${ctx.date}&qty=${r.qty}${ctx.id ? `&exclude=${ctx.id}` : ''}${whQ(f.wh)}`);
        if (!c.available) throw new Error(`${r.item.code}: only ${c.warehouse_on_hand ?? c.on_hand} available${f.wh ? ' in that warehouse' : ''} on ${ctx.date}.`);
        cogs.push({ account_id: r.item.cogs_account_id || acctByType('COGS').id, debit: c.cost / 100, description: `HPP ${r.item.name}`, item_id: r.item.id, qty: r.qty },
          { account_id: r.item.account_id, credit: c.cost / 100, description: `Issue ${r.item.name}`, item_id: r.item.id, qty: r.qty, warehouse_id: +f.wh || null });
      }
      if (other) rev.push({ account_id: +f.rev, credit: other, description: 'Revenue (DPP)' });
      const dpp = r2(rev.reduce((t, l) => t + l.credit, 0)), ppn = f.ppn ? r2(dpp * taxRate(f.ppn)) : 0;
      const dr = f.settle === 'cash' ? acctByType('BANK') : acctByType('AR');
      const lines = [{ account_id: dr.id, debit: r2(dpp + ppn), description: 'Invoice incl. PPN' }, ...rev];
      if (ppn) lines.push({ account_id: acctByType('VAT_OUT').id, credit: ppn, description: `PPN Keluaran ${f.ppn}`, tax_code: f.ppn });
      return [...lines, ...cogs];
    },
  },
  PJ: {
    title: 'Purchase invoice → automatic journal (items into stock, expense, PPN Masukan, PPh withholding, AP)',
    form: () => `${itemRowsHtml(anyInventory, 'Unit cost')}<label>Other debit account<select name="acct">${acctOpts((a) => ['ASSET', 'COGS', 'OPEX'].includes(a.category) && ['INVENTORY', 'GENERAL', 'FIXED_ASSET', 'COGS', 'PREPAID'].includes(a.account_type))}</select></label>
      <label>Other amount / DPP (Rp)<input name="dpp" class="num" placeholder="0"></label>
      <label>PPN Masukan<select name="ppn"><option value="">No PPN</option>${taxOpts(['PPN_IN'], 'PPN-M-12')}</select></label>
      <label>Withholding (services)<select name="wht"><option value="">None</option>${taxOpts(['PPH23', 'PPH4_2'])}</select></label>
      <label>Settlement<select name="settle"><option value="ap">On credit (Accounts Payable)</option><option value="cash">Cash / bank</option></select></label>
      ${whSelect('wh', 'Receive into warehouse')}
      <div class="dim small full">Purchases ordered on a PO: use Purchasing → receive goods and record the supplier invoice there (three-way match).</div>`,
    init: (box) => initItemRows(box, anyInventory, { fillPrice: false }),
    build: (f, form) => {
      const rows = readItemRows(form || document.createElement('form'));
      if (rows.some((r) => !(r.price > 0))) throw new Error('Every item line needs a unit cost.');
      const other = num(f.dpp) || 0;
      const itemLines = rows.map((r) => ({ account_id: r.item.account_id, debit: r2(r.qty * r.price), description: `${r.item.name} (${r.qty} x ${r.price})`, item_id: r.item.id, qty: r.qty, warehouse_id: +f.wh || null }));
      if (!itemLines.length && !other) throw new Error('Enter at least one item line or an other amount.');
      const acct = state.lookups.accounts.find((a) => a.id === +f.acct);
      if (other && acct?.account_type === 'INVENTORY') throw new Error('Purchases into an inventory account go on item lines (item, quantity, unit cost).');
      const dpp = r2(itemLines.reduce((t, l) => t + l.debit, 0) + other);
      const ppn = f.ppn ? r2(dpp * taxRate(f.ppn)) : 0, wht = f.wht ? r2(other * taxRate(f.wht)) : 0;
      const whtAcct = f.wht ? state.lookups.tax_codes.find((t) => t.code === f.wht).account_id : null;
      const cr = f.settle === 'cash' ? acctByType('BANK') : acctByType('AP');
      const lines = [...itemLines, ...(other ? [{ account_id: +f.acct, debit: other, description: 'Purchase (DPP)' }] : [])];
      if (ppn) lines.push({ account_id: acctByType('VAT_IN').id, debit: ppn, description: `PPN Masukan ${f.ppn}`, tax_code: f.ppn });
      if (wht) lines.push({ account_id: whtAcct, credit: wht, description: `Withholding ${f.wht}`, tax_code: f.wht });
      lines.push({ account_id: cr.id, credit: r2(dpp + ppn - wht), description: 'Amount payable' });
      return lines;
    },
  },
  CR: {
    title: 'Cash receipt → automatic journal (bank, PPh 23 withheld by customer, AR)',
    form: () => `<label>Bank / cash<select name="bank">${acctOpts((a) => ['BANK', 'CASH'].includes(a.account_type))}</select></label>
      <label>Credit account<select name="cr">${acctOpts((a) => ['AR', 'IC_RECEIVABLE'].includes(a.account_type) || a.category === 'OTHER_INCOME')}</select></label>
      <label>Gross amount (Rp)<input name="amt" class="num" required></label>
      <label>PPh 23 withheld by customer (Rp)<input name="wht" class="num" placeholder="0"></label>`,
    build: (f) => {
      const amt = num(f.amt), wht = num(f.wht);
      const lines = [{ account_id: +f.bank, debit: r2(amt - wht), description: 'Received' }];
      if (wht) lines.push({ account_id: acctByType('PREPAID_TAX', '23').id, debit: wht, description: 'PPh 23 withheld (bukti potong)' });
      lines.push({ account_id: +f.cr, credit: amt, description: 'Settlement' });
      return lines;
    },
  },
  CD: {
    title: 'Cash disbursement → automatic journal',
    form: () => `<label>Debit account<select name="dr">${acctOpts((a) => ['OPEX', 'COGS', 'OTHER_EXPENSE'].includes(a.category) || ['AP', 'IC_PAYABLE', 'ACCRUED', 'PREPAID'].includes(a.account_type))}</select></label>
      <label>Bank / cash<select name="bank">${acctOpts((a) => ['BANK', 'CASH'].includes(a.account_type))}</select></label>
      <label>Amount / DPP (Rp)<input name="amt" class="num" required></label>
      <label>PPN Masukan<select name="ppn"><option value="">No PPN</option>${taxOpts(['PPN_IN'])}</select></label>
      <label>Withholding<select name="wht"><option value="">None</option>${taxOpts(['PPH23', 'PPH4_2'])}</select></label>`,
    build: (f) => {
      const amt = num(f.amt), ppn = f.ppn ? r2(amt * taxRate(f.ppn)) : 0, wht = f.wht ? r2(amt * taxRate(f.wht)) : 0;
      const lines = [{ account_id: +f.dr, debit: amt, description: '' }];
      if (ppn) lines.push({ account_id: acctByType('VAT_IN').id, debit: ppn, description: 'PPN Masukan', tax_code: f.ppn });
      if (wht) lines.push({ account_id: state.lookups.tax_codes.find((t) => t.code === f.wht).account_id, credit: wht, description: `Withholding ${f.wht}`, tax_code: f.wht });
      lines.push({ account_id: +f.bank, credit: r2(amt + ppn - wht), description: 'Paid' });
      return lines;
    },
  },
  PY: {
    title: 'Payroll → automatic journal (salary expense, PPh 21 TER, net pay)',
    form: () => `<label>Salary expense<select name="exp">${acctOpts((a) => a.account_type === 'SALARY')}</select></label>
      <label>Gross salaries (Rp)<input name="gross" class="num" required></label>
      <label>PPh 21 effective rate (%)<input name="rate" class="num" value="${state.lookups.tax_codes.find((t) => t.tax_type === 'PPH21')?.rate ?? 5}"></label>
      <label>Paid from<select name="bank">${acctOpts((a) => a.account_type === 'BANK')}</select></label>`,
    build: (f) => {
      const g = num(f.gross), p = r2(g * num(f.rate) / 100);
      return [{ account_id: +f.exp, debit: g, description: 'Gross salaries' }, { account_id: acctByType('WHT_PPH21').id, credit: p, description: 'PPh 21 withheld', tax_code: 'PPH21-TER' }, { account_id: +f.bank, credit: r2(g - p), description: 'Net pay' }];
    },
  },
  FA: {
    title: 'Fixed asset acquisition → automatic journal',
    form: () => `<label>Asset account<select name="asset">${acctOpts((a) => a.account_type === 'FIXED_ASSET')}</select></label>
      <label>Cost (Rp)<input name="cost" class="num" required></label>
      <label>PPN Masukan<select name="ppn"><option value="">No PPN</option>${taxOpts(['PPN_IN'], 'PPN-M-12')}</select></label>
      <label>Paid from / payable<select name="cr">${acctOpts((a) => ['BANK', 'AP'].includes(a.account_type))}</select></label>`,
    build: (f) => {
      const c = num(f.cost), ppn = f.ppn ? r2(c * taxRate(f.ppn)) : 0;
      const l = [{ account_id: +f.asset, debit: c, description: 'Asset cost' }];
      if (ppn) l.push({ account_id: acctByType('VAT_IN').id, debit: ppn, description: 'PPN Masukan', tax_code: f.ppn });
      l.push({ account_id: +f.cr, credit: r2(c + ppn), description: '' });
      return l;
    },
  },
  TX: {
    title: 'Tax payment → automatic journal',
    form: () => `<label>Tax liability<select name="liab">${acctOpts((a) => ['TAX_PAYABLE', 'WHT_PPH21', 'WHT_PPH23', 'WHT_PPH4_2', 'INCOME_TAX_PAYABLE'].includes(a.account_type) || a.account_type === 'PREPAID_TAX')}</select></label>
      <label>Amount (Rp)<input name="amt" class="num" required></label>
      <label>Paid from<select name="bank">${acctOpts((a) => a.account_type === 'BANK')}</select></label>`,
    build: (f) => [{ account_id: +f.liab, debit: num(f.amt), description: 'Tax deposit (SSP / billing)' }, { account_id: +f.bank, credit: num(f.amt), description: 'Paid' }],
  },
};
QUICK.IV = {
  title: 'Stock issue / adjustment / transfer → automatic journal at moving-average cost (usage, write-off, stock-count difference, warehouse transfer)',
  form: () => `${itemRowsHtml(anyInventory, 'Unit cost (count surplus only)')}
    <label>Direction<select name="dir"><option value="out">Issue / shortage (stock out)</option><option value="in">Count surplus (stock in)</option>${whList().length > 1 ? '<option value="transfer">Transfer between warehouses</option>' : ''}</select></label>
    ${whSelect('wh', 'Warehouse (from)')}${whList().length > 1 ? `<label class="iv-to" hidden>To warehouse<select name="wh_to">${whList().map((w, i) => `<option value="${w.id}" ${i === 1 ? 'selected' : ''}>${esc(w.code)} · ${esc(w.name)}</option>`).join('')}</select></label>` : ''}
    <label class="iv-off">Offset account<select name="acct">${acctOpts((a) => ['COGS', 'OPEX', 'OTHER_EXPENSE', 'OTHER_INCOME'].includes(a.category))}</select></label>`,
  init: (box) => {
    initItemRows(box, anyInventory, { fillPrice: false });
    const dir = box.querySelector('[name=dir]');
    const sync = () => { const t = dir.value === 'transfer'; box.querySelectorAll('.iv-to').forEach((x) => { x.hidden = !t; }); box.querySelectorAll('.iv-off').forEach((x) => { x.hidden = t; }); };
    dir.addEventListener('change', sync); sync();
  },
  build: async (f, form, ctx) => {
    const rows = readItemRows(form);
    if (!rows.length) throw new Error('Enter at least one item and quantity.');
    const out = [];
    let total = 0;
    const wh = +f.wh || null, to = +f.wh_to || null;
    if (f.dir === 'transfer' && (!wh || !to || wh === to)) throw new Error('Choose two different warehouses for a transfer.');
    const code = (id) => (state.lookups.warehouses || []).find((w) => w.id === id)?.code || '';
    for (const r of rows) {
      const c = await capi(`/items/${r.item.id}/cost?date=${ctx.date}&qty=${r.qty}${ctx.id ? `&exclude=${ctx.id}` : ''}${whQ(wh)}`);
      let v;
      if (f.dir === 'out' || f.dir === 'transfer') {
        if (!c.available) throw new Error(`${r.item.code}: only ${c.warehouse_on_hand ?? c.on_hand} available${wh ? ` in ${code(wh)}` : ''} on ${ctx.date}.`);
        v = c.cost / 100;
        if (f.dir === 'transfer') {
          out.push({ account_id: r.item.account_id, credit: v, description: `Transfer ${r.item.name} to ${code(to)}`, item_id: r.item.id, qty: r.qty, warehouse_id: wh },
            { account_id: r.item.account_id, debit: v, description: `Transfer ${r.item.name} from ${code(wh)}`, item_id: r.item.id, qty: r.qty, warehouse_id: to });
          continue;
        }
        out.push({ account_id: r.item.account_id, credit: v, description: `Issue ${r.item.name}`, item_id: r.item.id, qty: r.qty, warehouse_id: wh });
      } else {
        v = r.price > 0 ? r2(r.qty * r.price) : r2(r.qty * c.avg_cost / 100);
        if (!(v > 0)) throw new Error(`${r.item.code}: no average cost yet; enter the unit cost.`);
        out.push({ account_id: r.item.account_id, debit: v, description: `Count surplus ${r.item.name}`, item_id: r.item.id, qty: r.qty, warehouse_id: wh });
      }
      total = r2(total + v);
    }
    if (f.dir === 'transfer') return out;
    const off = { account_id: +f.acct, description: f.dir === 'out' ? 'Stock used / written off' : 'Stock count surplus' };
    return f.dir === 'out' ? [{ ...off, debit: total }, ...out] : [...out, { ...off, credit: total }];
  },
};
QUICK.AR = QUICK.SJ; QUICK.AP = QUICK.PJ; QUICK.BK = QUICK.CD;

async function editor(view, id) {
  reset(view);
  const j = id ? await capi(`/journals/${id}`) : null;
  if (j && !['DRAFT', 'REJECTED'].includes(j.status)) { go(`#/journals/${id}`); return; }
  if (!can.write()) { view.innerHTML = '<div class="alert err">Your role cannot create or edit journals.</div>'; return; }
  const q = qs();
  const type = j?.journal_type || q.get('type') || 'GJ';
  const L = state.lookups;
  const accts = accountsPostable();
  const partners = (L.partners || []).filter((p) => p.is_active || p.id === j?.partner_id);
  const isCtrl = (a) => a && ['AR', 'AP'].includes(a.account_type);
  const isInv = (a) => a && a.account_type === 'INVENTORY';
  const takesItem = (a) => a && (isInv(a) || ['REVENUE', 'COGS'].includes(a.category));
  const items = (L.items || []).filter((i) => i.is_active || (j?.lines || []).some((l) => l.item_id === i.id));
  const itemsFor = (a) => (isInv(a) ? items.filter((i) => i.account_id === a.id) : items);
  const whs = (L.warehouses || []).filter((w) => w.is_active || (j?.lines || []).some((l) => l.warehouse_id === w.id));
  const showWh = (a) => isInv(a) && whs.length > 1;
  const lines = j ? j.lines.map((l) => ({ account_id: l.account_id, cost_center_id: l.cost_center_id, partner_id: l.partner_id, description: l.description, debit: l.debit_fc ? l.debit_fc / 100 : '', credit: l.credit_fc ? l.credit_fc / 100 : '', tax_code: l.tax_code,
    item_id: l.item_id, qty: l.qty !== null && l.qty !== undefined ? Math.abs(l.qty) : '', applies_to: l.applies_to, applies_to_number: l.applies_to_number, warehouse_id: l.warehouse_id }))
    : [{}, {}];
  view.innerHTML = `
  <div class="page-head"><div><h1>${j ? `Edit ${esc(j.number)}` : `New ${esc(state.journalTypes[type])}`}</h1><div class="sub">Debit must equal credit · saved as DRAFT until submitted for approval</div></div>
    <div class="actions"><a class="btn btn-ghost" href="${j ? `#/journals/${id}` : '#/journals'}">Cancel</a></div></div>
  <form id="jf">
  <div class="card" style="margin-bottom:16px"><div class="form-grid">
    <label>Journal type<select name="journal_type">${Object.entries(state.journalTypes).filter(([k]) => !['CL', 'EL', 'RV'].includes(k)).map(([k, v]) => `<option value="${k}" ${k === type ? 'selected' : ''}>${k} · ${esc(v)}</option>`).join('')}</select></label>
    <label>Date<input type="date" name="date" value="${j?.date || todayStr()}" required></label>
    <label>Branch<select name="branch_id">${options(L.branches, j?.branch_id ?? L.branches[0]?.id, { empty: '—' })}</select></label>
    <label>Currency<select name="currency">${options(L.currencies, j?.currency || 'IDR', { valueKey: 'code', label: (c) => `${c.code} · ${c.name}` })}</select></label>
    <label>Exchange rate<input name="rate" class="num" value="${j?.rate || 1}"></label>
    <label>Reference<input name="reference" value="${esc(j?.reference || '')}" placeholder="Invoice / doc no."></label>
    <label>Customer / supplier<select name="partner_id">${options(partners, j?.partner_id, { empty: '— none —', label: (p) => `${p.code} · ${p.name}` })}</select></label>
    <label>Due date<input type="date" name="due_date" value="${j?.due_date || ''}"></label>
    <label>Counterparty (free text)<input name="counterparty" value="${esc(j?.counterparty || '')}" placeholder="Customer / supplier / bank"></label>
    <div class="full dim small" id="p-info"></div>
    <label class="full">Description<input name="description" value="${esc(j?.description || '')}" required placeholder="Narration of the transaction"></label>
  </div></div>
  </form>
  <div id="quick"></div>
  <div class="card"><div class="card-head"><h3>Journal lines</h3><span class="sub">Amounts in transaction currency</span><div class="right"><button class="btn btn-sm" id="add-line">+ Add line</button></div></div>
    <datalist id="acct-list">${accts.map((a) => `<option value="${esc(a.code)} · ${esc(a.name)}">`).join('')}</datalist>
    <div class="table-wrap"><table class="t je-lines"><thead><tr><th style="width:30%">Account</th><th>Cost center</th><th title="Customer / supplier and invoice on receivable / payable lines; item and quantity on inventory, revenue and cost-of-sales lines">Subledger</th><th>Line description</th><th class="num" style="width:150px">Debit</th><th class="num" style="width:150px">Credit</th><th></th></tr></thead><tbody id="lines"></tbody></table></div>
    <div class="balance-bar" id="bal"></div>
  </div>
  <div class="form-error" id="je-err" style="margin-top:10px"></div>
  <div class="row" style="margin-top:14px"><span class="spacer"></span><button class="btn" id="save">Save draft</button><button class="btn btn-gold" id="save-submit">Save &amp; submit for approval</button></div>`;

  const tbody = $('#lines', view);
  const acctById = Object.fromEntries(accts.map((a) => [a.id, a]));
  const rowHtml = (l) => {
    const a = acctById[l.account_id];
    return `<tr><td><input list="acct-list" class="acct" value="${a ? esc(`${a.code} · ${a.name}`) : ''}" placeholder="Type code or name…" data-id="${l.account_id || ''}"></td>
      <td><select class="cc">${options(L.cost_centers, l.cost_center_id, { label: (c) => c.code, empty: '—' })}</select></td>
      <td class="subl"><div class="sl-ctrl" ${isCtrl(a) ? '' : 'hidden'}><select class="pt" title="Customer / supplier (defaults to the header partner)">${options(partners, l.partner_id, { label: (p) => p.code, empty: '(header)' })}</select>
        <select class="ap" title="Invoice this line settles (FIFO: oldest first)" data-sel="${l.applies_to || ''}"><option value="">FIFO</option>${l.applies_to ? `<option value="${l.applies_to}" selected>${esc(l.applies_to_number || l.applies_to)}</option>` : ''}</select></div>
        <div class="sl-item" ${takesItem(a) ? '' : 'hidden'}><select class="it" title="${isInv(a) ? 'Item (required on inventory accounts)' : 'Item (optional: sales and margin by item)'}">${options(itemsFor(a), l.item_id, { label: (i) => i.code, empty: isInv(a) ? 'item…' : '—' })}</select>
        <input class="qty num" value="${l.qty ?? ''}" placeholder="qty" inputmode="decimal" title="Quantity (direction follows the side: debit = in, credit = out)"><select class="wh" ${showWh(a) ? '' : 'hidden'} title="Warehouse (stock in or out of)">${options(whs, l.warehouse_id || whs[0]?.id, { label: (w) => w.code.replace(/^WH-/, '') })}</select><button class="btn btn-sm btn-ghost cost" ${isInv(a) ? '' : 'hidden'} title="Fill the credit with the moving-average cost of this quantity" tabindex="-1">≈ cost</button></div>
        <span class="dim sl-none" ${isCtrl(a) || takesItem(a) ? 'hidden' : ''}>—</span></td>
      <td><input class="desc" value="${esc(l.description || '')}"><input type="hidden" class="tax" value="${esc(l.tax_code || '')}"></td>
      <td><input class="num dr" value="${l.debit ?? ''}" inputmode="decimal"></td><td><input class="num cr" value="${l.credit ?? ''}" inputmode="decimal"></td>
      <td><button class="btn btn-sm btn-ghost del" title="Remove line" tabindex="-1">✕</button></td></tr>`;
  };
  const setLines = (ls) => { tbody.innerHTML = ls.map(rowHtml).join(''); recalc(); };
  const readLines = () => $$('tr', tbody).map((tr) => ({
    account_id: +$('.acct', tr).dataset.id || null, cost_center_id: $('.cc', tr).value || null, description: $('.desc', tr).value,
    partner_id: $('.sl-ctrl', tr).hidden ? null : $('.pt', tr).value || null, applies_to: $('.sl-ctrl', tr).hidden ? null : +$('.ap', tr).value || null,
    warehouse_id: $('.sl-item', tr).hidden || $('.wh', tr).hidden ? null : +$('.wh', tr).value || null,
    item_id: $('.sl-item', tr).hidden ? null : +$('.it', tr).value || null, qty: $('.sl-item', tr).hidden || $('.qty', tr).value.trim() === '' ? null : num($('.qty', tr).value),
    debit: $('.dr', tr).value.trim(), credit: $('.cr', tr).value.trim(), tax_code: $('.tax', tr).value || null,
  }));
  function recalc() {
    const ls = readLines();
    const td = ls.reduce((a, l) => a + (num(l.debit) || 0), 0), tc = ls.reduce((a, l) => a + (num(l.credit) || 0), 0);
    const diff = Math.round((td - tc) * 100) / 100;
    const cur = $('[name=currency]', view).value;
    const fmt = (v) => new Intl.NumberFormat('id-ID', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v);
    $('#bal', view).innerHTML = `<div><div class="dim small">Total debit</div><div class="v">${cur} ${fmt(td)}</div></div><div><div class="dim small">Total credit</div><div class="v">${cur} ${fmt(tc)}</div></div>
      <div><div class="dim small">Difference</div><div class="v ${diff ? 'neg' : ''}">${fmt(diff)}</div></div><span class="spacer"></span>
      ${diff === 0 && td > 0 ? '<span class="check ok">✓ Balanced</span>' : '<span class="check bad">✕ Not balanced</span>'}
      ${cur !== 'IDR' ? `<span class="dim">≈ IDR ${fmt(td * num($('[name=rate]', view).value))}</span>` : ''}`;
    $('#save-submit', view).disabled = !(diff === 0 && td > 0);
  }
  setLines(lines);
  tbody.addEventListener('input', (e) => {
    const t = e.target;
    if (t.classList.contains('acct')) {
      const code = t.value.split(' · ')[0].trim();
      const a = accts.find((x) => x.code === code);
      t.dataset.id = a ? a.id : '';
      t.style.borderColor = t.value && !a ? 'var(--crit)' : '';
      const tr = t.closest('tr');
      $('.sl-ctrl', tr).hidden = !isCtrl(a);
      $('.sl-item', tr).hidden = !takesItem(a);
      $('.sl-none', tr).hidden = isCtrl(a) || takesItem(a);
      $('.cost', tr).hidden = !isInv(a);
      $('.wh', tr).hidden = !showWh(a);
      if (takesItem(a)) {
        const it = $('.it', tr), cur = +it.value;
        it.innerHTML = options(itemsFor(a), itemsFor(a).some((x) => x.id === cur) ? cur : null, { label: (i) => i.code, empty: isInv(a) ? 'item…' : '—' });
      }
      if (isCtrl(a)) loadInvoices(tr);
    }
    if (t.classList.contains('dr') && t.value) $('.cr', t.closest('tr')).value = '';
    if (t.classList.contains('cr') && t.value) $('.dr', t.closest('tr')).value = '';
    recalc();
  });
  // invoices a settlement line can be applied to (open items of the line's / header's partner)
  const invCache = {};
  async function loadInvoices(tr) {
    const a = acctById[+$('.acct', tr).dataset.id];
    if (!isCtrl(a)) return;
    const pid = +$('.pt', tr).value || +$('[name=partner_id]', view).value;
    const ap = $('.ap', tr);
    const keep = ap.value || ap.dataset.sel;
    const keepLabel = ap.selectedOptions[0]?.textContent;
    if (!pid) { ap.innerHTML = `<option value="">FIFO</option>${keep ? `<option value="${keep}" selected>${esc(keepLabel)}</option>` : ''}`; return; }
    const key = `${pid}:${a.account_type}`;
    try {
      invCache[key] = invCache[key] || capi(`/partners/${pid}/open-items?kind=${a.account_type}&as_of=${$('[name=date]', view).value || todayStr()}`);
      const oi = await invCache[key];
      const opts = oi.items.filter((o) => String(o.journal_id) !== String(id));
      ap.innerHTML = '<option value="">FIFO</option>' + opts.map((o) => `<option value="${o.journal_id}" data-open="${o.open}" ${String(o.journal_id) === String(keep) ? 'selected' : ''}>${esc(o.number)} · open ${money(o.open, { unit: 1 })}${o.days_overdue ? ` · ${o.days_overdue}d overdue` : ''}</option>`).join('')
        + (keep && !opts.some((o) => String(o.journal_id) === String(keep)) ? `<option value="${keep}" selected>${esc(keepLabel || keep)}</option>` : '');
    } catch { /* keep the current options */ }
  }
  $$('tr', tbody).forEach((tr) => { if (!$('.sl-ctrl', tr).hidden) loadInvoices(tr); });
  tbody.addEventListener('change', (e) => {
    const tr = e.target.closest('tr');
    if (e.target.classList.contains('pt')) loadInvoices(tr);
    if (e.target.classList.contains('ap') && e.target.value) {
      // settling an invoice: fill its open amount on the side that reduces it, if the line has no amount yet
      const o = +e.target.selectedOptions[0].dataset.open || 0;
      const a = acctById[+$('.acct', tr).dataset.id];
      if (o && !$('.dr', tr).value && !$('.cr', tr).value) { $(a.account_type === 'AR' ? '.cr' : '.dr', tr).value = o / 100; recalc(); }
    }
  });
  on(tbody, 'click', '.cost', async (e, b) => {
    e.preventDefault();
    const tr = b.closest('tr');
    const iid = +$('.it', tr).value, q = num($('.qty', tr).value);
    if (!iid || !(q > 0)) { toast('Choose the item and enter the quantity first', 'err'); return; }
    try {
      const w = $('.wh', tr).hidden ? '' : `&warehouse=${$('.wh', tr).value}`;
      const c = await capi(`/items/${iid}/cost?date=${$('[name=date]', view).value || todayStr()}&qty=${q}${id ? `&exclude=${id}` : ''}${w}`);
      if (!c.available) { toast(`Only ${c.warehouse_on_hand ?? c.on_hand} available${w ? ' in that warehouse' : ''} on that date`, 'err'); return; }
      $('.cr', tr).value = c.cost / 100; $('.dr', tr).value = '';
      recalc();
      toast(`Moving-average cost: ${money(c.cost, { unit: 1 })} (${c.on_hand} on hand, avg ${money(c.avg_cost, { unit: 1 })})`, 'ok');
    } catch (err) { errToast(err); }
  });
  on(tbody, 'click', '.del', (e, b) => { if ($$('tr', tbody).length > 2) { b.closest('tr').remove(); recalc(); } });
  $('#add-line', view).onclick = () => { tbody.insertAdjacentHTML('beforeend', rowHtml({})); recalc(); $$('.acct', tbody).pop().focus(); };
  $('[name=currency]', view).onchange = (e) => { const c = L.currencies.find((x) => x.code === e.target.value); $('[name=rate]', view).value = c ? c.rate : 1; recalc(); };
  $('[name=rate]', view).oninput = recalc;
  // partner: fill counterparty and due date from payment terms, show balance vs credit limit
  const pInfo = async () => {
    const pid = +$('[name=partner_id]', view).value;
    const p = partners.find((x) => x.id === pid);
    const box = $('#p-info', view);
    if (!p) { box.innerHTML = ''; return; }
    try {
      const st = await capi(`/partners/${pid}/statement?from=${todayStr().slice(0, 4)}-01-01&to=${todayStr()}`);
      const ar = st.ledgers.find((x) => x.kind === 'AR'), ap = st.ledgers.find((x) => x.kind === 'AP');
      const over = p.credit_limit && ar && ar.closing > p.credit_limit;
      box.innerHTML = `${esc(p.name)} · terms ${p.terms_days} days${ar ? ` · receivable ${money(ar.closing, { unit: 1 })}` : ''}${ap ? ` · payable ${money(ap.closing, { unit: 1 })}` : ''}${p.credit_limit ? ` · credit limit ${money(p.credit_limit, { unit: 1 })}` : ''}${over ? ' <span class="badge b-rejected">⚠ Over credit limit</span>' : ''}`;
    } catch { box.textContent = p.name; }
  };
  $('[name=partner_id]', view).onchange = () => {
    const p = partners.find((x) => x.id === +$('[name=partner_id]', view).value);
    if (p) {
      const cp = $('[name=counterparty]', view);
      if (!cp.value || partners.some((x) => x.name === cp.value)) cp.value = p.name;
      const d = $('[name=date]', view).value;
      $$('tr', tbody).forEach((tr) => { if (!$('.sl-ctrl', tr).hidden && !$('.pt', tr).value) loadInvoices(tr); });
      if (d && ['SJ', 'PJ', 'AR', 'AP'].includes($('[name=journal_type]', view).value)) {
        const due = new Date(`${d}T00:00:00Z`); due.setUTCDate(due.getUTCDate() + p.terms_days);
        $('[name=due_date]', view).value = due.toISOString().slice(0, 10);
      }
    }
    pInfo();
  };
  if (j?.partner_id) pInfo();

  const drawQuick = (t) => {
    const qd = QUICK[t];
    $('#quick', view).innerHTML = qd ? `<div class="quick" style="margin-bottom:16px"><div class="card-head"><h3>⚡ ${esc(qd.title)}</h3><span class="sub">Tax rates come from Tax Management configuration</span></div>
      <form id="qf" class="form-grid">${qd.form()}<div style="display:flex;align-items:flex-end"><button class="btn btn-primary" id="gen">Generate lines</button></div></form></div>` : '';
    if (qd) {
      if (qd.init) qd.init($('#qf', view));
      $('#gen', view).onclick = async (e) => {
        e.preventDefault();
        const f = Object.fromEntries(new FormData($('#qf', view)));
        try {
          const ls = await qd.build(f, $('#qf', view), { date: $('[name=date]', view).value || todayStr(), id });
          if (ls.some((l) => !l.account_id || [l.debit, l.credit].some((v) => v !== undefined && !Number.isFinite(v)))) throw new Error('Enter valid amounts; a required account type is missing in the COA.');
          setLines(ls.map((l) => ({ ...l, debit: l.debit ? l.debit : '', credit: l.credit ? l.credit : '' })));
          toast('Lines generated — review before saving', 'ok');
        } catch (err) { errToast(err); }
      };
    }
  };
  drawQuick(type);
  $('[name=journal_type]', view).onchange = (e) => drawQuick(e.target.value);

  const save = async (submit) => {
    $('#je-err', view).textContent = '';
    const f = Object.fromEntries(new FormData($('#jf', view)));
    const ls = readLines().filter((l) => l.account_id || l.debit || l.credit);
    if (ls.some((l) => !l.account_id)) { $('#je-err', view).textContent = 'Every line needs a valid account (choose from the list).'; return; }
    const body = { ...f, partner_id: f.partner_id || null, due_date: f.due_date || null, rate: num(f.rate), lines: ls.map((l) => ({ ...l, debit: num(l.debit) || 0, credit: num(l.credit) || 0 })), submit };
    try {
      const r = id ? await capi(`/journals/${id}`, { method: 'PUT', body }) : await capi('/journals', { method: 'POST', body });
      toast(submit ? 'Saved and submitted for approval' : 'Draft saved', 'ok');
      window.dispatchEvent(new Event('app:pending'));
      go(`#/journals/${r.id}`);
    } catch (err) { $('#je-err', view).textContent = err.message; }
  };
  $('#save', view).onclick = () => save(false);
  $('#save-submit', view).onclick = () => save(true);
}

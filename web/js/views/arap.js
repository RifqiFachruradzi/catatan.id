import {
  reset, state, capi, esc, $, money, compact, pct, qs, setQs, go, fmtDate, todayStr, can, toast, errToast, modal, formData,
  options, exportXlsx, printHead, printView, checkBadge, unitLabel, dataTable, setCrumbs,
} from '../core.js';
import { barChart } from '../charts.js';

const KIND_LABEL = { CUSTOMER: 'Customer', SUPPLIER: 'Supplier', BOTH: 'Customer & supplier' };
// Account Receivable and Account Payable are two separate menus (#/ar, #/ap) built from the same subledger code.
const SIDES = {
  AR: { path: 'ar', title: 'Account Receivable', sub: 'Piutang usaha per customer', who: 'Customer', whos: 'Customers', kinds: ['CUSTOMER', 'BOTH'],
    tabs: [['aging', 'Aging piutang'], ['partners', 'Customers'], ['statement', 'Kartu piutang']] },
  AP: { path: 'ap', title: 'Account Payable', sub: 'Utang usaha per supplier', who: 'Supplier', whos: 'Suppliers', kinds: ['SUPPLIER', 'BOTH'],
    tabs: [['aging', 'Aging utang'], ['partners', 'Suppliers'], ['statement', 'Kartu utang']] },
};
// partners on one side: customers for AR, suppliers for AP ("Customer & supplier" on both)
const onSide = (side, p) => SIDES[side].kinds.includes(p.kind);

export const renderAR = (view) => render(view, 'AR');
export const renderAP = (view) => render(view, 'AP');

export async function render(view, side = 'AR') {
  reset(view);
  const S = SIDES[side];
  const q = qs();
  const tab = S.tabs.some(([k]) => k === q.get('tab')) ? q.get('tab') : 'aging';
  setCrumbs(state.companies.find((c) => c.id === state.cid)?.code || '', S.title);
  view.innerHTML = `
  <div class="page-head"><div><h1>${S.title}</h1><div class="sub">${S.sub} · dari jurnal yang sudah diposting · dalam ${esc(unitLabel())}</div></div>
    <div class="actions" id="acts"></div></div>
  <div class="tabs" id="tabs">${S.tabs.map(([k, l]) => `<a data-t="${k}" class="${k === tab ? 'on' : ''}">${l}</a>`).join('')}</div>
  <div id="box"></div>`;
  $('#tabs', view).addEventListener('click', (e) => { const a = e.target.closest('a[data-t]'); if (a) { setQs({ tab: a.dataset.t }); render(view, side); } });
  const box = $('#box', view);
  if (tab === 'partners') return partners(box, view, side);
  if (tab === 'statement') return statement(box, view, side);
  return aging(box, view, side);
}

// ------------------------------------------------------------------ aging
async function aging(box, view, kind) {
  const q = qs();
  const asOf = q.get('as_of') || todayStr();
  const d = await capi(`/aging?kind=${kind}&as_of=${asOf}`);
  const t = d.totals, rc = d.reconciliation;
  const isAR = kind === 'AR';
  const who = isAR ? 'customer' : 'supplier';
  const over60 = t.d90 + t.over90;
  const overLimit = d.rows.filter((r) => r.over_limit);
  const kpi = (label, val, foot, accent) => `<div class="kpi static" style="--kpi-accent:${accent}"><div class="lbl">${label}</div><div class="val">${val}</div><div class="foot">${foot}</div></div>`;
  $('#acts', view).innerHTML = `<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button>`;
  box.innerHTML = `
  ${printHead(isAR ? 'Aging Piutang Usaha' : 'Aging Utang Usaha', `Per ${fmtDate(asOf)} · ${unitLabel()}`)}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Apply</button>
    <span class="spacer"></span>${checkBadge(rc.ok, `Subledger = GL control account (${money(rc.gl_balance)})`, `Subledger differs from GL by ${money(rc.difference + rc.unassigned_lines + rc.unallocated_opening)}`)}</div>
  <div class="kpis">
    ${kpi(isAR ? 'Total receivables' : 'Total payables', compact(t.total), `<span>${d.rows.length} ${who}s with a balance</span>`, 'var(--s1)')}
    ${kpi('Overdue', compact(t.overdue), `<span>${pct(t.total ? t.overdue / t.total * 100 : 0)} of total</span>`, 'var(--s4)')}
    ${kpi('Over 60 days past due', compact(over60), `<span>${pct(t.total ? over60 / t.total * 100 : 0)} of total</span>`, 'var(--s2)')}
    ${kpi(isAR ? 'Days sales outstanding' : 'Days payables outstanding', d.days_outstanding ?? '–', `<span>${isAR ? 'balance ÷ billing' : 'balance ÷ purchases'} of the last 90 days</span>`, 'var(--s3)')}
    ${isAR ? kpi('Over credit limit', overLimit.length, overLimit.length ? `<span>${overLimit.map((r) => esc(r.code)).join(', ')}</span>` : '<span>none</span>', 'var(--s5)') : ''}
  </div>
  <div class="grid g2" style="margin-bottom:16px">
    <div class="card"><div class="card-head"><h3>Aging profile</h3><span class="sub">By days past due date · click a bar for its ${who}s</span></div><div id="c-aging"></div></div>
    <div class="card"><div class="card-head"><h3>Reconciliation to the General Ledger</h3><span class="sub">${esc(d.method)}</span></div>
      <table class="t"><tbody>
        ${d.accounts.map((a) => `<tr><td><a href="#/ledger?account=${encodeURIComponent(a.code)}&to=${asOf}"><span class="mono">${esc(a.code)}</span></a> ${esc(a.name)}</td><td class="num">${money(a.balance)}</td></tr>`).join('')}
        <tr class="subtotal"><td>Control account balance (GL)</td><td class="num">${money(rc.gl_balance)}</td></tr>
        <tr><td>Subledger: open items by ${who}</td><td class="num">${money(rc.subledger)}</td></tr>
        <tr><td>Control-account lines without a ${who}</td><td class="num">${money(rc.unassigned_lines)}</td></tr>
        <tr><td>Opening balance not allocated to ${who}s</td><td class="num">${money(rc.unallocated_opening)}</td></tr>
        <tr class="total"><td>Difference</td><td class="num">${money(rc.difference)}</td></tr>
      </tbody></table></div>
  </div>
  <div id="tbl"></div>`;
  barChart($('#c-aging', box), {
    labels: d.buckets.map((b) => b.label), height: 200,
    series: [{ name: isAR ? 'Receivables' : 'Payables', values: d.buckets.map((b) => t[b.key]) }],
    onClick: (i) => { const k = d.buckets[i].key; const r = d.rows.filter((x) => x[k] > 0); toast(`${d.buckets[i].label}: ${r.map((x) => x.code).join(', ') || 'none'}`); },
  });
  const cols = [
    { key: 'code', label: 'Code', render: (r) => `<span class="mono">${esc(r.code)}</span>` },
    { key: 'name', label: isAR ? 'Customer' : 'Supplier', render: (r) => `${esc(r.name)}${r.over_limit ? ' <span class="badge b-rejected" title="Balance exceeds the credit limit">⚠ Over limit</span>' : ''}` },
    { key: 'terms_days', label: 'Terms', num: true, render: (r) => `${r.terms_days} d` },
    ...d.buckets.map((b) => ({ key: b.key, label: b.label, money: true })),
    { key: 'total', label: 'Total', money: true, render: (r) => `<b>${money(r.total)}</b>` },
    { key: 'overdue', label: 'Overdue %', num: true, sort: (r) => (r.total ? r.overdue / r.total : 0), render: (r) => (r.total ? pct(r.overdue / r.total * 100, 0) : '–') },
    { key: 'oldest_days', label: 'Oldest (days past due)', num: true },
  ];
  const foot = `<tr><td colspan="3">Total</td>${d.buckets.map((b) => `<td class="num" data-v="${t[b.key]}">${money(t[b.key])}</td>`).join('')}<td class="num" data-v="${t.total}"><b>${money(t.total)}</b></td><td class="num">${t.total ? pct(t.overdue / t.total * 100, 0) : '–'}</td><td></td></tr>
    ${t.advance ? `<tr><td colspan="3">of which advances / overpayments (netted)</td><td colspan="${d.buckets.length + 3}" class="num">(${money(t.advance)})</td></tr>` : ''}`;
  dataTable($('#tbl', box), { columns: cols, rows: d.rows, pageSize: 0, footer: foot, onRow: (r) => { go(`#/${SIDES[kind].path}?tab=statement&partner=${r.partner_id}&to=${asOf}`); }, emptyText: `No open ${who} balances.` });
  $('#apply', box).onclick = () => { setQs({ as_of: $('#f-asof', box).value }); aging(box, view, kind); };
  $('#pdf', view).onclick = printView;
  $('#xls', view).onclick = () => exportXlsx(`${isAR ? 'AR' : 'AP'}-aging-${asOf}`, [{
    name: isAR ? 'AR aging' : 'AP aging', title: `${isAR ? 'Aging piutang usaha' : 'Aging utang usaha'} per ${asOf}`,
    columns: [{ label: 'Code' }, { label: 'Name', width: 36 }, { label: 'Terms (days)' }, ...d.buckets.map((b) => ({ label: b.label, type: 'money' })), { label: 'Total', type: 'money' }, { label: 'Credit limit', type: 'money' }],
    rows: d.rows.map((r) => [r.code, r.name, r.terms_days, ...d.buckets.map((b) => r[b.key]), r.total, r.credit_limit]),
  }, {
    name: 'Open items', columns: [{ label: 'Code' }, { label: 'Name', width: 36 }, { label: 'Document' }, { label: 'Reference' }, { label: 'Date' }, { label: 'Due' }, { label: 'Days past due' }, { label: 'Open amount', type: 'money' }],
    rows: d.rows.flatMap((r) => r.open_items.map((o) => [r.code, r.name, o.number, o.reference || '', o.date, o.due, o.days_overdue, o.open])),
  }]);
}

// --------------------------------------------------------------- partners
async function partners(box, view, side) {
  const S = SIDES[side], isAR = side === 'AR';
  const d = await capi('/partners');
  d.partners = d.partners.filter((p) => onSide(side, p));
  $('#acts', view).innerHTML = can.write() ? `<button class="btn btn-gold" id="add">+ New ${S.who.toLowerCase()}</button>` : '';
  box.innerHTML = `<div class="filters"><label>Search<input id="s" placeholder="Code or name"></label><label>Kind<select id="k"><option value="">All</option>${S.kinds.map((k) => `<option value="${k}">${KIND_LABEL[k]}</option>`).join('')}</select></label>
    <span class="spacer"></span><span class="dim small">Balances as at ${fmtDate(d.as_of)} · click a row to edit</span></div><div id="tbl"></div>`;
  const cols = [
    { key: 'code', label: 'Code', render: (r) => `<span class="mono">${esc(r.code)}</span>` },
    { key: 'name', label: 'Name', render: (r) => `${esc(r.name)}${r.is_active ? '' : ' <span class="badge b-void">Inactive</span>'}` },
    { key: 'kind', label: 'Kind', render: (r) => KIND_LABEL[r.kind] },
    { key: 'npwp', label: 'NPWP', cls: 'mono small' },
    { key: 'terms_days', label: 'Terms', num: true, render: (r) => `${r.terms_days} d` },
    ...(isAR ? [{ key: 'credit_limit', label: 'Credit limit', money: true }, { key: 'receivable', label: 'Piutang', money: true }]
      : [{ key: 'payable', label: 'Utang', money: true }]),
    { key: 'st', label: '', nosort: true, render: (r) => `<a href="#/${S.path}?tab=statement&partner=${r.id}">${isAR ? 'Kartu piutang' : 'Kartu utang'} →</a>` },
  ];
  const tbl = dataTable($('#tbl', box), { columns: cols, rows: d.partners, pageSize: 50, onRow: (r) => (can.write() ? edit(r) : null) });
  const filter = () => {
    const s = $('#s', box).value.toLowerCase(), k = $('#k', box).value;
    tbl.redraw(d.partners.filter((p) => (!k || p.kind === k) && (!s || `${p.code} ${p.name}`.toLowerCase().includes(s))));
  };
  $('#s', box).oninput = filter; $('#k', box).onchange = filter;
  const add = $('#add', view);
  if (add) add.onclick = () => edit(null);

  function edit(p) {
    const others = state.companies.filter((c) => c.id !== state.cid);
    modal({
      title: p ? `Edit ${p.code} · ${p.name}` : `New ${S.who.toLowerCase()}`,
      body: `<form id="pf" class="form-grid">
        <label>Code<input name="code" value="${esc(p?.code || '')}" required maxlength="20"></label>
        <label class="span2">Name<input name="name" value="${esc(p?.name || '')}" required></label>
        <label>Kind<select name="kind">${Object.entries(KIND_LABEL).map(([k, v]) => `<option value="${k}" ${(p ? p.kind : (isAR ? 'CUSTOMER' : 'SUPPLIER')) === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        <label>Payment terms (days)<input name="terms_days" class="num" value="${p?.terms_days ?? 30}"></label>
        <label>Credit limit (Rp, 0 = none)<input name="credit_limit" class="num" value="${p ? p.credit_limit / 100 : 0}"></label>
        <label>NPWP<input name="npwp" value="${esc(p?.npwp || '')}"></label>
        <label>Email<input name="email" type="email" value="${esc(p?.email || '')}"></label>
        <label>Phone<input name="phone" value="${esc(p?.phone || '')}"></label>
        <label class="full">Address<input name="address" value="${esc(p?.address || '')}"></label>
        <label>Related company (intercompany)<select name="related_company_id">${options(others, p?.related_company_id, { empty: '—' })}</select></label>
        <label class="inline"><input type="checkbox" name="is_active" ${!p || p.is_active ? 'checked' : ''}> Active</label>
      </form><div class="form-error" id="pf-err"></div>`,
      foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="pf-save">Save</button>',
      onOpen: (el, close) => {
        $('#pf-save', el).onclick = async () => {
          const f = formData($('#pf', el));
          const body = { ...f, is_active: $('[name=is_active]', el).checked ? 1 : 0, terms_days: +f.terms_days || 0,
            credit_limit: Number(String(f.credit_limit).replace(/\./g, '').replace(',', '.')) || 0, related_company_id: f.related_company_id || null };
          try {
            await capi(p ? `/partners/${p.id}` : '/partners', { method: p ? 'PUT' : 'POST', body });
            close(); toast('Saved', 'ok');
            state.lookups = await capi('/lookups');
            partners(box, view, side);
          } catch (err) { $('#pf-err', el).textContent = err.message; }
        };
      },
    });
  }
}

// -------------------------------------------------------------- statement
async function statement(box, view, side) {
  const S = SIDES[side];
  const q = qs();
  const list = (state.lookups.partners || []).filter((x) => onSide(side, x) || String(x.id) === q.get('partner'));
  const pid = +(q.get('partner') || list[0]?.id || 0);
  const to = q.get('to') || todayStr();
  const from = q.get('from') || `${to.slice(0, 4)}-01-01`;
  $('#acts', view).innerHTML = '<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button>';
  if (!pid) { box.innerHTML = `<div class="empty">No ${S.whos.toLowerCase()} yet.</div>`; return; }
  const d = await capi(`/partners/${pid}/statement?from=${from}&to=${to}`);
  d.ledgers = d.ledgers.filter((L) => L.kind === side);   // only the receivable (AR) or the payable (AP) card
  const p = d.partner;
  const ledgerHtml = (L) => {
    const isAR = L.kind === 'AR';
    return `<div class="card" style="margin-bottom:16px"><div class="card-head"><h3>${isAR ? 'Receivable (kartu piutang)' : 'Payable (kartu utang)'}</h3>
      <span class="sub">Opening ${money(L.opening)} → closing <b>${money(L.closing)}</b></span></div>
      <div class="table-wrap"><table class="t"><thead><tr><th>Date</th><th>Document</th><th>Reference</th><th>Description</th><th>Due</th><th class="num">${isAR ? 'Invoiced' : 'Billed'}</th><th class="num">${isAR ? 'Received / credited' : 'Paid / debited'}</th><th class="num">Balance</th></tr></thead>
      <tbody><tr class="subtotal"><td colspan="7">Opening balance ${fmtDate(from)}</td><td class="num" data-v="${L.opening}">${money(L.opening)}</td></tr>
      ${L.lines.map((l) => `<tr><td>${fmtDate(l.date)}</td><td>${l.journal_id ? `<a href="#/journals/${l.journal_id}">${esc(l.number)}</a>` : esc(l.number)}</td><td>${esc(l.reference || '')}</td><td class="small">${esc(l.description || '')}</td>
        <td>${l.increase ? fmtDate(l.due) : ''}</td><td class="num" data-v="${l.increase}">${l.increase ? money(l.increase) : ''}</td><td class="num" data-v="${l.decrease}">${l.decrease ? money(l.decrease) : ''}</td><td class="num" data-v="${l.balance}">${money(l.balance)}</td></tr>`).join('') || '<tr><td colspan="8" class="empty">No movements in this period.</td></tr>'}
      </tbody><tfoot><tr><td colspan="7">Closing balance ${fmtDate(to)}</td><td class="num" data-v="${L.closing}">${money(L.closing)}</td></tr></tfoot></table></div>
      <h4 style="margin:14px 0 6px">Open items at ${fmtDate(to)} <span class="dim small">(settlements matched to an invoice first, the rest to the earliest due invoice open at the time)</span></h4>
      <div class="table-wrap"><table class="t"><thead><tr><th>Document</th><th>Reference</th><th>Date</th><th>Due</th><th class="num">Days past due</th><th class="num">Original</th><th class="num">Open</th></tr></thead><tbody>
      ${L.open_items.map((o) => `<tr><td>${o.journal_id ? `<a href="#/journals/${o.journal_id}">${esc(o.number)}</a>` : esc(o.number)}</td><td>${esc(o.reference || '')}</td><td>${fmtDate(o.date)}</td><td>${fmtDate(o.due)}</td>
        <td class="num">${o.days_overdue ? `<span class="${o.days_overdue > 60 ? 'neg' : ''}">${o.days_overdue}</span>` : '<span class="dim">not due</span>'}</td><td class="num">${money(o.amount)}</td><td class="num">${money(o.open)}</td></tr>`).join('') || '<tr><td colspan="7" class="empty">Fully settled.</td></tr>'}
      ${L.advance ? `<tr><td colspan="6">Unapplied payment / advance</td><td class="num">(${money(L.advance)})</td></tr>` : ''}</tbody></table></div></div>`;
  };
  box.innerHTML = `
  ${printHead(`Statement of Account — ${p.name}`, `${fmtDate(from)} – ${fmtDate(to)} · ${unitLabel()}`)}
  <div class="filters"><label>${S.who}<select id="f-p">${options(list, pid, { label: (x) => `${x.code} · ${x.name}` })}</select></label>
    <label>From<input type="date" id="f-from" value="${from}"></label><label>To<input type="date" id="f-to" value="${to}"></label><button class="btn btn-primary" id="apply">Apply</button></div>
  <div class="card" style="margin-bottom:16px"><div class="row" style="gap:28px;flex-wrap:wrap">
    <div><div class="dim small">Name</div><b>${esc(p.name)}</b> <span class="mono dim">${esc(p.code)}</span></div>
    <div><div class="dim small">Kind</div>${KIND_LABEL[p.kind]}</div><div><div class="dim small">NPWP</div><span class="mono">${esc(p.npwp || '–')}</span></div>
    <div><div class="dim small">Terms</div>${p.terms_days} days</div><div><div class="dim small">Credit limit</div>${p.credit_limit ? money(p.credit_limit) : '–'}</div>
    <div><div class="dim small">Address</div>${esc(p.address || '–')}</div></div></div>
  ${d.ledgers.map(ledgerHtml).join('') || `<div class="empty">Tidak ada ${side === 'AR' ? 'piutang' : 'utang'} untuk ${esc(p.name)}.</div>`}`;
  $('#apply', box).onclick = () => { setQs({ tab: 'statement', partner: $('#f-p', box).value, from: $('#f-from', box).value, to: $('#f-to', box).value }); statement(box, view, side); };
  $('#f-p', box).onchange = () => $('#apply', box).click();
  $('#pdf', view).onclick = printView;
  $('#xls', view).onclick = () => exportXlsx(`statement-${p.code}-${to}`, d.ledgers.map((L) => ({
    name: L.kind === 'AR' ? 'Receivable' : 'Payable', title: `${p.name} — ${fmtDate(from)} s.d. ${fmtDate(to)}`,
    columns: [{ label: 'Date' }, { label: 'Document' }, { label: 'Reference' }, { label: 'Description', width: 40 }, { label: 'Due' }, { label: 'Increase', type: 'money' }, { label: 'Decrease', type: 'money' }, { label: 'Balance', type: 'money' }],
    rows: [['', 'Opening', '', '', '', 0, 0, L.opening], ...L.lines.map((l) => [l.date, l.number, l.reference || '', l.description || '', l.increase ? l.due : '', l.increase, l.decrease, l.balance])],
  })));
}

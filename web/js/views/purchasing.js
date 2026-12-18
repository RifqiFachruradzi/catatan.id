import {
  reset, state, capi, esc, $, $$, money, compact, qs, setQs, go, fmtDate, todayStr, can, toast, errToast, modal, options,
  exportXlsx, printHead, printView, checkBadge, unitLabel, dataTable, setCrumbs, on, confirmDialog, parseNum,
} from '../core.js';

const qtyFmt = (v) => new Intl.NumberFormat('id-ID', { maximumFractionDigits: 3 }).format(v || 0);
const rp = (minor) => money(minor, { unit: 1 });
const num = parseNum;
const inputRp = (minor) => String(minor / 100).replace('.', ',');   // prefill an input in id-ID form
const STATE = {
  DRAFT: ['Draft', 'b-draft'], APPROVED: ['Approved', 'b-open'], PARTIALLY_RECEIVED: ['Partly received', 'b-submitted'],
  RECEIVED: ['Received · to invoice', 'b-submitted'], COMPLETED: ['Completed', 'b-posted'], CLOSED: ['Closed', 'b-closed'],
  CANCELLED: ['Cancelled', 'b-void'],
};
const stateBadge = (s) => `<span class="badge ${STATE[s]?.[1] || ''}">${esc(STATE[s]?.[0] || s)}</span>`;
const coName = () => state.companies.find((c) => c.id === state.cid)?.code || '';

export async function render(view) {
  reset(view);
  const path = location.hash.replace(/^#\//, '').split('?')[0].split('/');
  setCrumbs(coName(), 'Purchasing');
  if (path[1]) return detail(view, +path[1]);
  const tab = qs().get('tab') || 'orders';
  view.innerHTML = `
  <div class="page-head"><div><h1>Purchasing</h1><div class="sub">Purchase order → goods receipt → supplier invoice · three-way match · in ${esc(unitLabel())}</div></div>
    <div class="actions">${can.write() ? '<button class="btn btn-gold" id="add">+ New purchase order</button>' : ''}<button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="tabs" id="tabs">${[['orders', 'Purchase orders'], ['grni', 'Received, not invoiced (GRNI)']].map(([k, l]) => `<a data-t="${k}" class="${k === tab ? 'on' : ''}">${l}</a>`).join('')}</div>
  <div id="body"></div>`;
  on($('#tabs', view), 'click', 'a', (e, a) => { setQs({ tab: a.dataset.t }); render(view); });
  $('#pdf', view).onclick = printView;
  const add = $('#add', view);
  if (add) add.onclick = () => poForm(null, (id) => go(`#/purchasing/${id}`));
  if (tab === 'grni') return grni($('#body', view));
  return orders($('#body', view));
}

// ------------------------------------------------------------- PO list
async function orders(el) {
  const q = qs();
  const st = q.get('state') || '';
  const d = await capi('/purchase-orders');
  const all = d.orders;
  const open = all.filter((p) => ['APPROVED', 'PARTIALLY_RECEIVED'].includes(p.state));
  const commit = open.reduce((t, p) => t + p.total - p.received_value, 0);
  const toInv = all.filter((p) => ['APPROVED', 'PARTIALLY_RECEIVED', 'RECEIVED'].includes(p.state)).reduce((t, p) => t + p.received_value - p.invoiced_value, 0);
  const drafts = all.filter((p) => p.state === 'DRAFT');
  const kpi = (label, val, foot, accent) => `<div class="kpi static" style="--kpi-accent:${accent}"><div class="lbl">${label}</div><div class="val">${val}</div><div class="foot">${foot}</div></div>`;
  el.innerHTML = `
  ${printHead('Daftar Pesanan Pembelian', `Per ${fmtDate(todayStr())} · ${unitLabel()}`)}
  <div class="kpis">
    ${kpi('Open commitments', compact(commit), `<span>${open.length} order(s) still to be delivered</span>`, 'var(--s1)')}
    ${kpi('Received, not invoiced', compact(toInv), '<span>carried in GRNI until the supplier bills</span>', 'var(--s4)')}
    ${kpi('Awaiting approval', drafts.length, `<span>${drafts.slice(0, 3).map((p) => esc(p.number)).join(', ') || 'none'}</span>`, 'var(--s2)')}
    ${kpi('Price tolerance', `±${d.tolerance_pct}%`, '<span>invoice vs PO price, per line</span>', 'var(--s3)')}
  </div>
  <div class="filters"><label>Status<select id="st"><option value="">All</option>${Object.entries(STATE).map(([k, [l]]) => `<option value="${k}" ${k === st ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <label>Search<input id="s" placeholder="PO number or supplier"></label><span class="spacer"></span><button class="btn" id="xls">⬇ Excel</button></div>
  <div id="tbl"></div>`;
  const cols = [
    { key: 'number', label: 'PO', render: (r) => `<span class="mono">${esc(r.number)}</span>` },
    { key: 'date', label: 'Date', cls: 'nw', render: (r) => fmtDate(r.date) },
    { key: 'partner_name', label: 'Supplier' },
    { key: 'warehouse_code', label: 'Deliver to', cls: 'small' },
    { key: 'expected_date', label: 'Expected', cls: 'nw', render: (r) => (r.expected_date ? fmtDate(r.expected_date) : '–') },
    { key: 'state', label: 'Status', render: (r) => stateBadge(r.state) },
    { key: 'total', label: 'Order value', money: true },
    { key: 'received_value', label: 'Received', money: true },
    { key: 'invoiced_value', label: 'Invoiced', money: true },
  ];
  const tbl = dataTable($('#tbl', el), { columns: cols, rows: all, pageSize: 50, onRow: (r) => go(`#/purchasing/${r.id}`), emptyText: 'No purchase orders yet.' });
  const filter = () => {
    const s = $('#s', el).value.toLowerCase(), v = $('#st', el).value;
    tbl.redraw(all.filter((p) => (!v || p.state === v) && (!s || `${p.number} ${p.partner_name}`.toLowerCase().includes(s))));
  };
  $('#s', el).oninput = filter;
  $('#st', el).onchange = () => { setQs({ tab: 'orders', state: $('#st', el).value }); filter(); };
  if (st) filter();
  $('#xls', el).onclick = () => exportXlsx(`purchase-orders-${todayStr()}`, [{
    name: 'Purchase orders', title: 'Daftar pesanan pembelian',
    columns: [{ label: 'PO' }, { label: 'Date' }, { label: 'Supplier', width: 34 }, { label: 'Warehouse' }, { label: 'Status' },
      { label: 'Order value', type: 'money' }, { label: 'Received', type: 'money' }, { label: 'Invoiced', type: 'money' }],
    rows: all.map((p) => [p.number, p.date, p.partner_name, p.warehouse_code || '', STATE[p.state]?.[0] || p.state, p.total, p.received_value, p.invoiced_value]),
  }]);
}

// ---------------------------------------------------------------- GRNI
async function grni(el) {
  const asOf = qs().get('as_of') || todayStr();
  const d = await capi(`/grni?as_of=${asOf}`);
  el.innerHTML = `
  ${printHead('Barang Diterima Belum Ditagih (GRNI)', `Per ${fmtDate(asOf)} · ${unitLabel()}`)}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Apply</button>
    <span class="spacer"></span>${checkBadge(d.ok, `Open receipts = GRNI account (${money(d.gl_balance)})`, `Open receipts differ from the GRNI account by ${money(d.difference)}`)}<button class="btn" id="xls">⬇ Excel</button></div>
  <div class="card"><div class="card-head"><h3>Goods received, supplier invoice not yet matched</h3>
    <span class="sub">Valued at PO price · ${d.accounts.map((a) => `${esc(a.code)} ${esc(a.name)}`).join(', ') || 'no GRNI account'}</span></div>
  <div class="table-wrap"><table class="t"><thead><tr><th>PO</th><th>Supplier</th><th>Item</th><th>First receipt</th><th class="num">Days</th><th class="num">Received</th><th class="num">Invoiced</th><th class="num">Open qty</th><th class="num">PO price (Rp)</th><th class="num">Value</th></tr></thead>
  <tbody>${d.lines.map((l) => `<tr><td class="nw"><a href="#/purchasing/${l.po_id}">${esc(l.number)}</a></td><td>${esc(l.partner_name)}</td><td><span class="mono">${esc(l.item_code)}</span> <span class="small dim">${esc(l.item_name)}</span></td>
    <td class="nw">${l.received_date ? fmtDate(l.received_date) : '–'}</td><td class="num ${l.days > 30 ? 'neg' : ''}">${l.days ?? '–'}</td>
    <td class="num">${qtyFmt(l.received)}</td><td class="num">${qtyFmt(l.invoiced)}</td><td class="num">${qtyFmt(l.open_qty)} <span class="dim small">${esc(l.unit)}</span></td>
    <td class="num">${rp(l.price)}</td><td class="num" data-v="${l.value}">${money(l.value)}</td></tr>`).join('') || '<tr><td colspan="10" class="empty">Nothing received and waiting for an invoice.</td></tr>'}</tbody>
  <tfoot><tr><td colspan="9">Total open receipts</td><td class="num" data-v="${d.subledger}">${money(d.subledger)}</td></tr>
    <tr><td colspan="9">GRNI account balance (General Ledger)</td><td class="num" data-v="${d.gl_balance}">${money(d.gl_balance)}</td></tr></tfoot></table></div>
  <p class="small dim" style="margin:10px 2px 0">Receipts older than 30 days are highlighted: chase the supplier's invoice, or check that the delivery was really made. At year end the balance is a liability (accrued purchases).</p></div>`;
  $('#apply', el).onclick = () => { setQs({ tab: 'grni', as_of: $('#f-asof', el).value }); grni(el); };
  $('#xls', el).onclick = () => exportXlsx(`grni-${asOf}`, [{
    name: 'GRNI', title: `Barang diterima belum ditagih per ${asOf}`,
    columns: [{ label: 'PO' }, { label: 'Supplier', width: 30 }, { label: 'Item' }, { label: 'Name', width: 30 }, { label: 'First receipt' }, { label: 'Days' },
      { label: 'Received' }, { label: 'Invoiced' }, { label: 'Open qty' }, { label: 'PO price (Rp)', type: 'money' }, { label: 'Value', type: 'money' }],
    rows: d.lines.map((l) => [l.number, l.partner_name, l.item_code, l.item_name, l.received_date || '', l.days ?? '', l.received, l.invoiced, l.open_qty, l.price, l.value]),
  }]);
}

// -------------------------------------------------------------- detail
async function detail(view, id) {
  const po = await capi(`/purchase-orders/${id}`);
  setCrumbs(coName(), 'Purchasing', po.number);
  const s = po.state;
  const toRecv = po.lines.some((l) => l.to_receive > 0), toInv = po.lines.some((l) => l.to_invoice > 0);
  const mine = state.user && po.created_by === state.user.id;
  const btn = [];
  if (s === 'DRAFT' && can.write()) btn.push('<button class="btn" id="edit">Edit</button>');
  if (s === 'DRAFT' && can.approve()) btn.push(`<button class="btn btn-gold" id="approve" ${mine ? 'disabled title="Segregation of duties: someone else must approve your order"' : ''}>Approve</button>`);
  if (['APPROVED', 'PARTIALLY_RECEIVED'].includes(s) && toRecv && can.write()) btn.push('<button class="btn btn-gold" id="receive">Receive goods</button>');
  if (toInv && !['CANCELLED', 'DRAFT'].includes(s) && can.write()) btn.push('<button class="btn btn-gold" id="invoice">Record supplier invoice</button>');
  if (['DRAFT', 'APPROVED'].includes(s) && !po.lines.some((l) => l.received) && can.write()) btn.push('<button class="btn btn-danger" id="cancel">Cancel order</button>');
  if (['APPROVED', 'PARTIALLY_RECEIVED'].includes(s) && can.write()) btn.push('<button class="btn" id="close">Close remaining</button>');
  const tot = (k) => po.lines.reduce((t, l) => t + (k === 'recv' ? Math.round(l.received * l.price) : k === 'inv' ? l.invoiced_amount : l.amount), 0);
  view.innerHTML = `
  <div class="page-head"><div><h1><span class="mono">${esc(po.number)}</span> ${stateBadge(s)}</h1>
    <div class="sub">${esc(po.partner_code)} · ${esc(po.partner_name)} · ordered ${fmtDate(po.date)}${po.expected_date ? ` · expected ${fmtDate(po.expected_date)}` : ''} · deliver to ${esc(po.warehouse_code || '–')} ${esc(po.warehouse_name || '')}</div></div>
    <div class="actions"><a class="btn btn-ghost" href="#/purchasing">← Purchasing</a>${btn.join('')}<button class="btn" id="pdf">⎙ PDF</button></div></div>
  ${printHead(`Pesanan Pembelian ${po.number}`, `${po.partner_name} · ${fmtDate(po.date)}`)}
  <div class="kpis">
    <div class="kpi static" style="--kpi-accent:var(--s1)"><div class="lbl">Order value (DPP)</div><div class="val">${compact(tot('order'))}</div><div class="foot"><span>${po.lines.length} line(s) · PPN ${esc(po.vat_code || 'none')}</span></div></div>
    <div class="kpi static" style="--kpi-accent:var(--s2)"><div class="lbl">Received</div><div class="val">${compact(tot('recv'))}</div><div class="foot"><span>at PO price, Dr inventory / Cr GRNI</span></div></div>
    <div class="kpi static" style="--kpi-accent:var(--s3)"><div class="lbl">Invoiced</div><div class="val">${compact(tot('inv'))}</div><div class="foot"><span>price variance ${money(po.lines.reduce((t, l) => t + l.variance, 0))}</span></div></div>
    <div class="kpi static" style="--kpi-accent:var(--s4)"><div class="lbl">Approval</div><div class="val" style="font-size:15px">${po.approved_by_name ? esc(po.approved_by_name) : '—'}</div><div class="foot"><span>created by ${esc(po.created_by_name || '–')}${po.approved_at ? ` · approved ${fmtDate(po.approved_at.slice(0, 10))}` : ''}</span></div></div>
  </div>
  <div class="card" style="margin-bottom:16px"><div class="card-head"><h3>Three-way match</h3><span class="sub">Ordered ↔ received ↔ invoiced, per line · price tolerance ±${po.tolerance_pct}%</span></div>
  <div class="table-wrap"><table class="t"><thead><tr><th>#</th><th>Item</th><th class="num">Ordered</th><th class="num">PO price (Rp)</th><th class="num">Amount</th><th class="num">Received</th><th class="num">Invoiced</th><th class="num">To receive</th><th class="num">To invoice</th><th class="num">Price variance</th><th>Match</th></tr></thead>
  <tbody>${po.lines.map((l) => {
    const ok = l.received === l.qty && l.invoiced === l.received;
    const m = l.invoiced > l.received ? '<span class="check bad">✕ billed &gt; received</span>' : ok ? '<span class="check ok">✓ matched</span>' : l.received ? '<span class="dim small">open</span>' : '<span class="dim small">awaiting goods</span>';
    return `<tr><td>${l.line_no}</td><td><span class="mono">${esc(l.item_code)}</span> ${esc(l.item_name)}${l.description ? `<div class="small dim">${esc(l.description)}</div>` : ''}</td>
    <td class="num">${qtyFmt(l.qty)} <span class="dim small">${esc(l.unit)}</span></td><td class="num">${rp(l.price)}</td><td class="num" data-v="${l.amount}">${money(l.amount)}</td>
    <td class="num">${qtyFmt(l.received)}</td><td class="num">${qtyFmt(l.invoiced)}</td><td class="num">${l.to_receive ? qtyFmt(l.to_receive) : '–'}</td><td class="num">${l.to_invoice ? qtyFmt(l.to_invoice) : '–'}</td>
    <td class="num ${l.variance > 0 ? 'neg' : ''}" data-v="${l.variance}">${l.variance ? money(l.variance) : '–'}</td><td>${m}</td></tr>`;
  }).join('')}</tbody>
  <tfoot><tr><td colspan="4">Total</td><td class="num" data-v="${tot('order')}">${money(tot('order'))}</td><td colspan="6"></td></tr></tfoot></table></div>
  ${po.notes ? `<p class="small dim" style="margin:10px 2px 0">${esc(po.notes)}</p>` : ''}</div>
  <div class="card"><div class="card-head"><h3>Linked journals</h3><span class="sub">Goods receipts (GR) and supplier invoices (PJ) matched to this order</span></div>
  <table class="t"><thead><tr><th>Journal</th><th>Date</th><th>Kind</th><th>Reference</th><th>Status</th><th class="num">Total</th></tr></thead>
  <tbody>${po.journals.map((j) => `<tr><td class="nw"><a href="#/journals/${j.id}">${esc(j.number)}</a></td><td class="nw">${fmtDate(j.date)}</td><td>${j.kind === 'GR' ? 'Goods receipt' : 'Supplier invoice'}</td>
    <td class="small">${esc(j.reference || '')}</td><td><span class="badge b-${String(j.status).toLowerCase()}">${esc(j.status)}</span></td><td class="num" data-v="${j.total}">${money(j.total)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">Nothing received or invoiced yet.</td></tr>'}</tbody></table></div>`;
  const reload = () => detail(view, id);
  $('#pdf', view).onclick = printView;
  const act = async (a, msg, okText, danger) => {
    if (!(await confirmDialog(`${okText} ${po.number}`, msg, { okText, danger }))) return;
    try { await capi(`/purchase-orders/${id}/${a}`, { method: 'POST', body: {} }); toast(`${po.number}: ${okText.toLowerCase()} done`, 'ok'); reload(); } catch (e) { errToast(e); }
  };
  const b = (sel, fn) => { const x = $(sel, view); if (x) x.onclick = fn; };
  b('#edit', () => poForm(po, reload));
  b('#approve', () => act('approve', 'The order becomes a commitment: goods can be received against it.', 'Approve'));
  b('#cancel', () => act('cancel', 'Nothing has been received; the order is cancelled and no journal is made.', 'Cancel', true));
  b('#close', () => act('close', 'Quantities not yet delivered are released. Goods already received must be invoiced first.', 'Close'));
  b('#receive', () => receiveForm(po, reload));
  b('#invoice', () => invoiceForm(po, reload));
}

// ---------------------------------------------------------------- forms
const stockItems = () => (state.lookups.items || []).filter((i) => i.is_active && state.lookups.accounts.find((a) => a.id === i.account_id)?.account_type === 'INVENTORY');
const whOpts = (v) => options((state.lookups.warehouses || []).filter((w) => w.is_active || w.id === v), v, { label: (w) => `${w.code} · ${w.name}` });

function poForm(po, done) {
  const sups = (state.lookups.partners || []).filter((p) => ['SUPPLIER', 'BOTH'].includes(p.kind) && (p.is_active || p.id === po?.partner_id));
  const items = stockItems();
  const vat = state.lookups.tax_codes.filter((t) => t.tax_type === 'PPN_IN');
  const row = (l = {}) => `<tr><td><select class="pl-it"><option value="">—</option>${items.map((i) => `<option value="${i.id}" ${i.id === l.item_id ? 'selected' : ''}>${esc(i.code)} · ${esc(i.name)}</option>`).join('')}</select></td>
    <td><input class="pl-q num" value="${l.qty ?? ''}" style="width:80px"></td><td><input class="pl-p num" value="${l.price ? inputRp(l.price) : ''}" style="width:130px"></td>
    <td class="num pl-amt">–</td><td><button type="button" class="icon-btn pl-del" title="Remove line">✕</button></td></tr>`;
  modal({
    title: po ? `Edit ${po.number}` : 'New purchase order', wide: true,
    body: `<form id="pf" class="form-grid">
      <label>Order date<input type="date" name="date" value="${po?.date || todayStr()}"></label>
      <label class="span2">Supplier<select name="partner_id"><option value="">—</option>${sups.map((p) => `<option value="${p.id}" ${p.id === po?.partner_id ? 'selected' : ''}>${esc(p.code)} · ${esc(p.name)}</option>`).join('')}</select></label>
      <label>Deliver to<select name="warehouse_id">${whOpts(po?.warehouse_id || state.lookups.warehouses?.[0]?.id)}</select></label>
      <label>Expected delivery<input type="date" name="expected_date" value="${po?.expected_date || ''}"></label>
      <label>PPN Masukan<select name="vat_code"><option value="">No PPN</option>${vat.map((t) => `<option value="${t.code}" ${t.code === (po ? po.vat_code : vat[0]?.code) ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label>
      <label class="span2">Notes<input name="notes" value="${esc(po?.notes || '')}"></label>
    </form>
    <table class="t" id="pl" style="margin-top:12px"><thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Unit price (Rp, excl. PPN)</th><th class="num">Amount (Rp)</th><th></th></tr></thead>
    <tbody>${(po?.lines || [{}, {}]).map(row).join('')}</tbody><tfoot><tr><td colspan="3"><button type="button" class="btn btn-ghost" id="pl-add">+ Line</button></td><td class="num" id="pl-tot">–</td><td></td></tr></tfoot></table>
    <div class="dim small" style="margin-top:6px">Approval by someone other than the creator turns the order into a commitment. No journal is made until goods are received.</div>
    <div class="form-error" id="pf-err"></div>`,
    foot: `<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="pf-save">${po ? 'Save' : 'Create order'}</button>`,
    onOpen: (el, close) => {
      const tb = $('#pl tbody', el);
      const calc = () => {
        let t = 0;
        $$('tr', tb).forEach((tr) => { const a = num($('.pl-q', tr).value) * num($('.pl-p', tr).value); t += a; $('.pl-amt', tr).textContent = a ? rp(Math.round(a * 100)) : '–'; });
        $('#pl-tot', el).textContent = rp(Math.round(t * 100));
      };
      calc();
      tb.addEventListener('input', calc);
      tb.addEventListener('change', (e) => {
        if (!e.target.classList.contains('pl-it')) return;
        const tr = e.target.closest('tr'), p = $('.pl-p', tr);
        if (!p.value) {   // suggest the current moving-average cost
          capi(`/items/${e.target.value}/cost?date=${$('[name=date]', el).value}&qty=1`).then((q) => { if (!p.value && q.on_hand) { p.value = Math.round(q.value / q.on_hand / 100); calc(); } }).catch(() => {});
        }
      });
      on(tb, 'click', '.pl-del', (e, b) => { b.closest('tr').remove(); calc(); });
      $('#pl-add', el).onclick = () => { tb.insertAdjacentHTML('beforeend', row()); };
      $('#pf-save', el).onclick = async () => {
        const f = Object.fromEntries(new FormData($('#pf', el)));
        const lines = $$('tr', tb).map((tr) => ({ item_id: +$('.pl-it', tr).value || null, qty: num($('.pl-q', tr).value), price: num($('.pl-p', tr).value) }))
          .filter((l) => l.item_id || l.qty || l.price);
        const body = { ...f, partner_id: +f.partner_id || null, warehouse_id: +f.warehouse_id || null, expected_date: f.expected_date || null, vat_code: f.vat_code || null, lines };
        try {
          const r = await capi(po ? `/purchase-orders/${po.id}` : '/purchase-orders', { method: po ? 'PUT' : 'POST', body });
          close(); toast(po ? 'Order saved' : 'Purchase order created — awaiting approval', 'ok');
          done(po ? po.id : r.id);
        } catch (err) { $('#pf-err', el).textContent = err.message; }
      };
    },
  });
}

function receiveForm(po, done) {
  const ls = po.lines.filter((l) => l.to_receive > 0);
  modal({
    title: `Receive goods · ${po.number}`, wide: true,
    body: `<form id="rf" class="form-grid">
      <label>Receipt date<input type="date" name="date" value="${todayStr()}"></label>
      <label>Into warehouse<select name="warehouse_id">${whOpts(po.warehouse_id)}</select></label>
      <label class="span2">Delivery note / reference<input name="reference" placeholder="Surat jalan no."></label></form>
    <table class="t" style="margin-top:12px"><thead><tr><th>Item</th><th class="num">Still on order</th><th class="num">Received now</th><th class="num">PO price (Rp)</th></tr></thead>
    <tbody>${ls.map((l) => `<tr data-l="${l.id}"><td><span class="mono">${esc(l.item_code)}</span> ${esc(l.item_name)}</td><td class="num">${qtyFmt(l.to_receive)} ${esc(l.unit)}</td>
      <td class="num"><input class="rq num" value="${l.to_receive}" style="width:90px"></td><td class="num">${rp(l.price)}</td></tr>`).join('')}</tbody></table>
    <div class="dim small" style="margin-top:6px">Posts a Goods Receipt journal (submitted for approval): Dr inventory at PO price, into the chosen warehouse / Cr goods received not invoiced. Receiving more than ordered is refused.</div>
    <div class="form-error" id="rf-err"></div>`,
    foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="rf-save">Record receipt</button>',
    onOpen: (el, close) => {
      $('#rf-save', el).onclick = async () => {
        const f = Object.fromEntries(new FormData($('#rf', el)));
        const lines = $$('tr[data-l]', el).map((tr) => ({ po_line_id: +tr.dataset.l, qty: num($('.rq', tr).value) })).filter((l) => l.qty);
        try {
          const r = await capi(`/purchase-orders/${po.id}/receive`, { method: 'POST', body: { ...f, warehouse_id: +f.warehouse_id, lines } });
          close(); toast(`Goods receipt ${money(r.total)} submitted for approval`, 'ok'); done();
        } catch (err) { $('#rf-err', el).textContent = err.message; }
      };
    },
  });
}

function invoiceForm(po, done) {
  const ls = po.lines.filter((l) => l.to_invoice > 0);
  const tol = po.tolerance_pct;
  const vt = state.lookups.tax_codes.find((t) => t.code === po.vat_code);
  modal({
    title: `Supplier invoice · ${po.number} · ${po.partner_name}`, wide: true,
    body: `<form id="vf" class="form-grid">
      <label>Invoice date<input type="date" name="date" value="${todayStr()}"></label>
      <label>Supplier invoice no.<input name="reference" required></label>
      <label>Due date<input type="date" name="due_date" placeholder="terms"></label>
      <label>PPN Masukan (Rp)<input name="vat" class="num" placeholder="auto"></label></form>
    <table class="t" style="margin-top:12px"><thead><tr><th>Item</th><th class="num">Received, not invoiced</th><th class="num">Qty invoiced</th><th class="num">PO price (Rp)</th><th class="num">Invoice price (Rp)</th><th class="num">Deviation</th><th class="num">Amount (Rp)</th></tr></thead>
    <tbody>${ls.map((l) => `<tr data-l="${l.id}" data-p="${l.price}"><td><span class="mono">${esc(l.item_code)}</span> ${esc(l.item_name)}</td><td class="num">${qtyFmt(l.to_invoice)} ${esc(l.unit)}</td>
      <td class="num"><input class="vq num" value="${l.to_invoice}" style="width:80px"></td><td class="num">${rp(l.price)}</td>
      <td class="num"><input class="vp num" value="${inputRp(l.price)}" style="width:130px"></td><td class="num vd">–</td><td class="num va">–</td></tr>`).join('')}</tbody>
    <tfoot><tr><td colspan="6">DPP</td><td class="num" id="v-dpp">–</td></tr><tr><td colspan="6">PPN ${esc(vt ? vt.name : '— none')}</td><td class="num" id="v-ppn">–</td></tr><tr><td colspan="6">Payable to supplier</td><td class="num" id="v-tot">–</td></tr></tfoot></table>
    <div class="dim small" style="margin-top:6px">Three-way match: quantity ≤ received and not yet invoiced; price within ±${tol}% of the PO. Posts Dr GRNI at PO price, the difference to purchase price variance, Dr PPN Masukan / Cr accounts payable.</div>
    <div class="form-error" id="vf-err"></div>`,
    foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="vf-save">Record invoice</button>',
    onOpen: (el, close) => {
      const calc = () => {
        let dpp = 0;
        $$('tr[data-l]', el).forEach((tr) => {
          const p0 = +tr.dataset.p, p = Math.round(num($('.vp', tr).value) * 100), q = num($('.vq', tr).value);
          const dev = p0 ? (p - p0) / p0 * 100 : 0;
          $('.vd', tr).innerHTML = `<span class="${Math.abs(dev) > tol ? 'neg' : dev ? '' : 'dim'}">${dev >= 0 ? '+' : ''}${dev.toFixed(2)}%</span>`;
          const a = Math.round(q * p); dpp += a; $('.va', tr).textContent = rp(a);
        });
        const vInput = $('[name=vat]', el).value;
        const ppn = vInput !== '' ? Math.round(num(vInput) * 100) : vt ? Math.round(dpp * (vt.dpp_factor ?? 1) * vt.rate / 100) : 0;
        $('#v-dpp', el).textContent = rp(dpp); $('#v-ppn', el).textContent = rp(ppn); $('#v-tot', el).textContent = rp(dpp + ppn);
      };
      calc();
      el.addEventListener('input', calc);
      $('#vf-save', el).onclick = async () => {
        const f = Object.fromEntries(new FormData($('#vf', el)));
        const lines = $$('tr[data-l]', el).map((tr) => ({ po_line_id: +tr.dataset.l, qty: num($('.vq', tr).value), price: num($('.vp', tr).value) })).filter((l) => l.qty);
        const body = { date: f.date, reference: f.reference, lines, due_date: f.due_date || null };
        if (f.vat !== '') body.vat = num(f.vat);
        try {
          const r = await capi(`/purchase-orders/${po.id}/invoice`, { method: 'POST', body });
          close(); toast(`Supplier invoice ${money(r.dpp + r.vat)} submitted${r.variance ? ` · price variance ${money(r.variance)}` : ''}`, 'ok'); done();
        } catch (err) { $('#vf-err', el).textContent = err.message; }
      };
    },
  });
}

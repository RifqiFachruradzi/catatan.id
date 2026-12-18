import {
  reset, state, capi, esc, $, money, compact, pct, qs, setQs, go, fmtDate, todayStr, can, toast, modal, formData, options,
  exportXlsx, printHead, printView, checkBadge, unitLabel, dataTable, setCrumbs, accountsPostable, parseNum,
} from '../core.js';
import { barChart } from '../charts.js';

const qtyFmt = (v) => new Intl.NumberFormat('id-ID', { maximumFractionDigits: 3 }).format(v || 0);
const rp = (minor) => money(minor, { unit: 1 });

export async function render(view) {
  reset(view);
  const path = location.hash.replace(/^#\//, '').split('?')[0].split('/');
  setCrumbs(state.companies.find((c) => c.id === state.cid)?.code || '', 'Inventory');
  if (path[1]) return card(view, +path[1]);
  const tab = qs().get('tab') || 'items';
  if (tab === 'warehouses') return warehouses(view);
  if (tab === 'nrv') return nrv(view);
  return items(view);
}

const TABS = [['items', 'Items'], ['warehouses', 'Warehouses'], ['nrv', 'NRV review (PSAK 202)']];
function tabsHtml(tab) {
  return `<div class="tabs" id="tabs">${TABS.map(([k, l]) => `<a data-t="${k}" class="${k === tab ? 'on' : ''}">${l}</a>`).join('')}</div>`;
}
function bindTabs(view) {
  $('#tabs', view).addEventListener('click', (e) => { const a = e.target.closest('a[data-t]'); if (a) { setQs({ tab: a.dataset.t }); render(view); } });
}
const whName = (code) => (state.lookups.warehouses || []).find((w) => w.code === code)?.name || code;

// ------------------------------------------------------------------ items
async function items(view) {
  const q = qs();
  const asOf = q.get('as_of') || todayStr();
  const d = await capi(`/items?as_of=${asOf}`);
  const rc = d.reconciliation;
  const live = d.items.filter((i) => i.is_active || i.qty);
  const cats = [...new Set(live.map((i) => i.category || 'Other'))].sort();
  const byCat = cats.map((c) => live.filter((i) => (i.category || 'Other') === c).reduce((t, i) => t + i.value, 0));
  const goods = live.filter((i) => i.revenue_ytd);
  const rev = goods.reduce((t, i) => t + i.revenue_ytd, 0), cogs = goods.reduce((t, i) => t + i.cogs_ytd, 0);
  const out = live.filter((i) => i.is_active && i.qty <= 0);
  const kpi = (label, val, foot, accent) => `<div class="kpi static" style="--kpi-accent:${accent}"><div class="lbl">${label}</div><div class="val">${val}</div><div class="foot">${foot}</div></div>`;
  view.innerHTML = `
  <div class="page-head"><div><h1>Inventory</h1><div class="sub">Stock ledger per item · perpetual, moving-average cost · from posted journals · in ${esc(unitLabel())}</div></div>
    <div class="actions">${can.write() ? '<button class="btn btn-gold" id="add">+ New item</button>' : ''}<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  ${tabsHtml('items')}
  ${printHead('Daftar Persediaan', `Per ${fmtDate(asOf)} · ${unitLabel()}`)}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Apply</button>
    <label>Search<input id="s" placeholder="Code or name"></label><label>Category<select id="cat"><option value="">All</option>${cats.map((c) => `<option>${esc(c)}</option>`).join('')}</select></label>
    ${d.warehouses.length > 1 ? `<label>Warehouse<select id="wh"><option value="">All</option>${d.warehouses.map((w) => `<option value="${esc(w.code)}">${esc(w.code)}</option>`).join('')}</select></label>` : ''}
    <label class="inline"><input type="checkbox" id="low"> Below reorder level only</label>
    <span class="spacer"></span>${checkBadge(rc.ok, `Stock ledger = inventory accounts (${money(rc.gl_balance)})`, `Stock ledger differs from GL by ${money(rc.difference)}`)}</div>
  <div class="kpis">
    ${kpi('Inventory value', compact(d.total_value), `<span>${live.length} items · ${cats.length} categories</span>`, 'var(--s1)')}
    ${kpi('Below reorder level', d.below_reorder, `<span>${d.items.filter((i) => i.below_reorder).map((i) => esc(i.code)).slice(0, 4).join(', ') || 'none'}</span>`, 'var(--s4)')}
    ${kpi('Out of stock', out.length, `<span>${out.map((i) => esc(i.code)).slice(0, 4).join(', ') || 'none'}</span>`, 'var(--s2)')}
    ${kpi('Gross margin YTD', rev ? pct((rev - cogs) / rev * 100) : '–', `<span>item-tagged sales ${compact(rev)}</span>`, 'var(--s3)')}
  </div>
  <div class="grid g2" style="margin-bottom:16px">
    <div class="card"><div class="card-head"><h3>Value by category</h3><span class="sub">Carrying amount at moving-average cost</span></div><div id="c-cat"></div></div>
    <div class="card"><div class="card-head"><h3>Reconciliation to the General Ledger</h3><span class="sub">Item openings + posted movements vs inventory accounts</span></div>
      <table class="t"><thead><tr><th>Account</th><th class="num">GL</th><th class="num">Stock ledger</th><th class="num">Difference</th></tr></thead><tbody>
      ${rc.accounts.map((a) => `<tr><td><a href="#/ledger?account=${encodeURIComponent(a.code)}&to=${asOf}"><span class="mono">${esc(a.code)}</span></a> ${esc(a.name)}
        ${a.unassigned_lines ? `<div class="small neg">Lines without an item: ${money(a.unassigned_lines)}</div>` : ''}${a.unallocated_opening ? `<div class="small neg">Opening not allocated to items: ${money(a.unallocated_opening)}</div>` : ''}</td>
        <td class="num">${money(a.gl_balance)}</td><td class="num">${money(a.subledger)}</td><td class="num ${a.difference ? 'neg' : ''}">${money(a.difference)}</td></tr>`).join('')}
      </tbody><tfoot><tr><td>Total</td><td class="num">${money(rc.gl_balance)}</td><td class="num">${money(rc.subledger)}</td><td class="num">${money(rc.difference)}</td></tr></tfoot></table></div>
  </div>
  <div id="tbl"></div>`;
  barChart($('#c-cat', view), { labels: cats, height: 200, series: [{ name: 'Value', values: byCat }],
    onClick: (i) => { $('#cat', view).value = cats[i]; filter(); } });
  const cols = [
    { key: 'code', label: 'Code', render: (r) => `<span class="mono">${esc(r.code)}</span>` },
    { key: 'name', label: 'Item', render: (r) => `${esc(r.name)}${r.is_active ? '' : ' <span class="badge b-void">Inactive</span>'}${r.below_reorder ? ` <span class="badge b-submitted" title="At or below reorder level ${qtyFmt(r.reorder_level)}">Reorder</span>` : ''}` },
    { key: 'category', label: 'Category', cls: 'small' },
    { key: 'qty', label: 'On hand', num: true, render: (r) => `${qtyFmt(r.qty)} <span class="dim small">${esc(r.unit)}</span>` },
    ...(d.warehouses.length > 1 ? [{ key: 'by_warehouse', label: 'By warehouse', cls: 'small nw', sort: (r) => Object.keys(r.by_warehouse || {}).length,
      render: (r) => Object.entries(r.by_warehouse || {}).filter(([, v]) => v).map(([k, v]) => `<span title="${esc(whName(k))}">${esc(k.replace(/^WH-/, ''))} ${qtyFmt(v)}</span>`).join(' · ') || '–' }] : []),
    { key: 'avg_cost', label: 'Avg cost (Rp)', num: true, render: (r) => (r.qty ? rp(r.avg_cost) : '–') },
    { key: 'value', label: 'Value', money: true },
    { key: 'days_cover', label: 'Cover (days)', num: true, sort: (r) => r.days_cover ?? 1e9, render: (r) => (r.days_cover === null ? '–' : `<span class="${r.days_cover < 14 ? 'neg' : ''}">${r.days_cover}</span>`) },
    { key: 'qty_sold_ytd', label: 'Sold YTD', num: true, render: (r) => (r.qty_sold_ytd ? qtyFmt(r.qty_sold_ytd) : '–') },
    { key: 'margin_ytd', label: 'Margin YTD', num: true, sort: (r) => r.margin_ytd ?? -1e9, render: (r) => (r.margin_ytd === null ? '–' : pct(r.margin_ytd)) },
    { key: 'last_out', label: 'Last issue', render: (r) => (r.last_out ? fmtDate(r.last_out) : '–') },
  ];
  const wcol = d.warehouses.length > 1 ? 1 : 0;
  const foot = (rows) => `<tr><td colspan="${5 + wcol}">Total</td><td class="num" data-v="${rows.reduce((t, r) => t + r.value, 0)}">${money(rows.reduce((t, r) => t + r.value, 0))}</td><td colspan="4"></td></tr>`;
  const tbl = dataTable($('#tbl', view), { columns: cols, rows: d.items, pageSize: 0, footer: foot(d.items), onRow: (r) => go(`#/inventory/${r.id}?to=${asOf}`), emptyText: 'No items yet.' });
  function filter() {
    const s = $('#s', view).value.toLowerCase(), c = $('#cat', view).value, low = $('#low', view).checked, w = $('#wh', view)?.value;
    tbl.redraw(d.items.filter((i) => (!c || (i.category || 'Other') === c) && (!low || i.below_reorder) && (!w || (i.by_warehouse || {})[w])
      && (!s || `${i.code} ${i.name}`.toLowerCase().includes(s))));
  }
  $('#s', view).oninput = filter; $('#cat', view).onchange = filter; $('#low', view).onchange = filter;
  if ($('#wh', view)) $('#wh', view).onchange = filter;
  bindTabs(view);
  $('#apply', view).onclick = () => { setQs({ as_of: $('#f-asof', view).value }); items(view); };
  $('#pdf', view).onclick = printView;
  const add = $('#add', view);
  if (add) add.onclick = () => itemForm(null, () => items(view));
  $('#xls', view).onclick = () => exportXlsx(`inventory-${asOf}`, [{
    name: 'Inventory', title: `Daftar persediaan per ${asOf}`,
    columns: [{ label: 'Code' }, { label: 'Item', width: 38 }, { label: 'Category', width: 18 }, { label: 'Unit' }, { label: 'On hand' },
      ...d.warehouses.map((w) => ({ label: w.code })), { label: 'Avg cost (Rp)', type: 'money' },
      { label: 'Value', type: 'money' }, { label: 'Reorder level' }, { label: 'Cover (days)' }, { label: 'Sold YTD' }, { label: 'Revenue YTD', type: 'money' }, { label: 'COGS YTD', type: 'money' }],
    rows: d.items.map((i) => [i.code, i.name, i.category || '', i.unit, i.qty, ...d.warehouses.map((w) => (i.by_warehouse || {})[w.code] || 0),
      i.avg_cost, i.value, i.reorder_level, i.days_cover ?? '', i.qty_sold_ytd, i.revenue_ytd, i.cogs_ytd]),
  }]);
}

// ------------------------------------------------------------- stock card
async function card(view, id) {
  const q = qs();
  const to = q.get('to') || todayStr();
  const from = q.get('from') || `${to.slice(0, 4)}-01-01`;
  const d = await capi(`/items/${id}/card?from=${from}&to=${to}`);
  const it = d.item;
  setCrumbs(state.companies.find((c) => c.id === state.cid)?.code || '', 'Inventory', it.code);
  const flagged = d.lines.filter((l) => l.cost_variance);
  view.innerHTML = `
  <div class="page-head"><div><h1><span class="mono">${esc(it.code)}</span> ${esc(it.name)}</h1><div class="sub">Stock card (kartu stok) · ${esc(it.account_code)} ${esc(it.account_name)} · ${esc(d.method)}</div></div>
    <div class="actions"><a class="btn btn-ghost" href="#/inventory">← Inventory</a>${can.write() ? '<button class="btn" id="edit">Edit item</button>' : ''}<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  ${printHead(`Kartu Stok — ${it.code} ${it.name}`, `${fmtDate(from)} – ${fmtDate(to)}`)}
  <div class="filters"><label>From<input type="date" id="f-from" value="${from}"></label><label>To<input type="date" id="f-to" value="${to}"></label><button class="btn btn-primary" id="apply">Apply</button>
    <span class="spacer"></span>${flagged.length ? `<span class="check bad">✕ ${flagged.length} issue(s) not at moving-average cost</span>` : '<span class="check ok">✓ Every issue at moving-average cost</span>'}</div>
  <div class="kpis">
    <div class="kpi static" style="--kpi-accent:var(--s1)"><div class="lbl">On hand ${fmtDate(to)}</div><div class="val">${qtyFmt(d.closing_qty)} <span class="small dim">${esc(it.unit)}</span></div><div class="foot"><span>opening ${qtyFmt(d.opening_qty)}</span></div></div>
    <div class="kpi static" style="--kpi-accent:var(--s3)"><div class="lbl">Value</div><div class="val">${compact(d.closing_value)}</div><div class="foot"><span>avg cost ${rp(d.closing_avg)} / ${esc(it.unit)}</span></div></div>
    <div class="kpi static" style="--kpi-accent:var(--s2)"><div class="lbl">Received in period</div><div class="val">${qtyFmt(d.lines.reduce((t, l) => t + l.qty_in, 0))}</div><div class="foot"><span>${money(d.lines.reduce((t, l) => t + l.value_in, 0))}</span></div></div>
    <div class="kpi static" style="--kpi-accent:var(--s4)"><div class="lbl">Issued in period</div><div class="val">${qtyFmt(d.lines.reduce((t, l) => t + l.qty_out, 0))}</div><div class="foot"><span>${money(d.lines.reduce((t, l) => t + l.value_out, 0))}</span></div></div>
  </div>
  ${Object.keys(d.by_warehouse || {}).length > 1 ? `<div class="filters"><span class="small dim">On hand by warehouse ${fmtDate(to)}:</span> ${Object.entries(d.by_warehouse).map(([k, v]) => `<span class="badge b-open" title="${esc(whName(k))}">${esc(k)} · ${qtyFmt(v)} ${esc(it.unit)}</span>`).join(' ')}</div>` : ''}
  <div class="card"><div class="table-wrap"><table class="t"><thead><tr><th>Date</th><th>Journal</th><th>Warehouse</th><th>Description</th><th class="num">In</th><th class="num">Out</th><th class="num">Unit cost (Rp)</th><th class="num">Value in</th><th class="num">Value out</th><th class="num">Qty on hand</th><th class="num">Avg cost (Rp)</th><th class="num">Value on hand</th></tr></thead>
  <tbody><tr class="subtotal"><td colspan="9">Opening ${fmtDate(from)}</td><td class="num">${qtyFmt(d.opening_qty)}</td><td class="num">${d.opening_qty ? rp(Math.round(d.opening_value / d.opening_qty)) : '–'}</td><td class="num" data-v="${d.opening_value}">${money(d.opening_value)}</td></tr>
  ${d.lines.map((l) => `<tr><td class="nw">${fmtDate(l.date)}</td><td class="nw"><a href="#/journals/${l.journal_id}">${esc(l.number)}</a></td><td class="small nw" title="${l.warehouse ? `${esc(whName(l.warehouse))}: ${qtyFmt(l.warehouse_qty)} after this line` : ''}">${esc(l.warehouse || '')}</td><td class="small">${esc(l.description || '')}${l.counterparty ? ` <span class="dim">· ${esc(l.counterparty)}</span>` : ''}${l.cost_variance ? ` <span class="badge b-rejected" title="Differs from moving-average cost by ${rp(l.cost_variance)}">cost ≠ average</span>` : ''}</td>
    <td class="num">${l.qty_in ? qtyFmt(l.qty_in) : ''}</td><td class="num">${l.qty_out ? qtyFmt(l.qty_out) : ''}</td><td class="num">${l.unit_cost !== null ? rp(l.unit_cost) : '<span class="dim">value only</span>'}</td>
    <td class="num" data-v="${l.value_in}">${l.value_in ? money(l.value_in) : ''}</td><td class="num" data-v="${l.value_out}">${l.value_out ? money(l.value_out) : ''}</td>
    <td class="num">${qtyFmt(l.qty)}</td><td class="num">${l.qty ? rp(l.avg_cost) : '–'}</td><td class="num" data-v="${l.value}">${money(l.value)}</td></tr>`).join('') || '<tr><td colspan="12" class="empty">No movements in this period.</td></tr>'}
  </tbody><tfoot><tr><td colspan="9">Closing ${fmtDate(to)}</td><td class="num">${qtyFmt(d.closing_qty)}</td><td class="num">${d.closing_qty ? rp(d.closing_avg) : '–'}</td><td class="num" data-v="${d.closing_value}">${money(d.closing_value)}</td></tr></tfoot></table></div></div>`;
  $('#apply', view).onclick = () => { setQs({ from: $('#f-from', view).value, to: $('#f-to', view).value }); card(view, id); };
  $('#pdf', view).onclick = printView;
  const ed = $('#edit', view);
  if (ed) ed.onclick = () => itemForm(it, () => card(view, id));
  $('#xls', view).onclick = () => exportXlsx(`stock-card-${it.code}-${to}`, [{
    name: 'Stock card', title: `Kartu stok ${it.code} ${it.name} — ${from} s.d. ${to}`,
    columns: [{ label: 'Date' }, { label: 'Journal' }, { label: 'Warehouse' }, { label: 'Description', width: 40 }, { label: 'In' }, { label: 'Out' }, { label: 'Unit cost (Rp)', type: 'money' },
      { label: 'Value in', type: 'money' }, { label: 'Value out', type: 'money' }, { label: 'Qty on hand' }, { label: 'Value on hand', type: 'money' }],
    rows: [['', 'Opening', '', '', '', '', '', 0, 0, d.opening_qty, d.opening_value],
      ...d.lines.map((l) => [l.date, l.number, l.warehouse || '', l.description || '', l.qty_in, l.qty_out, l.unit_cost ?? '', l.value_in, l.value_out, l.qty, l.value])],
  }]);
}

// -------------------------------------------------------------- item form
function itemForm(it, done) {
  const accts = accountsPostable();
  const sel = (filter, v, empty) => options(accts.filter(filter), v, { label: (a) => `${a.code} · ${a.name}`, empty });
  const used = it && (it.qty || it.last_in || it.last_out);
  modal({
    title: it ? `Edit ${it.code} · ${it.name}` : 'New item',
    wide: true,
    body: `<form id="if" class="form-grid">
      <label>Code<input name="code" value="${esc(it?.code || '')}" required maxlength="30"></label>
      <label class="span2">Name<input name="name" value="${esc(it?.name || '')}" required></label>
      <label>Unit<input name="unit" value="${esc(it?.unit || 'PCS')}" maxlength="12"></label>
      <label>Category<input name="category" value="${esc(it?.category || '')}" list="cats"></label>
      <label>Inventory account<select name="account_id" ${used ? 'disabled title="Locked: the item has stock movements"' : ''}>${sel((a) => a.account_type === 'INVENTORY', it?.account_id)}</select></label>
      <label>Cost of sales account<select name="cogs_account_id">${sel((a) => ['COGS', 'OPEX'].includes(a.category), it?.cogs_account_id, '—')}</select></label>
      <label>Revenue account<select name="revenue_account_id">${sel((a) => a.category === 'REVENUE' && a.account_type !== 'SALES_RETURN', it?.revenue_account_id, '—')}</select></label>
      <label>List price (Rp / unit)<input name="sale_price" class="num" value="${it ? it.sale_price / 100 : 0}"></label>
      <label>Reorder level (qty)<input name="reorder_level" class="num" value="${it?.reorder_level ?? 0}"></label>
      <fieldset class="full"><legend>Go-live opening (stock taken over at the go-live date)</legend><div class="form-grid">
        <label>Opening quantity<input name="opening_qty" class="num" value="${it?.opening_qty ?? 0}" ${used ? 'disabled' : ''}></label>
        <label>Opening value (Rp)<input name="opening_value" class="num" value="${it ? it.opening_value / 100 : 0}" ${used ? 'disabled' : ''}></label>
        <div class="dim small span2">Item openings on an account must add up to its COA opening balance; the difference shows in the reconciliation.${used ? ' Locked: the item has stock movements.' : ''}</div></div></fieldset>
      <fieldset class="full"><legend>e-Faktur (Coretax)</legend><div class="form-grid">
        <label>Goods / service code<input name="tax_item_code" value="${esc(it?.tax_item_code || '000000')}" maxlength="12"></label>
        <label>Unit code<input name="tax_unit_code" value="${esc(it?.tax_unit_code || 'UM.0018')}" maxlength="12"></label>
        <div class="dim small span2">Codes from DJP's Coretax reference tables; check them against the current list.</div></div></fieldset>
      <label class="inline"><input type="checkbox" name="is_active" ${!it || it.is_active ? 'checked' : ''}> Active</label>
    </form><div class="form-error" id="if-err"></div>`,
    foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="if-save">Save</button>',
    onOpen: (el, close) => {
      $('#if-save', el).onclick = async () => {
        const f = formData($('#if', el));
        const n = (v) => Number(String(v ?? '').replace(/\./g, '').replace(',', '.')) || 0;
        const body = { ...f, is_active: f.is_active ? 1 : 0, sale_price: n(f.sale_price), reorder_level: n(f.reorder_level),
          cogs_account_id: f.cogs_account_id || null, revenue_account_id: f.revenue_account_id || null };
        if (used) { delete body.account_id; delete body.opening_qty; delete body.opening_value; } else { body.opening_qty = n(f.opening_qty); body.opening_value = n(f.opening_value); }
        try {
          await capi(it ? `/items/${it.id}` : '/items', { method: it ? 'PUT' : 'POST', body });
          close(); toast('Item saved', 'ok');
          state.lookups = await capi('/lookups');
          done();
        } catch (err) { $('#if-err', el).textContent = err.message; }
      };
    },
  });
}

// ------------------------------------------------------------ warehouses
async function warehouses(view) {
  const asOf = qs().get('as_of') || todayStr();
  const d = await capi(`/items?as_of=${asOf}`);
  const stats = d.warehouses.map((w) => {
    const its = d.items.filter((i) => (i.by_warehouse || {})[w.code]);
    return { ...w, items: its.length, qty: its.reduce((t, i) => t + i.by_warehouse[w.code], 0),
      value: its.reduce((t, i) => t + Math.round(i.by_warehouse[w.code] * (i.avg_cost || 0)), 0) };
  });
  const branches = state.lookups.branches || [];
  view.innerHTML = `
  <div class="page-head"><div><h1>Inventory</h1><div class="sub">Warehouses · quantities are tracked per warehouse, cost is one moving average per item across the company</div></div>
    <div class="actions">${can.write() ? '<button class="btn btn-gold" id="add">+ New warehouse</button>' : ''}<button class="btn" id="pdf">⎙ PDF</button></div></div>
  ${tabsHtml('warehouses')}
  ${printHead('Daftar Gudang', `Per ${fmtDate(asOf)} · ${unitLabel()}`)}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Apply</button></div>
  <div class="card" style="margin-bottom:16px"><table class="t"><thead><tr><th>Code</th><th>Name</th><th>Branch</th><th class="num">Items held</th><th class="num">Units</th><th class="num">Value (at average cost)</th><th class="num">Share</th><th></th></tr></thead>
  <tbody>${stats.map((w) => `<tr><td class="mono">${esc(w.code)}</td><td>${esc(w.name)}${w.is_default ? ' <span class="badge b-closed" title="Receives go-live openings and lines without a warehouse">Default</span>' : ''}${w.is_active ? '' : ' <span class="badge b-void">Inactive</span>'}</td>
    <td class="small">${esc(w.branch_code || '–')}</td><td class="num">${w.items}</td><td class="num">${qtyFmt(w.qty)}</td><td class="num" data-v="${w.value}">${money(w.value)}</td>
    <td class="num">${d.total_value ? `${(w.value / d.total_value * 100).toFixed(1)}%` : '–'}</td>
    <td>${can.write() ? `<button class="btn btn-ghost btn-sm" data-ed="${w.id}">Edit</button>` : ''}</td></tr>`).join('')}</tbody>
  <tfoot><tr><td colspan="5">Total</td><td class="num" data-v="${d.total_value}">${money(d.total_value)}</td><td colspan="2"></td></tr></tfoot></table>
  <p class="small dim" style="margin:10px 2px 0">Values are quantity × the item's company-wide moving-average cost; small rounding against the inventory account is absorbed in the item total.
  Move stock between warehouses with an Inventory (IV) journal in Transactions → Quick entry → Stock transfer: the issue and the receipt carry the same cost, so the transfer changes no account balance.</p></div>
  <div class="card"><div class="card-head"><h3>Stock by item and warehouse</h3><span class="sub">Units on hand</span></div><div class="table-wrap"><table class="t"><thead><tr><th>Item</th>${d.warehouses.map((w) => `<th class="num">${esc(w.code)}</th>`).join('')}<th class="num">Total</th></tr></thead>
  <tbody>${d.items.filter((i) => i.qty).map((i) => `<tr><td><a href="#/inventory/${i.id}"><span class="mono">${esc(i.code)}</span></a> <span class="small dim">${esc(i.name)}</span></td>
    ${d.warehouses.map((w) => `<td class="num">${(i.by_warehouse || {})[w.code] ? qtyFmt(i.by_warehouse[w.code]) : '<span class="dim">–</span>'}</td>`).join('')}<td class="num">${qtyFmt(i.qty)} <span class="dim small">${esc(i.unit)}</span></td></tr>`).join('')}</tbody></table></div></div>`;
  bindTabs(view);
  $('#pdf', view).onclick = printView;
  $('#apply', view).onclick = () => { setQs({ tab: 'warehouses', as_of: $('#f-asof', view).value }); warehouses(view); };
  const form = (w) => modal({
    title: w ? `Edit ${w.code}` : 'New warehouse',
    body: `<form id="wf" class="form-grid"><label>Code<input name="code" value="${esc(w?.code || 'WH-')}" maxlength="20"></label>
      <label class="span2">Name<input name="name" value="${esc(w?.name || '')}"></label>
      <label>Branch<select name="branch_id">${options(branches, w?.branch_id, { empty: '—' })}</select></label>
      <label class="inline"><input type="checkbox" name="is_active" ${!w || w.is_active ? 'checked' : ''}> Active</label></form>
      <div class="dim small">A warehouse can be deactivated only when it holds no stock; the default warehouse cannot be deactivated.</div><div class="form-error" id="wf-err"></div>`,
    foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="wf-save">Save</button>',
    onOpen: (el, close) => {
      $('#wf-save', el).onclick = async () => {
        const f = formData($('#wf', el));
        try {
          await capi(w ? `/warehouses/${w.id}` : '/warehouses', { method: w ? 'PUT' : 'POST', body: { ...f, branch_id: +f.branch_id || null, is_active: f.is_active ? 1 : 0 } });
          close(); toast('Warehouse saved', 'ok'); state.lookups = await capi('/lookups'); warehouses(view);
        } catch (err) { $('#wf-err', el).textContent = err.message; }
      };
    },
  });
  const add = $('#add', view);
  if (add) add.onclick = () => form(null);
  view.querySelectorAll('[data-ed]').forEach((b) => { b.onclick = () => form(stats.find((w) => w.id === +b.dataset.ed)); });
}

// ------------------------------------------------------------ NRV review
const BASIS = { 'Average selling price, last 90 days': 'Avg sale, 90 days', 'List price': 'List price', 'Reviewer estimate': 'Reviewer',
  'No selling price: internal-use item, carried at cost': 'No price · at cost' };
async function nrv(view, overrides = {}, pctIn = null) {
  const asOf = qs().get('as_of') || todayStr();
  const d = await capi('/nrv-review', { method: 'POST', body: { as_of: asOf, overrides, cost_to_sell_pct: pctIn } });
  const flagged = d.items.filter((x) => x.writedown || x.slow_moving);
  const kpi = (label, val, foot, accent) => `<div class="kpi static" style="--kpi-accent:${accent}"><div class="lbl">${label}</div><div class="val">${val}</div><div class="foot">${foot}</div></div>`;
  const noAcct = !d.allowance_account || !d.expense_account;
  view.innerHTML = `
  <div class="page-head"><div><h1>Inventory</h1><div class="sub">Lower of cost and net realisable value (PSAK 202) · per item · NRV = estimated selling price less ${d.cost_to_sell_pct}% costs to sell</div></div>
    <div class="actions">${can.write() ? `<button class="btn btn-gold" id="book" ${d.adjustment && !d.pending && !noAcct ? '' : 'disabled'}>Book adjustment ${d.adjustment ? money(d.adjustment) : ''}</button>` : ''}<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  ${tabsHtml('nrv')}
  ${printHead('Review Nilai Realisasi Neto Persediaan', `Per ${fmtDate(asOf)} · ${unitLabel()}`)}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><label>Costs to sell (%)<input id="f-pct" class="num" style="width:70px" value="${d.cost_to_sell_pct}"></label>
    <button class="btn btn-primary" id="apply">Recalculate</button><label class="inline"><input type="checkbox" id="only"> Write-downs and slow movers only</label>
    <span class="spacer"></span>${d.pending ? `<span class="check bad">Adjustment ${esc(d.pending)} awaiting approval</span>` : noAcct ? '<span class="check bad">✕ Add INVENTORY_ALLOWANCE and INVENTORY_WRITEDOWN accounts</span>' : d.adjustment ? '<span class="check bad">Allowance differs from the review</span>' : '<span class="check ok">✓ Allowance equals the review</span>'}</div>
  <div class="kpis">
    ${kpi('Inventory at cost', compact(d.cost), `<span>${d.items.length} items on hand</span>`, 'var(--s1)')}
    ${kpi('Write-down required', compact(d.target_allowance), `<span>${d.items.filter((x) => x.writedown).length} item(s) with NRV below cost</span>`, 'var(--s4)')}
    ${kpi('Allowance in the ledger', compact(d.current_allowance), `<span>${esc(d.allowance_account ? `${d.allowance_account.code} ${d.allowance_account.name}` : 'no allowance account')}</span>`, 'var(--s2)')}
    ${kpi('Adjustment to book', `<span class="${d.adjustment ? '' : 'dim'}">${compact(d.adjustment)}</span>`, `<span>${d.adjustment > 0 ? 'Dr loss on write-down / Cr allowance' : d.adjustment < 0 ? 'reversal: Dr allowance / Cr loss' : 'nothing to book'}</span>`, 'var(--s3)')}
  </div>
  <div class="card" style="margin-bottom:16px"><div class="table-wrap"><table class="t" id="nt"><thead><tr><th>Item</th><th class="num">On hand</th><th class="num">Avg cost (Rp)</th><th class="num">Cost</th><th class="num">Est. selling price (Rp)</th><th>Basis</th><th class="num">NRV / unit (Rp)</th><th class="num">NRV</th><th class="num">Write-down</th><th>Last issue</th></tr></thead>
  <tbody>${d.items.map((x) => `<tr data-id="${x.item_id}" class="${x.writedown || x.slow_moving ? 'flag' : 'plain'}"><td style="min-width:240px"><a href="#/inventory/${x.item_id}"><span class="mono">${esc(x.code)}</span></a> <span class="small dim">${esc(x.name)}</span>${x.slow_moving ? ' <span class="badge b-submitted" title="No issue in the last 180 days">Slow-moving</span>' : ''}</td>
    <td class="num">${qtyFmt(x.qty)}</td><td class="num">${rp(x.avg_cost)}</td><td class="num" data-v="${x.cost}">${money(x.cost)}</td>
    <td class="num">${can.write() ? `<input class="ov num" style="width:120px" placeholder="${x.est_price !== null ? rp(x.est_price) : ''}" value="${overrides[x.item_id] ?? ''}" title="Override with the reviewer's estimate">` : (x.est_price !== null ? rp(x.est_price) : '–')}</td>
    <td class="small nw" title="${esc(x.basis)}">${esc(BASIS[x.basis] || x.basis)}</td><td class="num ${x.nrv_unit !== null && x.nrv_unit < x.avg_cost ? 'neg' : ''}">${x.nrv_unit !== null ? rp(x.nrv_unit) : '–'}</td>
    <td class="num" data-v="${x.nrv ?? 0}">${x.nrv !== null ? money(x.nrv) : '–'}</td><td class="num ${x.writedown ? 'neg' : ''}" data-v="${x.writedown}">${x.writedown ? money(x.writedown) : '–'}</td>
    <td class="nw small">${x.last_out ? fmtDate(x.last_out) : 'never'}</td></tr>`).join('')}</tbody>
  <tfoot><tr><td colspan="3">Total</td><td class="num" data-v="${d.cost}">${money(d.cost)}</td><td colspan="4"></td><td class="num" data-v="${d.target_allowance}">${money(d.target_allowance)}</td><td></td></tr></tfoot></table></div>
  <p class="small dim" style="margin:10px 2px 0">Estimated selling price: the reviewer's estimate if entered, else the average selling price of the last 90 days, else the list price. Items without a selling price (internal-use spare parts) stay at cost.
  The allowance is a temporary fiscal difference: the loss is deductible only when the goods are sold or destroyed (UU PPh), so it creates a deferred tax asset.</p></div>
  <div class="card"><div class="card-head"><h3>Review history</h3><span class="sub">Adjustments booked from this page</span></div>
  <table class="t"><thead><tr><th>As at</th><th>Journal</th><th>Status</th><th class="num">Allowance after review</th></tr></thead>
  <tbody>${d.history.map((h) => `<tr><td class="nw">${fmtDate(h.as_of)}</td><td class="nw"><a href="#/journals/${h.journal_id}">${esc(h.number)}</a></td><td><span class="badge b-${String(h.status).toLowerCase()}">${esc(h.status)}</span></td><td class="num" data-v="${h.target}">${money(h.target)}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">No review booked yet.</td></tr>'}</tbody></table></div>`;
  bindTabs(view);
  $('#pdf', view).onclick = printView;
  const read = () => {
    const ov = {};
    view.querySelectorAll('#nt tr[data-id]').forEach((tr) => { const v = tr.querySelector('.ov')?.value.trim(); if (v) ov[tr.dataset.id] = parseNum(v); });
    return ov;
  };
  const pctVal = () => { const v = $('#f-pct', view).value.trim(); return v === '' ? null : parseNum(v); };
  $('#apply', view).onclick = () => { setQs({ tab: 'nrv', as_of: $('#f-asof', view).value }); nrv(view, read(), pctVal()); };
  $('#only', view).onchange = (e) => view.querySelectorAll('#nt tr.plain').forEach((tr) => { tr.hidden = e.target.checked; });
  const bk = $('#book', view);
  if (bk) bk.onclick = async () => {
    try {
      const r = await capi('/nrv-review/book', { method: 'POST', body: { as_of: asOf, overrides: read(), cost_to_sell_pct: pctVal() } });
      toast(`Adjustment ${money(r.adjustment)} submitted for approval`, 'ok');
      nrv(view, read(), pctVal());
    } catch (err) { toast(err.message, 'err'); }
  };
  $('#xls', view).onclick = () => exportXlsx(`nrv-review-${asOf}`, [{
    name: 'NRV review', title: `Review nilai realisasi neto persediaan per ${asOf}`, subtitle: `Biaya penjualan ${d.cost_to_sell_pct}%`,
    columns: [{ label: 'Code' }, { label: 'Item', width: 36 }, { label: 'On hand' }, { label: 'Avg cost (Rp)', type: 'money' }, { label: 'Cost', type: 'money' },
      { label: 'Est. price (Rp)', type: 'money' }, { label: 'Basis', width: 30 }, { label: 'NRV / unit (Rp)', type: 'money' }, { label: 'NRV', type: 'money' }, { label: 'Write-down', type: 'money' }, { label: 'Slow-moving' }],
    rows: d.items.map((x) => [x.code, x.name, x.qty, x.avg_cost, x.cost, x.est_price ?? '', x.basis, x.nrv_unit ?? '', x.nrv ?? '', x.writedown, x.slow_moving ? 'Yes' : '']),
  }]);
  if (flagged.length === 0) $('#only', view).disabled = true;
}

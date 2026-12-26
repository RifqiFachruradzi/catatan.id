// Core utilities: API client, app state, formatting, DOM helpers, modal/toast, export.

export const state = {
  user: null, companies: [], cid: null, lookups: null, today: null,
  unit: Number(localStorage.getItem('unit') || 1),
  journalTypes: {}, categories: [],
};

// ------------------------------------------------------------------ API
export class ApiError extends Error {
  constructor(status, message, details) { super(message); this.status = status; this.details = details; }
}

export async function api(path, { method = 'GET', body, raw = false } = {}) {
  const opts = { method, headers: { 'X-Requested-With': 'catatan' }, credentials: 'same-origin' };
  if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  const res = await fetch(path, opts);
  if (raw && res.ok) return res;
  let data = null;
  try { data = await res.json(); } catch { data = {}; }
  if (!res.ok) {
    if (res.status === 401 && !path.endsWith('/login')) { window.dispatchEvent(new CustomEvent('auth:lost')); }
    throw new ApiError(res.status, data.error || res.statusText, data.details);
  }
  return data;
}
export const capi = (path, opts) => api(`/api/c/${state.cid}${path}`, opts);

export async function download(path, { method = 'GET', body, filename } = {}) {
  const res = await api(path, { method, body, raw: true });
  const blob = await res.blob();
  const cd = res.headers.get('Content-Disposition') || '';
  const m = cd.match(/filename="([^"]+)"/);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename || (m ? m[1] : 'download');
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}

// ---------------------------------------------------------------- roles
export const can = {
  write: () => ['admin', 'accountant'].includes(state.user?.role),
  approve: () => ['admin', 'approver'].includes(state.user?.role),
  admin: () => state.user?.role === 'admin',
  config: () => ['admin', 'approver'].includes(state.user?.role),
};

// ----------------------------------------------------------- formatting
const nf0 = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nf1 = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** money from minor units (sen). Uses the global display unit. Negatives in parentheses. */
export function money(minor, { unit = state.unit, dash = true, decimals } = {}) {
  if (minor === null || minor === undefined || Number.isNaN(minor)) return '';
  const v = minor / 100 / unit;
  if (dash && Math.abs(v) < (unit === 1 ? 0.005 : 0.5)) return '–';
  const f = decimals === 2 ? nf2 : nf0;  // statements present whole rupiah; ledgers use money2()
  const s = f.format(Math.abs(v));
  return v < 0 ? `(${s})` : s;
}
export const money2 = (minor) => money(minor, { unit: 1, decimals: 2, dash: false });
/** compact rupiah: Rp 12,3 M (miliar) / Rp 450 jt */
export function compact(minor) {
  const v = minor / 100, a = Math.abs(v), sign = v < 0 ? '−' : '';
  if (a >= 1e12) return `${sign}Rp ${nf1.format(a / 1e12)} T`;
  if (a >= 1e9) return `${sign}Rp ${nf1.format(a / 1e9)} M`;
  if (a >= 1e6) return `${sign}Rp ${nf0.format(a / 1e6)} jt`;
  return `${sign}Rp ${nf0.format(a)}`;
}
export function axisFmt(minor) {
  const v = minor / 100, a = Math.abs(v), s = v < 0 ? '−' : '';
  if (a >= 1e12) return `${s}${nf1.format(a / 1e12)}T`;
  if (a >= 1e9) return `${s}${nf1.format(a / 1e9)}M`;
  if (a >= 1e6) return `${s}${nf0.format(a / 1e6)}jt`;
  return `${s}${nf0.format(a)}`;
}
export const pct = (v, d = 1) => v === null || v === undefined || !isFinite(v) ? '–' : `${new Intl.NumberFormat('id-ID', { minimumFractionDigits: d, maximumFractionDigits: d }).format(v)}%`;
export const ratioFmt = (v, unit) => v === null || v === undefined ? '–' : unit === '%' ? pct(v) : `${nf2.format(v)}×`;
export function change(cur, prev) {
  if (!prev) return null;
  return (cur - prev) / Math.abs(prev) * 100;
}
export function deltaHtml(cur, prev, { invert = false } = {}) {
  const c = change(cur, prev);
  if (c === null) return '<span class="dim">n/a</span>';
  const good = invert ? c < 0 : c >= 0;
  return `<span class="delta ${good ? 'up' : 'down'}">${c >= 0 ? '▲' : '▼'} ${pct(Math.abs(c))}</span>`;
}
export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
export const MONTHS_LONG = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'];
export function fmtDate(s) {
  if (!s) return '';
  const [y, m, d] = s.slice(0, 10).split('-');
  return `${d} ${MONTHS[+m - 1]} ${y}`;
}
export const fmtDateTime = (s) => s ? `${fmtDate(s)} ${s.slice(11, 16)}` : '';
export const unitLabel = () => ({ 1: 'Rupiah', 1000: 'Ribuan Rupiah', 1000000: 'Jutaan Rupiah' })[state.unit];
export const monthEnd = (y, m) => new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
export const todayStr = () => state.today || new Date().toISOString().slice(0, 10);

// ------------------------------------------------------------------ DOM
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ESC[c]);
export function h(html) {
  const t = document.createElement('template');
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
}
// Delegated listeners are scoped per root element; reset(root) drops them before a re-render.
const scopes = new WeakMap();
export function reset(root) {
  scopes.get(root)?.abort();
  scopes.set(root, new AbortController());
}
export function on(root, event, selector, fn) {
  if (!scopes.has(root)) scopes.set(root, new AbortController());
  root.addEventListener(event, (e) => {
    const el = e.target.closest(selector);
    if (el && root.contains(el)) fn(e, el);
  }, { signal: scopes.get(root).signal });
}
export const statusBadge = (s) => `<span class="badge b-${String(s).toLowerCase()}">${esc(s)}</span>`;
export const ratioStatus = (s) => {
  const label = { green: 'Healthy', yellow: 'Attention', red: 'Critical', na: 'N/A' }[s] || s;
  const icon = { green: '✓', yellow: '!', red: '✕', na: '·' }[s];
  return `<span class="status st-${s}"><span class="dot"></span>${icon} ${label}</span>`;
};
export const checkBadge = (ok, okText = 'Balanced', badText = 'Not balanced') =>
  `<span class="check ${ok ? 'ok' : 'bad'}">${ok ? '✓' : '✕'} ${ok ? okText : badText}</span>`;

export function options(list, value, { valueKey = 'id', label = (x) => x.name, empty } = {}) {
  let out = empty !== undefined ? `<option value="">${esc(empty)}</option>` : '';
  for (const x of list) {
    const v = typeof x === 'object' ? x[valueKey] : x;
    out += `<option value="${esc(v)}" ${String(v) === String(value ?? '') ? 'selected' : ''}>${esc(typeof x === 'object' ? label(x) : x)}</option>`;
  }
  return out;
}
export function formData(form) {
  const o = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === 'checkbox') o[el.name] = el.checked;
    else o[el.name] = el.value;
  }
  return o;
}

// ------------------------------------------------------------ toast/modal
export function toast(msg, kind = 'info') {
  const el = h(`<div class="toast ${kind}">${esc(msg)}</div>`);
  $('#toast-root').appendChild(el);
  setTimeout(() => el.remove(), kind === 'err' ? 6500 : 3500);
}
export function errToast(e) { toast(e.message || String(e), 'err'); }

export function modal({ title, body, foot = '', wide = false, onOpen }) {
  const root = $('#modal-root');
  const el = h(`<div class="modal-back"><div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true">
    <div class="modal-head"><h2>${esc(title)}</h2><button class="icon-btn" data-close aria-label="Close">✕</button></div>
    <div class="modal-body">${body}</div>${foot ? `<div class="modal-foot">${foot}</div>` : ''}</div></div>`);
  const close = () => { el.remove(); document.removeEventListener('keydown', onKey); };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  document.addEventListener('keydown', onKey);
  el.addEventListener('mousedown', (e) => { if (e.target === el) close(); });
  on(el, 'click', '[data-close]', close);
  root.appendChild(el);
  onOpen && onOpen(el, close);
  const f = el.querySelector('input:not([type=hidden]), select, textarea');
  f && f.focus();
  return { el, close };
}
export function confirmDialog(title, message, { okText = 'Confirm', danger = false, input } = {}) {
  return new Promise((resolve) => {
    const m = modal({
      title, body: `<p>${esc(message)}</p>${input ? `<label>${esc(input)}<textarea id="cd-input" style="min-height:70px"></textarea></label>` : ''}`,
      foot: `<button class="btn" data-close>Cancel</button><button class="btn ${danger ? 'btn-danger' : 'btn-gold'}" id="cd-ok">${esc(okText)}</button>`,
      onOpen: (el, close) => {
        el.querySelector('#cd-ok').onclick = () => {
          const v = input ? el.querySelector('#cd-input').value.trim() : true;
          if (input && !v) { el.querySelector('#cd-input').focus(); return; }
          close(); resolve(v);
        };
        el.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', () => resolve(null)));
      },
    });
    return m;
  });
}

// --------------------------------------------------------------- export
/** Export a list of sheet specs to xlsx via the server. Money values must be minor units and are converted. */
export async function exportXlsx(filename, sheets) {
  const conv = sheets.map((s) => ({
    ...s,
    rows: s.rows.map((r) => {
      const cells = (r.cells || r).map((v, i) => (s.columns[i]?.type === 'money' && typeof v === 'number') ? Math.round(v) / 100 : v);
      return r.cells ? { ...r, cells } : cells;
    }),
  }));
  await download('/api/export/xlsx', { method: 'POST', body: { filename, sheets: conv, company_id: state.cid } });
  toast('Excel file generated', 'ok');
}
export async function exportDocx(filename, doc) {
  await download('/api/export/docx', { method: 'POST', body: { filename, doc, company_id: state.cid } });
  toast('Word document generated', 'ok');
}
export function printView() { window.print(); }
export function companyName() { return state.companies.find((c) => c.id === state.cid)?.name || ''; }
export function printHead(title, subtitle) {
  return `<div class="print-head"><h1>${esc(companyName())}</h1><div><b>${esc(title)}</b> — ${esc(subtitle || '')} (dalam ${esc(unitLabel())})</div></div>`;
}

/** Turn a rendered <table class="t"> into an xlsx sheet spec (uses data-v raw minor values when present). */
export function tableToSheet(table, name, title, subtitle) {
  const heads = [...table.querySelectorAll('thead th')].filter((th) => !th.classList.contains('no-export'));
  const idx = [...table.querySelectorAll('thead th')].map((th, i) => th.classList.contains('no-export') ? -1 : i).filter((i) => i >= 0);
  const columns = heads.map((th) => ({ label: th.textContent.trim(), type: th.classList.contains('num') ? 'money' : 'text', width: th.classList.contains('num') ? 18 : (th.dataset.w ? +th.dataset.w : 16) }));
  const rows = [];
  for (const tr of table.querySelectorAll('tbody tr, tfoot tr')) {
    if (tr.classList.contains('no-export') || tr.offsetParent === null && tr.style.display === 'none') continue;
    const tds = [...tr.children];
    const cells = idx.map((i, k) => {
      const td = tds[i];
      if (!td) return '';
      if (columns[k].type === 'money') {
        if (td.dataset.v !== undefined && td.dataset.v !== '') return Number(td.dataset.v);
        if (td.dataset.pct !== undefined) return td.textContent.trim();
        return td.textContent.trim();
      }
      return td.textContent.trim();
    });
    const style = tr.classList.contains('section') ? 'section' : tr.classList.contains('total') || tr.classList.contains('grand') ? 'total' : tr.classList.contains('subtotal') ? 'subtotal' : '';
    rows.push({ cells, style });
  }
  return { name, title, subtitle, columns, rows };
}

// --------------------------------------------------------- small widgets
export function pager(total, page, size, onGo) {
  const pages = Math.max(1, Math.ceil(total / size));
  const el = h(`<div class="pager"><span>${nf0.format(total)} records</span>
    <button class="btn btn-sm" data-p="${page - 1}" ${page <= 1 ? 'disabled' : ''}>‹ Prev</button>
    <span>Page ${page} / ${pages}</span>
    <button class="btn btn-sm" data-p="${page + 1}" ${page >= pages ? 'disabled' : ''}>Next ›</button></div>`);
  on(el, 'click', '[data-p]', (e, b) => onGo(+b.dataset.p));
  return el;
}

/** Client-side sortable/paginated table. columns: [{key,label,num,money,render,sort}] */
export function dataTable(container, { columns, rows, pageSize = 50, rowClass, onRow, emptyText = 'No data', footer }) {
  let sortKey = null, dir = 1, page = 1;
  function draw() {
    let data = rows.slice();
    if (sortKey) {
      const col = columns.find((c) => c.key === sortKey);
      const get = col.sort || ((r) => r[sortKey]);
      data.sort((a, b) => { const x = get(a), y = get(b); return (x > y ? 1 : x < y ? -1 : 0) * dir; });
    }
    const total = data.length;
    const view = pageSize ? data.slice((page - 1) * pageSize, page * pageSize) : data;
    container.innerHTML = '';
    const wrap = h(`<div class="table-wrap"><table class="t"><thead><tr>${columns.map((c) =>
      `<th class="${c.num || c.money ? 'num' : ''} ${c.nosort ? '' : 'sortable'}" data-k="${c.key}">${esc(c.label)}${sortKey === c.key ? `<span class="arrow">${dir > 0 ? '▲' : '▼'}</span>` : ''}</th>`).join('')}</tr></thead>
      <tbody>${view.length ? view.map((r, i) => `<tr class="${rowClass ? rowClass(r) : ''} ${onRow ? 'clickable' : ''}" data-i="${(page - 1) * (pageSize || 0) + i}">${columns.map((c) => {
        const v = c.render ? c.render(r) : c.money ? money(r[c.key]) : esc(r[c.key]);
        return `<td class="${c.num || c.money ? 'num' : ''} ${c.cls || ''}" ${c.money ? `data-v="${r[c.key] ?? ''}"` : ''}>${v ?? ''}</td>`;
      }).join('')}</tr>`).join('') : `<tr><td colspan="${columns.length}" class="empty">${esc(emptyText)}</td></tr>`}</tbody>
      ${footer ? `<tfoot>${footer}</tfoot>` : ''}</table></div>`);
    container.appendChild(wrap);
    on(wrap, 'click', 'th.sortable', (e, th) => { const k = th.dataset.k; if (sortKey === k) dir = -dir; else { sortKey = k; dir = 1; } draw(); });
    if (onRow) on(wrap, 'click', 'tbody tr[data-i]', (e, tr) => { if (e.target.closest('a,button,input')) return; const sorted = sortKey ? data : rows; onRow(sorted[+tr.dataset.i]); });
    if (pageSize && total > pageSize) container.appendChild(pager(total, page, pageSize, (p) => { page = p; draw(); }));
  }
  draw();
  return { redraw: (newRows) => { if (newRows) rows = newRows; page = 1; draw(); } };
}

export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1]);
    r.onerror = reject;
    r.readAsDataURL(file);
  });
}

export function setCrumbs(...parts) {
  $('#crumbs').innerHTML = parts.map((p, i) => i === parts.length - 1 ? `<b>${esc(p)}</b>` : esc(p)).join(' <span class="dim">/</span> ');
}

export function qs() {
  const i = location.hash.indexOf('?');
  return new URLSearchParams(i >= 0 ? location.hash.slice(i + 1).split('#')[0] : '');
}
export function go(hash) { location.hash = hash; }
export function setQs(params) {
  const base = location.hash.split('?')[0];
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined));
  history.replaceState(null, '', `${base}${q.toString() ? '?' + q : ''}`);
}
/** Parse a number typed by the user: 1.234.567,89 (id-ID), 1234567.89 or 1234567,5. */
export function parseNum(v) {
  let s = String(v ?? '').trim().replace(/\s/g, '');
  if (!s) return 0;
  if (/^-?\d{1,3}(\.\d{3})+(,\d+)?$/.test(s)) s = s.replace(/\./g, '').replace(',', '.');
  else if (/^-?\d+,\d+$/.test(s)) s = s.replace(',', '.');
  else s = s.replace(/,/g, '');
  const n = Number(s);
  return Number.isFinite(n) ? n : 0;
}
export function accountsPostable() { return (state.lookups?.accounts || []).filter((a) => !a.is_header && a.is_active); }
export function accountLabel(a) { return `${a.code} · ${a.name}`; }
export function accountByCode(code) { return state.lookups.accounts.find((a) => a.code === code); }

/**
 * Let the user resize the columns of a table by dragging the right edge of a header cell.
 * Widths are remembered per table (localStorage key `colw:<key>`); double-click an edge to reset all widths.
 */
export function resizableColumns(table, key) {
  if (!table) return;
  const ths = [...table.querySelectorAll('thead tr:first-child > th')];
  if (!ths.length) return;
  const store = `colw:${key}`;
  let cols = table.querySelector('colgroup.cr-cols');
  const apply = (widths) => {
    if (!cols) { cols = document.createElement('colgroup'); cols.className = 'cr-cols'; table.prepend(cols); }
    cols.innerHTML = widths.map((w) => `<col style="width:${w}px">`).join('');
    table.style.tableLayout = 'fixed';
    table.style.width = `${widths.reduce((a, b) => a + b, 0)}px`;
    table.classList.add('cr-fixed');
  };
  const current = () => ths.map((th) => Math.round(th.getBoundingClientRect().width));
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(store) || 'null'); } catch { saved = null; }
  if (Array.isArray(saved) && saved.length === ths.length) apply(saved);
  ths.forEach((th, i) => {
    const grip = document.createElement('span');
    grip.className = 'col-grip';
    grip.title = 'Geser untuk mengatur lebar kolom · klik dua kali untuk ukuran semula';
    th.appendChild(grip);
    grip.addEventListener('click', (e) => e.stopPropagation());   // do not trigger sorting / row clicks
    grip.addEventListener('dblclick', (e) => {
      e.stopPropagation();
      localStorage.removeItem(store);
      if (cols) { cols.remove(); cols = null; }
      table.style.tableLayout = ''; table.style.width = '';
      table.classList.remove('cr-fixed');
    });
    grip.addEventListener('pointerdown', (e) => {
      e.preventDefault(); e.stopPropagation();
      const widths = current();
      apply(widths);
      const startX = e.clientX, start = widths[i];
      grip.setPointerCapture(e.pointerId);
      document.body.classList.add('col-resizing');
      const move = (ev) => {
        widths[i] = Math.max(40, Math.round(start + ev.clientX - startX));
        apply(widths);
      };
      const up = () => {
        grip.removeEventListener('pointermove', move);
        grip.removeEventListener('pointerup', up);
        grip.removeEventListener('pointercancel', up);
        document.body.classList.remove('col-resizing');
        localStorage.setItem(store, JSON.stringify(widths));
      };
      grip.addEventListener('pointermove', move);
      grip.addEventListener('pointerup', up);
      grip.addEventListener('pointercancel', up);
    });
  });
}

// Left-right scrolling for a wide table: a scroll bar above the table (kept in step with the table's own one at the
// bottom) with ◀ ▶ buttons, and click-and-drag on the table to slide it sideways. Hidden while the table fits.
export function hScroll(wrap) {
  if (!wrap || wrap.dataset.hs) return;
  wrap.dataset.hs = '1';
  const bar = document.createElement('div');
  bar.className = 'hbar no-print';
  bar.innerHTML = `<button type="button" class="btn btn-sm hbar-btn" data-d="-1" title="Geser ke kiri" aria-label="Geser ke kiri">◀</button>
    <div class="hbar-track" title="Geser kiri – kanan"><div class="hbar-fill"></div></div>
    <button type="button" class="btn btn-sm hbar-btn" data-d="1" title="Geser ke kanan" aria-label="Geser ke kanan">▶</button>`;
  wrap.before(bar);
  const track = bar.querySelector('.hbar-track'), fill = bar.querySelector('.hbar-fill');
  let lock = false;
  const sync = (from, to) => {
    if (lock || Math.abs(to.scrollLeft - from.scrollLeft) < 1) return;
    lock = true; to.scrollLeft = from.scrollLeft; requestAnimationFrame(() => { lock = false; });
  };
  track.addEventListener('scroll', () => sync(track, wrap));
  wrap.addEventListener('scroll', () => sync(wrap, track));
  const size = () => {
    const over = wrap.scrollWidth > wrap.clientWidth + 1;
    bar.hidden = !over;
    wrap.classList.toggle('hs-pan', over);
    fill.style.width = `${wrap.scrollWidth}px`;
    track.style.width = '';
    track.scrollLeft = wrap.scrollLeft;
  };
  bar.querySelectorAll('.hbar-btn').forEach((b) => {
    b.onclick = () => wrap.scrollBy({ left: +b.dataset.d * Math.max(200, wrap.clientWidth * 0.6) });
  });
  // drag to slide: a short click still works as a click (opens the row); a drag does not
  let drag = null, moved = false;
  wrap.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || e.target.closest('input, select, textarea, button, a, .col-grip, label') || !wrap.classList.contains('hs-pan')) return;
    drag = { x: e.clientX, left: wrap.scrollLeft, id: e.pointerId };
    moved = false;
  });
  wrap.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const dx = e.clientX - drag.x;
    if (!moved && Math.abs(dx) < 6) return;
    if (!moved) { moved = true; wrap.setPointerCapture(e.pointerId); wrap.classList.add('hs-dragging'); }
    wrap.scrollLeft = drag.left - dx;
  });
  const end = () => { drag = null; wrap.classList.remove('hs-dragging'); };
  wrap.addEventListener('pointerup', end);
  wrap.addEventListener('pointercancel', end);
  wrap.addEventListener('click', (e) => { if (moved) { e.stopPropagation(); e.preventDefault(); moved = false; } }, true);
  const ro = new ResizeObserver(size);
  ro.observe(wrap);
  const t = wrap.querySelector('table');
  if (t) ro.observe(t);
  size();
}

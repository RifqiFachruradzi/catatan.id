import { reset, state, api, $, esc, h, on, errToast, setCrumbs, toast } from './core.js';
import * as dashboard from './views/dashboard.js';
import * as master from './views/master.js';
import * as coa from './views/coa.js';
import * as trialBalance from './views/opening.js';   // Trial Balance + opening balances
import * as journals from './views/journals.js';
import * as ledger from './views/ledger.js';
import * as statements from './views/statements.js';
import * as calk from './views/calk.js';
import * as analysis from './views/analysis.js';
import * as budget from './views/budget.js';
import * as tax from './views/tax.js';
import * as consolidation from './views/consolidation.js';
import * as reportsView from './views/reports.js';
import * as settings from './views/settings.js';
import * as arap from './views/arap.js';
import * as adjust from './views/adjust.js';
import * as assetsView from './views/assets.js';
import * as inventoryView from './views/inventory.js';
import * as purchasingView from './views/purchasing.js';
import * as psakView from './views/psak.js';

const NAV = [
  { group: 'Overview' },
  { path: 'dashboard', label: 'Dashboard', ico: '◧', view: dashboard },
  { group: 'Setup' },
  { path: 'master', label: 'Master Data Perusahaan', ico: '▤', view: master },
  { path: 'coa', label: 'Chart of Accounts', ico: '☰', view: coa },
  { group: 'Accounting' },
  { path: 'journals', label: 'Transactions', ico: '⇄', view: journals, badge: true },
  { path: 'ledger', label: 'General Ledger', ico: '▦', view: ledger, sub: 'gl' },
  { path: 'tb', label: 'Trial Balance', ico: '⚖', view: trialBalance },
  { path: 'ar', label: 'Account Receivable', ico: '⇲', view: { render: arap.renderAR } },
  { path: 'ap', label: 'Account Payable', ico: '⇱', view: { render: arap.renderAP } },
  { path: 'purchasing', label: 'Purchasing', ico: '⊞', view: purchasingView },
  { path: 'inventory', label: 'Inventory', ico: '▧', view: inventoryView },
  { path: 'assets', label: 'Fixed Assets', ico: '▣', view: assetsView },
  { path: 'ecl', label: 'PSAK 71 · Piutang Usaha', ico: '◌', view: { render: psakView.renderECL } },
  { path: 'leases', label: 'PSAK 73 · Sewa', ico: '⌂', view: { render: psakView.renderLeases } },
  { path: 'investments', label: 'Investasi Anak / Asosiasi', ico: '◈', view: { render: psakView.renderInvestments } },
  { group: 'Adjustment & Eliminasi' },
  { path: 'adjustment', label: 'Adjustment', ico: '±', view: { render: adjust.renderAdjustment } },
  { path: 'elimination', label: 'Eliminasi', ico: '⊖', view: { render: adjust.renderElimination } },
  { group: 'Reporting' },
  { path: 'fs', label: 'Financial Statements', ico: '▥', view: statements },
  { path: 'calk', label: 'Notes to FS (CaLK)', ico: '✎', view: calk },
  { path: 'analysis', label: 'Financial Analysis', ico: '◔', view: analysis },
  { path: 'budget', label: 'Budget & Forecast', ico: '◎', view: budget },
  { path: 'tax', label: 'Tax Management', ico: '％', view: tax },
  { path: 'consolidation', label: 'Consolidation', ico: '⧉', view: consolidation },
  { path: 'reports', label: 'Reports', ico: '⎙', view: reportsView },
  { group: 'System' },
  { path: 'settings', label: 'Settings', ico: '⚙', view: settings },
];

function renderNav(pending = 0) {
  $('#nav').innerHTML = NAV.map((n) => n.group
    ? `<div class="nav-group">${esc(n.group)}</div>`
    : `<a class="nav-item" href="#/${n.path}" data-path="${n.path}"><span class="ico">${n.ico}</span>${esc(n.label)}${n.badge && pending ? `<span class="badge b-count" title="Awaiting approval">${pending}</span>` : ''}</a>`).join('');
  highlightNav();
}
function highlightNav() {
  const p = location.hash.replace(/^#\//, '').split(/[/?]/)[0] || 'dashboard';
  document.querySelectorAll('.nav-item').forEach((a) => a.classList.toggle('active', a.dataset.path === p));
}

export async function refreshPending() {
  try {
    const r = await api(`/api/c/${state.cid}/journals?status=SUBMITTED&size=5`);
    renderNav(r.total);
  } catch { /* ignore */ }
}

let routeToken = 0;
async function route() {
  if (!state.user) return;
  const hash = location.hash.replace(/^#\//, '') || 'dashboard';
  const [pathPart] = hash.split('?');
  const parts = pathPart.split('/');
  if (parts[0] === 'opening') { location.replace('#/tb'); return; }   // Opening Balances merged into Trial Balance
  if (parts[0] === 'arap') {   // Receivables & Payables split into Account Receivable / Account Payable
    const q = new URLSearchParams(location.hash.split('?')[1] || '');
    const p = (state.lookups?.partners || []).find((x) => String(x.id) === q.get('partner'));
    const ap = q.get('tab') === 'ap' || (q.get('tab') === 'statement' && p?.kind === 'SUPPLIER');
    if (q.get('tab') === 'ar' || q.get('tab') === 'ap') q.delete('tab');
    location.replace(`#/${ap ? 'ap' : 'ar'}${q.toString() ? `?${q}` : ''}`);
    return;
  }
  const item = NAV.find((n) => n.path === parts[0]) || NAV[1];
  highlightNav();
  $('#sidebar').classList.remove('open');
  const view = $('#view');
  reset(view);
  const token = ++routeToken;
  view.innerHTML = '<div class="empty">Loading…</div>';
  setCrumbs(state.companies.find((c) => c.id === state.cid)?.code || '', item.label);
  try {
    await item.view.render(view, { parts: parts.slice(1), sub: item.sub, isCurrent: () => token === routeToken });
  } catch (e) {
    if (token !== routeToken) return;
    view.innerHTML = `<div class="alert err">⚠ ${esc(e.message || e)}</div>`;
    console.error(e);
  }
  if (token === routeToken) view.focus({ preventScroll: true });
}

async function loadCompany() {
  state.lookups = await api(`/api/c/${state.cid}/lookups`);
}

async function boot() {
  try {
    const me = await api('/api/me');
    state.user = me.user; state.companies = me.companies; state.today = me.today;
    state.journalTypes = me.journal_types; state.categories = me.categories;
  } catch {
    showLogin();
    return;
  }
  const saved = Number(localStorage.getItem('cid'));
  state.cid = state.companies.some((c) => c.id === saved) ? saved : state.companies[0]?.id;
  await loadCompany();
  $('#login').classList.add('hidden');
  $('#app').classList.remove('hidden');
  $('#company-select').innerHTML = state.companies.map((c) => `<option value="${c.id}" ${c.id === state.cid ? 'selected' : ''}>${c.company_code ? `${esc(c.company_code)} · ` : ''}${esc(c.name)}</option>`).join('');
  $('#unit-select').value = String(state.unit);
  $('#user-chip').innerHTML = `<span>${esc(state.user.full_name)}</span><small>${esc(state.user.role)}</small>`;
  $('#sidebar-foot').innerHTML = `Double-entry · Single source of truth<br>SAK Indonesia · PSAK · UU HPP`;
  renderNav();
  refreshPending();
  route();
}

async function applyDevMode() {
  try {
    const cfg = await api('/api/config');
    const dev = !!cfg.dev_mode;
    $('#login-form [name=password]').required = !dev;
    $('#login-dev').hidden = !dev;
  } catch { /* keep password required */ }
}

function showLogin() {
  state.user = null;
  applyDevMode();
  $('#app').classList.add('hidden');
  $('#login').classList.remove('hidden');
  $('#login-form [name=username]').focus();
}

$('#login-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const f = e.target;
  $('#login-error').textContent = '';
  try {
    await api('/api/login', { method: 'POST', body: { username: f.username.value, password: f.password.value } });
    f.password.value = '';
    await boot();
  } catch (err) { $('#login-error').textContent = err.message; }
});
$('#logout-btn').addEventListener('click', async () => {
  try { await api('/api/logout', { method: 'POST', body: {} }); } catch { /* ignore */ }
  showLogin();
});
$('#company-select').addEventListener('change', async (e) => {
  state.cid = Number(e.target.value);
  localStorage.setItem('cid', state.cid);
  try { await loadCompany(); refreshPending(); route(); } catch (err) { errToast(err); }
});
$('#unit-select').addEventListener('change', (e) => {
  state.unit = Number(e.target.value);
  localStorage.setItem('unit', state.unit);
  toast(`Amounts shown in ${e.target.selectedOptions[0].text}`);
  route();
});
$('#menu-btn').addEventListener('click', () => $('#sidebar').classList.toggle('open'));
window.addEventListener('hashchange', route);
window.addEventListener('auth:lost', () => { if (state.user) { toast('Session expired — please sign in again', 'err'); showLogin(); } });
window.addEventListener('app:pending', refreshPending);

boot();

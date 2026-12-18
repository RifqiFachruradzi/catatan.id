import { reset, state, capi, esc, $, on, can, modal, formData, toast, errToast, options, go, exportXlsx, printHead, printView, confirmDialog, resizableColumns } from '../core.js';

const CAT_LABEL = { ASSET: 'Assets', LIABILITY: 'Liabilities', EQUITY: 'Equity', REVENUE: 'Revenue', COGS: 'Cost of Goods Sold',
  OPEX: 'Operating Expenses', OTHER_INCOME: 'Other Income', OTHER_EXPENSE: 'Other Expenses', TAX_EXPENSE: 'Income Tax Expense' };
const CF = { CASH: 'Cash & equivalents', OPERATING: 'Operating (working capital)', NONCASH: 'Non-cash adjustment', INVESTING: 'Investing', FINANCING: 'Financing', NONE: '— (P&L / header)' };
const FISCAL = { DEDUCTIBLE: 'Deductible / taxable', NON_DEDUCTIBLE: 'Non-deductible (positive correction)', FINAL_TAXED: 'Subject to final tax (negative correction)', NON_TAXABLE: 'Non-taxable income', TEMPORARY: 'Temporary difference (deferred tax)' };
const TYPES = ['GENERAL', 'CASH', 'BANK', 'CASH_EQUIVALENT', 'AR', 'ALLOWANCE', 'IC_RECEIVABLE', 'INVENTORY', 'VAT_IN', 'PREPAID_TAX', 'PREPAID', 'FIXED_ASSET',
  'ACCUM_DEPRECIATION', 'INVESTMENT_SUBSIDIARY', 'DEFERRED_TAX', 'AP', 'IC_PAYABLE', 'VAT_OUT', 'TAX_PAYABLE', 'WHT_PPH21', 'WHT_PPH23', 'WHT_PPH4_2',
  'INCOME_TAX_PAYABLE', 'ACCRUED', 'DIVIDEND_PAYABLE', 'ST_LOAN', 'LT_LOAN', 'EMPLOYEE_BENEFIT', 'SHARE_CAPITAL', 'APIC', 'RETAINED_EARNINGS', 'SALES',
  'SALES_RETURN', 'IC_REVENUE', 'COGS', 'SALARY', 'DEPRECIATION', 'IC_EXPENSE', 'INTEREST_INCOME', 'FX_GAIN', 'INTEREST_EXPENSE', 'FX_LOSS', 'INCOME_TAX', 'GAIN_DISPOSAL', 'LOSS_DISPOSAL'];

let data = null;

export async function render(view) {
  reset(view);
  data = await capi('/accounts');
  const w = can.write();
  view.innerHTML = `
  ${printHead('Chart of Accounts', 'Master data akun')}
  <div class="page-head"><div><h1>Chart of Accounts</h1><div class="sub">Master data akun: hierarki, pemetaan laporan keuangan, arus kas dan fiskal. Saldo awal diisi di menu Opening Balances.</div></div>
    <div class="actions">${w ? '<button class="btn btn-gold" id="add">+ Add</button>' : ''}<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="filters">
    <label style="min-width:240px">Search<input id="q" placeholder="Code or name…"></label>
    <label>Category<select id="cat"><option value="">All categories</option>${Object.entries(CAT_LABEL).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
    <label>Status<select id="act"><option value="">All</option><option value="1">Active</option><option value="0">Inactive</option></select></label>
    <label class="inline" style="margin-bottom:8px"><input type="checkbox" id="hdr" checked> Show header accounts</label>
  </div>
  <div id="tbl"></div>`;
  const draw = () => {
    const q = $('#q', view).value.toLowerCase(), cat = $('#cat', view).value, act = $('#act', view).value, hdr = $('#hdr', view).checked;
    const list = data.accounts.filter((a) => (!q || a.code.toLowerCase().includes(q) || a.name.toLowerCase().includes(q))
      && (!cat || a.category === cat) && (act === '' || String(a.is_active) === act) && (hdr || !a.is_header));
    $('#tbl', view).innerHTML = `<div class="table-wrap tall"><table class="t dense" id="coa-t"><thead><tr>
      <th>Code</th><th data-w="40">Account name</th><th>Category</th><th>Type</th><th>Normal</th><th>Currency</th><th data-w="30">FS mapping</th><th>Cash flow</th><th>Status</th>${w ? '<th class="num no-print sticky-act">Aksi</th>' : ''}</tr></thead><tbody>
      ${list.map((a) => `<tr class="${a.is_header ? 'header-acct' : 'clickable'}" data-id="${a.id}">
        <td class="mono nw">${esc(a.code)}</td>
        <td style="padding-left:${10 + a.level * 16}px" title="${esc(a.name)}">${a.is_header ? '▾ ' : ''}${esc(a.name)}${a.is_related_party ? ' <span class="badge b-open" title="Related party">RP</span>' : ''}</td>
        <td>${esc(CAT_LABEL[a.category])}</td><td class="small dim">${esc(a.account_type)}</td><td>${a.normal_balance === 'D' ? 'Debit' : 'Credit'}</td>
        <td class="small">${a.is_header ? '' : esc(a.currency || 'IDR')}</td>
        <td class="small" title="${esc(a.fs_label || '')}">${esc(a.fs_label || '')}</td><td class="small dim">${a.is_header ? '' : esc(a.cf_line)}</td>
        <td>${a.is_active ? '<span class="badge b-posted">Active</span>' : '<span class="badge b-void">Inactive</span>'}</td>
        ${w ? `<td class="row-actions sticky-act no-print"><button class="btn btn-sm" data-edit="${a.id}" title="Edit ${esc(a.code)}" aria-label="Edit ${esc(a.code)}">✎</button>
          <button class="btn btn-sm btn-danger" data-del="${a.id}" title="Delete ${esc(a.code)}" aria-label="Delete ${esc(a.code)}">🗑</button></td>` : ''}</tr>`).join('')}
      </tbody></table></div><div class="pager">${list.length} accounts · click an account to ${w ? 'edit it' : 'open its ledger'}</div>`;
    resizableColumns($('#coa-t', view), 'coa');
  };
  draw();
  ['q', 'cat', 'act', 'hdr'].forEach((id) => $(`#${id}`, view).addEventListener('input', draw));
  const byId = (id) => data.accounts.find((x) => x.id === +id);
  on(view, 'click', 'tr[data-id]', (e, tr) => {
    if (e.target.closest('[data-del],[data-edit]')) return;
    const a = byId(tr.dataset.id);
    if (w) editAccount(a, view); else if (!a.is_header) go(`#/ledger?account=${encodeURIComponent(a.code)}`);
  });
  on(view, 'click', '[data-edit]', (e, b) => editAccount(byId(b.dataset.edit), view));
  on(view, 'click', '[data-del]', (e, b) => deleteAccount(byId(b.dataset.del), view));
  $('#add', view)?.addEventListener('click', () => editAccount(null, view));
  $('#pdf', view).onclick = printView;
  $('#xls', view).onclick = () => exportXlsx('Chart-of-Accounts', [{
    name: 'COA', title: `Chart of Accounts — ${state.lookups.company.name}`, subtitle: 'Master data akun',
    columns: [{ label: 'Code' }, { label: 'Name', width: 42 }, { label: 'Category', width: 18 }, { label: 'Type', width: 20 }, { label: 'Parent' }, { label: 'Header' }, { label: 'Normal' },
      { label: 'Currency' }, { label: 'FS line', width: 30 }, { label: 'Cash flow' }, { label: 'Fiscal', width: 18 }, { label: 'Active' }],
    rows: data.accounts.map((a) => [a.code, a.name, a.category, a.account_type, a.parent_code || '', a.is_header ? 'Y' : '', a.normal_balance, a.is_header ? '' : a.currency || 'IDR', a.fs_label || '', a.cf_line, a.fiscal_treatment, a.is_active ? 'Y' : 'N']),
  }]);
}

function editAccount(a, view) {
  const headers = data.accounts.filter((x) => x.is_header);
  const fs = state.lookups.fs_lines;
  const used = a && a.usage > 0;
  const m = modal({
    title: a ? `Edit account ${a.code}` : 'New account', wide: true,
    body: `<form id="acc-form" class="form-grid">
      <label>Account code<input name="code" value="${esc(a?.code || '')}" required></label>
      <label class="span2">Account name<input name="name" value="${esc(a?.name || '')}" required></label>
      <label>Account category<select name="category" ${used ? 'disabled' : ''}>${Object.entries(CAT_LABEL).map(([k, v]) => `<option value="${k}" ${a?.category === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label>Account type<select name="account_type">${options(TYPES, a?.account_type || 'GENERAL')}</select></label>
      <label>Parent account<select name="parent_id">${options(headers, a?.parent_id, { label: (x) => `${x.code} · ${x.name}`, empty: '— none (top level)' })}</select></label>
      <label>Normal balance<select name="normal_balance" ${used ? 'disabled' : ''}><option value="D" ${a?.normal_balance === 'D' ? 'selected' : ''}>Debit</option><option value="C" ${a?.normal_balance === 'C' ? 'selected' : ''}>Credit</option></select></label>
      <label class="span2">Financial statement mapping<select name="fs_line">${options(fs, a?.fs_line, { valueKey: 'key', label: (f) => `${f.statement} · ${f.section} · ${f.label}`, empty: '— none (header only)' })}</select></label>
      <label>Cash flow mapping<select name="cf_line">${Object.entries(CF).map(([k, v]) => `<option value="${k}" ${(a?.cf_line || 'OPERATING') === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label class="span2">Fiscal treatment (tax reconciliation)<select name="fiscal_treatment">${Object.entries(FISCAL).map(([k, v]) => `<option value="${k}" ${(a?.fiscal_treatment || 'DEDUCTIBLE') === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label title="Foreign-currency (monetary) accounts are posted only in their own currency and revalued at month-end">Account currency<select name="currency" ${used ? 'disabled' : ''}>${options(state.lookups.currencies, a?.currency || 'IDR', { valueKey: 'code', label: (c) => c.code })}</select></label>
      <label class="inline"><input type="checkbox" name="is_header" ${a?.is_header ? 'checked' : ''} ${used ? 'disabled' : ''}> Header (summary) account</label>
      <label class="inline"><input type="checkbox" name="is_related_party" ${a?.is_related_party ? 'checked' : ''}> Related party account</label>
      <label class="inline"><input type="checkbox" name="is_active" ${!a || a.is_active ? 'checked' : ''}> Active</label>
      <label class="full">Description<input name="description" value="${esc(a?.description || '')}"></label>
      </form>
      ${used ? `<div class="alert info" style="margin-top:12px">ℹ This account has ${a.usage} posted line(s): category, normal balance, currency and header flag are locked to protect ledger integrity.</div>` : ''}
      <div class="form-error" id="acc-err"></div>`,
    foot: `${a ? '<button class="btn btn-danger" id="acc-del">🗑 Delete</button>' : ''}${a && !a.is_header ? `<a class="btn btn-ghost" href="#/ledger?account=${encodeURIComponent(a.code)}" data-close>Open ledger →</a>` : ''}<span class="spacer"></span><button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="acc-save">💾 Save</button>`,
    onOpen: (el, close) => {
      $('#acc-save', el).onclick = async () => {
        const f = formData($('#acc-form', el));
        if (used) { f.category = a.category; f.normal_balance = a.normal_balance; f.is_header = !!a.is_header; f.currency = a.currency; }
        try {
          if (a) await capi(`/accounts/${a.id}`, { method: 'PUT', body: f });
          else await capi('/accounts', { method: 'POST', body: f });
          close(); toast('Account saved', 'ok');
          state.lookups = await capi('/lookups');
          render(view);
        } catch (err) { $('#acc-err', el).textContent = err.message; }
      };
      const del = $('#acc-del', el);
      if (del) del.onclick = () => { close(); deleteAccount(a, view); };
    },
  });
  return m;
}

async function deleteAccount(a, view) {
  if (!(await confirmDialog(`Delete account ${a.code}`, `${a.code} · ${a.name} akan dihapus permanen. Akun yang sudah dipakai (jurnal, saldo awal, sub-akun, item, aset tetap, anggaran, kode pajak) tidak dapat dihapus; nonaktifkan saja.`,
    { okText: 'Delete', danger: true }))) return;
  try {
    await capi(`/accounts/${a.id}`, { method: 'DELETE' });
    toast(`Akun ${a.code} dihapus`, 'ok');
    state.lookups = await capi('/lookups');
    render(view);
  } catch (err) { errToast(err); }
}

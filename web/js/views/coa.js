import { reset, state, capi, esc, $, on, can, modal, formData, toast, errToast, options, go, exportXlsx, printHead, printView, confirmDialog, resizableColumns, hScroll } from '../core.js';

const CAT_LABEL = { ASSET: 'Assets', LIABILITY: 'Liabilities', EQUITY: 'Equity', REVENUE: 'Revenue', COGS: 'Cost of Goods Sold',
  OPEX: 'Operating Expenses', OTHER_INCOME: 'Other Income', OTHER_EXPENSE: 'Other Expenses', TAX_EXPENSE: 'Income Tax Expense' };
// Group number of each category: the same top-level numbers the account codes and parent groups use.
const CAT_CODE = { ASSET: '100-000-000-0000', LIABILITY: '200-000-000-0000', EQUITY: '300-000-000-0000', REVENUE: '400-000-000-0000',
  COGS: '500-000-000-0000', OPEX: '600-000-000-0000', OTHER_INCOME: '700-000-000-0000', OTHER_EXPENSE: '800-000-000-0000', TAX_EXPENSE: '900-000-000-0000' };
const catLabel = (k) => `${CAT_CODE[k]} · ${CAT_LABEL[k]}`;
const CF = { NONE: '— none (header only)', CASH: 'Cash & equivalents', OPERATING: 'Operating (working capital)', NONCASH: 'Non-cash adjustment', INVESTING: 'Investing', FINANCING: 'Financing' };
const FISCAL = { NONE: '— none (header only)', DEDUCTIBLE: 'Deductible / taxable', NON_DEDUCTIBLE: 'Non-deductible (positive correction)', FINAL_TAXED: 'Subject to final tax (negative correction)', NON_TAXABLE: 'Non-taxable income', TEMPORARY: 'Temporary difference (deferred tax)' };

// Group Akun: five groups, each covering one or more account categories.
const GROUPS = { Aset: ['ASSET'], Liabilitas: ['LIABILITY'], Ekuitas: ['EQUITY'], Pendapatan: ['REVENUE', 'OTHER_INCOME'],
  Beban: ['COGS', 'OPEX', 'OTHER_EXPENSE', 'TAX_EXPENSE'] };
const GROUP = Object.fromEntries(Object.entries(GROUPS).flatMap(([g, cats]) => cats.map((c) => [c, g])));
const BS_CATS = ['ASSET', 'LIABILITY', 'EQUITY'];
const stmt = (a) => a.fs_statement || (BS_CATS.includes(a.category) ? 'BS' : 'IS');
const tick = (on) => (on ? '<span class="tick" aria-label="Ya">✓</span>' : '');

let data = null;

export async function render(view) {
  reset(view);
  data = await capi('/accounts');
  const w = can.write();
  view.innerHTML = `
  ${printHead('Chart of Accounts', 'Master data akun')}
  <div class="page-head"><div><h1>Chart of Accounts</h1><div class="sub">Master data akun: hierarki, pemetaan laporan keuangan, arus kas dan fiskal. Saldo awal diisi di menu Trial Balance.</div></div>
    <div class="actions">${w ? '<button class="btn btn-gold" id="add">+ Add</button>' : ''}<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="filters">
    <label style="min-width:240px">Search<input id="q" placeholder="Kode, nama, atau nomor account…"></label>
    <label>Group Akun<select id="cat"><option value="">Semua group</option>${Object.keys(GROUPS).map((g) => `<option value="${g}">${g}</option>`).join('')}</select></label>
    <label>Status<select id="act"><option value="">All</option><option value="1">Active</option><option value="0">Inactive</option></select></label>
    <label class="inline" style="margin-bottom:8px"><input type="checkbox" id="hdr" checked> Show header accounts</label>
  </div>
  <div id="tbl"></div>`;
  const byIdAll = new Map(data.accounts.map((x) => [x.id, x]));
  const parentName = (a) => byIdAll.get(a.parent_id)?.name || '';
  // Collapsible tree: a header's ▾ / ▸ hides or shows the accounts below it. Remembered per company.
  const foldKey = `coa-collapsed:${state.cid}`;
  let collapsed;
  try { collapsed = new Set(JSON.parse(localStorage.getItem(foldKey) || '[]')); } catch { collapsed = new Set(); }
  const hasKids = new Set(data.accounts.map((x) => x.parent_id).filter(Boolean));
  const folded = (a) => {
    for (let p = a.parent_id, n = 0; p && n < 20; p = byIdAll.get(p)?.parent_id, n++) if (collapsed.has(p)) return true;
    return false;
  };
  const toggle = (a) => {
    if (!a.is_header) return '';
    if (!hasKids.has(a.id)) return '<span class="tree-tog none" aria-hidden="true">▾</span>';
    const open = !collapsed.has(a.id);
    return `<button type="button" class="tree-tog" data-toggle="${a.id}" aria-expanded="${open}" title="${open ? 'Sembunyikan' : 'Tampilkan'} akun di bawah ${esc(a.name)}">${open ? '▾' : '▸'}</button>`;
  };
  const draw = () => {
    const q = $('#q', view).value.toLowerCase(), cat = $('#cat', view).value, act = $('#act', view).value, hdr = $('#hdr', view).checked;
    const list = data.accounts.filter((a) => (!q || a.code.toLowerCase().includes(q) || a.name.toLowerCase().includes(q) || (a.description || '').toLowerCase().includes(q) || (a.account_no || '').toLowerCase().includes(q))
      && (!cat || GROUP[a.category] === cat) && (act === '' || String(a.is_active) === act) && (hdr || !a.is_header)
      && (q || !folded(a)));   // while searching, every match is shown even under a collapsed header
    $('#tbl', view).innerHTML = `<div class="table-wrap tall"><table class="t dense" id="coa-t"><thead><tr>
      <th>Chart of<br>Account</th><th class="ctr">BS</th><th class="ctr">IS</th><th>Group<br>Akun</th><th>Parent<br>Account</th><th data-w="30">Financial Statement<br>Mapping</th><th data-w="40">Akun</th><th data-w="30">Sub<br>Akun</th><th data-w="40">Description</th><th>Nomor Account / Digital<br>/ Pelanggan / Vendor</th><th>Normal<br>Balance</th>${w ? '<th class="num no-print sticky-act">Aksi</th>' : ''}</tr></thead><tbody>
      ${list.map((a) => `<tr class="${a.is_header ? 'header-acct' : 'clickable'}" data-id="${a.id}">
        <td class="mono nw">${esc(a.code)}</td>
        <td class="ctr">${tick(stmt(a) === 'BS')}</td><td class="ctr">${tick(stmt(a) === 'IS')}</td>
        <td>${esc(GROUP[a.category] || a.category)}</td>
        <td class="small" title="${esc(parentName(a))}">${esc(parentName(a))}</td>
        <td class="small" title="${esc(a.fs_label || '')}">${esc(a.fs_label || '')}</td>
        <td class="coa-name" style="padding-left:${10 + a.level * 16}px" title="${esc(a.name)}">${toggle(a)}${esc(a.name)}${a.is_related_party ? ' <span class="badge b-open" title="Related party">RP</span>' : ''}${a.is_active ? '' : ' <span class="badge b-void">Nonaktif</span>'}</td>
        <td class="small" title="${esc(a.sub_akun || '')}">${esc(a.sub_akun || '')}</td>
        <td class="small" title="${esc(a.description || '')}">${esc(a.description || '')}</td>
        <td class="small mono nw">${esc(a.account_no || '')}</td>
        <td>${a.normal_balance === 'D' ? 'Debit' : 'Kredit'}</td>
        ${w ? `<td class="row-actions sticky-act no-print"><button class="btn btn-sm" data-edit="${a.id}" title="Edit ${esc(a.code)}" aria-label="Edit ${esc(a.code)}">✎</button>
          <button class="btn btn-sm btn-danger" data-del="${a.id}" title="Delete ${esc(a.code)}" aria-label="Delete ${esc(a.code)}">🗑</button></td>` : ''}</tr>`).join('')}
      </tbody></table></div><div class="pager">${list.length} accounts · click an account to ${w ? 'edit it' : 'open its ledger'}</div>`;
    resizableColumns($('#coa-t', view), 'coa-v9');
    hScroll($('#coa-t', view).closest('.table-wrap'));   // scroll bar above the table + drag sideways
  };
  const q0 = new URLSearchParams(location.hash.split('?')[1] || '').get('q');
  if (q0) $('#q', view).value = q0;  // e.g. from the Balance Sheet reconciliation
  draw();
  ['q', 'cat', 'act', 'hdr'].forEach((id) => $(`#${id}`, view).addEventListener('input', draw));
  const byId = (id) => data.accounts.find((x) => x.id === +id);
  on(view, 'click', 'tr[data-id]', (e, tr) => {
    if (e.target.closest('[data-del],[data-edit],[data-toggle]')) return;
    const a = byId(tr.dataset.id);
    if (w) editAccount(a, view); else if (!a.is_header) go(`#/ledger?account=${encodeURIComponent(a.code)}`);
  });
  on(view, 'click', '[data-toggle]', (e, b) => {
    const id = +b.dataset.toggle;
    if (collapsed.has(id)) collapsed.delete(id); else collapsed.add(id);
    localStorage.setItem(foldKey, JSON.stringify([...collapsed]));
    draw();
  });
  on(view, 'click', '[data-edit]', (e, b) => editAccount(byId(b.dataset.edit), view));
  on(view, 'click', '[data-del]', (e, b) => deleteAccount(byId(b.dataset.del), view));
  $('#add', view)?.addEventListener('click', () => editAccount(null, view));
  $('#pdf', view).onclick = printView;
  $('#xls', view).onclick = () => exportXlsx('Chart-of-Accounts', [{
    name: 'COA', title: `Chart of Accounts — ${state.lookups.company.name}`, subtitle: 'Master data akun',
    columns: [{ label: 'Chart of Account' }, { label: 'BS' }, { label: 'IS' }, { label: 'Group Akun', width: 24 }, { label: 'Parent Account', width: 28 }, { label: 'Financial Statement Mapping', width: 30 }, 
      { label: 'Akun', width: 42 }, { label: 'Sub Akun', width: 30 }, { label: 'Description', width: 45 }, { label: 'Nomor Account / Digital / Pelanggan / Vendor', width: 24 }, { label: 'Normal Balance', width: 14 }],
    rows: data.accounts.map((a) => [a.code, stmt(a) === 'BS' ? '✓' : '', stmt(a) === 'IS' ? '✓' : '', GROUP[a.category] || a.category, parentName(a), a.fs_label || '',
      a.name, a.sub_akun || '', a.description || '', a.account_no || '', a.normal_balance === 'D' ? 'Debit' : 'Kredit']),
  }]);
}

// Parent account choices: the standard groups (Aset Lancar, Aset Tidak Lancar, …).
// A standard group whose header account does not exist yet is sent as "grp:<key>" and created by the server on save.
function parentOptions(headers, a) {
  const groups = state.lookups.parent_groups || [];
  const byCode = new Map(headers.map((h) => [h.code, h]));
  const opt = (v, label, cat) => `<option value="${esc(v)}" data-cat="${esc(cat)}" ${String(v) === String(a?.parent_id ?? '') ? 'selected' : ''}>${esc(label)}</option>`;
  const std = groups.map((g) => {
    const h = byCode.get(g.code);
    if (h && a && h.id === a.id) return '';   // an account cannot be its own parent
    return h && h.category === g.category ? opt(h.id, h.name, g.category) : opt(`grp:${g.key}`, g.name, g.category);
  });
  // Only the standard groups are offered; an account already under another header keeps that parent as an option,
  // so saving it does not move it to the top level.
  const stdIds = new Set(groups.map((g) => byCode.get(g.code)?.id).filter(Boolean));
  const cur = a?.parent_id && !stdIds.has(a.parent_id) ? headers.find((h) => h.id === a.parent_id) : null;
  return `<option value="">— none (top level)</option>${std.join('')}${cur ? opt(cur.id, cur.name, cur.category) : ''}`;
}

// Financial Statement Mapping choices, grouped by section. Inactive lines (no longer in server/fs_lines.csv) are
// only shown when the account already uses one.
const SECTION_LABEL = { CA: 'Aset Lancar', NCA: 'Aset Tidak Lancar', CL: 'Liabilitas Jangka Pendek', NCL: 'Liabilitas Jangka Panjang',
  EQ: 'Ekuitas', REV: 'Pendapatan', COGS: 'Beban Pokok Pendapatan', OPEX: 'Beban Usaha', OI: 'Pendapatan Lain-lain',
  OE: 'Beban Lain-lain', TAX: 'Beban Pajak Penghasilan' };
function fsOptions(fs, current) {
  const groups = new Map();
  fs.filter((f) => f.is_active !== 0 || f.key === current).forEach((f) => {
    if (!groups.has(f.section)) groups.set(f.section, []);
    groups.get(f.section).push(f);
  });
  let out = '<option value="">— none (header only)</option>';
  for (const [sec, list] of groups) {
    out += `<optgroup label="${esc(SECTION_LABEL[sec] || sec)}">${list.map((f) => `<option value="${esc(f.key)}" ${f.key === current ? 'selected' : ''}>${esc(f.label)}</option>`).join('')}</optgroup>`;
  }
  return out;
}

function editAccount(a, view) {
  const headers = data.accounts.filter((x) => x.is_header);
  const fs = state.lookups.fs_lines;
  const used = a && a.usage > 0;
  const m = modal({
    title: a ? `Edit account ${a.code}` : 'New account', wide: true,
    body: `<form id="acc-form" class="form-grid">
      <label>Chart of Account<input name="code" value="${esc(a?.code || '')}" inputmode="numeric" placeholder="000-000-000-0000" maxlength="16" autocomplete="off" required
        title="Ketik angkanya saja (13 digit); tanda - ditambahkan otomatis"></label>
      <label class="span2">Account name<input name="name" value="${esc(a?.name || '')}" required></label>
      <div class="stmt-pick" role="radiogroup" aria-label="Laporan (BS / IS)"><span>Laporan</span><div class="stmt-opts">
        ${['BS', 'IS'].map((v) => `<label class="inline"><input type="radio" name="stmt_pick" value="${v}" ${stmt(a || { category: 'ASSET' }) === v ? 'checked' : ''} ${used ? 'disabled' : ''}> ${v === 'BS' ? 'BS · Neraca' : 'IS · Laba Rugi'}</label>`).join('')}
      </div></div>
      <label>Group Akun<select id="acc-group" ${used ? 'disabled' : ''}>${Object.keys(GROUPS).map((g) => `<option value="${g}" ${GROUP[a?.category || 'ASSET'] === g ? 'selected' : ''}>${g}</option>`).join('')}</select></label>
      <label hidden>Account category<select name="category" ${used ? 'disabled' : ''}>${Object.keys(CAT_LABEL).map((k) => `<option value="${k}" ${a?.category === k ? 'selected' : ''}>${catLabel(k)}</option>`).join('')}</select></label>
      <label>Parent account<select name="parent_id">${parentOptions(headers, a)}</select></label>
      <label>Normal balance<select name="normal_balance" ${used ? 'disabled' : ''}><option value="D" ${a?.normal_balance === 'D' ? 'selected' : ''}>Debit</option><option value="C" ${a?.normal_balance === 'C' ? 'selected' : ''}>Credit</option></select></label>
      <label>Sub Akun<input name="sub_akun" value="${esc(a?.sub_akun || '')}" list="sub-akun-list" maxlength="100" placeholder="mis. Bank" autocomplete="off">
        <datalist id="sub-akun-list">${[...new Set(data.accounts.map((x) => x.sub_akun).filter(Boolean))].sort().map((k) => `<option value="${esc(k)}">`).join('')}</datalist></label>
      <label class="span2">Financial statement mapping<select name="fs_line">${fsOptions(fs, a?.fs_line)}</select></label>
      <label>Cash flow mapping<select name="cf_line">${Object.entries(CF).map(([k, v]) => `<option value="${k}" ${(a?.cf_line || 'OPERATING') === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label class="span2">Fiscal treatment (tax reconciliation)<select name="fiscal_treatment">${Object.entries(FISCAL).map(([k, v]) => `<option value="${k}" ${(a?.fiscal_treatment || 'DEDUCTIBLE') === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label title="Foreign-currency (monetary) accounts are posted only in their own currency and revalued at month-end">Account currency<select name="currency" ${used ? 'disabled' : ''}>${options(state.lookups.currencies, a?.currency || 'IDR', { valueKey: 'code', label: (c) => c.code })}</select></label>
      <label class="inline"><input type="checkbox" name="is_header" ${a?.is_header ? 'checked' : ''} ${used ? 'disabled' : ''}> Header (summary) account</label>
      <label class="inline"><input type="checkbox" name="is_related_party" ${a?.is_related_party ? 'checked' : ''}> Related party account</label>
      <label class="inline"><input type="checkbox" name="is_active" ${!a || a.is_active ? 'checked' : ''}> Active</label>
      <label class="span2" title="Nama bank dan nama pemilik rekening, atau nama customer / vendor">Description · Nama Bank &amp; Pemilik Rekening / Nama Customer atau Vendor
        <input name="description" value="${esc(a?.description || '')}" maxlength="500" autocomplete="off"
          placeholder="mis. BCA a.n. PT Contoh · OVO · Vendor: CV Sumber Jaya"></label>
      <label class="span2" title="Nomor rekening bank, nomor kas digital / e-wallet, atau nomor pelanggan / vendor">Nomor Account / Digital / Pelanggan / Vendor
        <input name="account_no" value="${esc(a?.account_no || '')}" maxlength="50" autocomplete="off" placeholder="mis. 123-456-7890"></label>
      </form>
      ${used ? `<div class="alert info" style="margin-top:12px">ℹ This account has ${a.usage} posted line(s): category, normal balance, currency and header flag are locked to protect ledger integrity.</div>` : ''}
      <div class="form-error" id="acc-err"></div>`,
    foot: `${a ? '<button class="btn btn-danger" id="acc-del">🗑 Delete</button>' : ''}${a && !a.is_header ? `<a class="btn btn-ghost" href="#/ledger?account=${encodeURIComponent(a.code)}" data-close>Open ledger →</a>` : ''}<span class="spacer"></span><button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="acc-save">💾 Save</button>`,
    onOpen: (el, close) => {
      // Account number: digits only, the dashes are added automatically (000-000-000-0000).
      const codeIn = $('[name=code]', el);
      const fmt = (v) => {
        const d = v.replace(/\D/g, '').slice(0, 13);
        return [d.slice(0, 3), d.slice(3, 6), d.slice(6, 9), d.slice(9)].filter(Boolean).join('-');
      };
      codeIn.addEventListener('keydown', (e) => {
        if (e.key.length === 1 && !/\d/.test(e.key) && !e.ctrlKey && !e.metaKey) e.preventDefault();
      });
      codeIn.addEventListener('input', () => {
        const before = codeIn.value.slice(0, codeIn.selectionStart).replace(/\D/g, '').length;
        codeIn.value = fmt(codeIn.value);
        const pos = before + (before > 3) + (before > 6) + (before > 9);   // keep the caret after the same digit
        codeIn.setSelectionRange(pos, pos);
      });
      // Group Akun limits the Account category choices; picking a parent sets both (unless locked by posted lines).
      // The normal balance follows the category (assets and expenses debit; liabilities, equity and income credit).
      // Account category is not shown: it follows the FS mapping, else the parent group, else the first category of Group Akun.
      const SECTION_CAT = { CA: 'ASSET', NCA: 'ASSET', CL: 'LIABILITY', NCL: 'LIABILITY', EQ: 'EQUITY', REV: 'REVENUE',
        COGS: 'COGS', OPEX: 'OPEX', OI: 'OTHER_INCOME', OE: 'OTHER_EXPENSE', TAX: 'TAX_EXPENSE' };
      const fsSel = $('[name=fs_line]', el);
      const fsCat = (key) => SECTION_CAT[fs.find((f) => f.key === key)?.section];
      const catSel = $('[name=category]', el), grpSel = $('#acc-group', el), nbSel = $('[name=normal_balance]', el);
      // Only FS lines of the chosen Group Akun are offered.
      const syncFs = () => {
        [...fsSel.options].forEach((o) => { if (o.value) { o.hidden = GROUP[fsCat(o.value)] !== grpSel.value; o.disabled = o.hidden; } });
        if (fsSel.value && fsSel.selectedOptions[0]?.hidden) fsSel.value = '';
        fsSel.querySelectorAll('optgroup').forEach((g) => { g.hidden = ![...g.children].some((o) => !o.hidden); });
      };
      const syncNormal = () => { if (!nbSel.disabled) nbSel.value = ['LIABILITY', 'EQUITY', 'REVENUE', 'OTHER_INCOME'].includes(catSel.value) ? 'C' : 'D'; };
      const syncCats = () => {
        const allowed = GROUPS[grpSel.value];
        [...catSel.options].forEach((o) => { o.hidden = !allowed.includes(o.value); o.disabled = o.hidden; });
        if (!allowed.includes(catSel.value)) catSel.value = allowed[0];
      };
      // BS / IS choice: limits Group Akun to Aset/Liabilitas/Ekuitas (BS) or Pendapatan/Beban (IS), and follows it.
      const BS_GROUPS = ['Aset', 'Liabilitas', 'Ekuitas'];
      const radios = [...el.querySelectorAll('[name=stmt_pick]')];
      const pickedStmt = () => radios.find((r) => r.checked)?.value || 'BS';
      const syncGroups = () => {
        const isBS = pickedStmt() === 'BS';
        [...grpSel.options].forEach((o) => { o.hidden = BS_GROUPS.includes(o.value) !== isBS; o.disabled = o.hidden; });
        if (grpSel.selectedOptions[0]?.hidden) grpSel.value = [...grpSel.options].find((o) => !o.hidden).value;
      };
      const syncStmt = () => { radios.forEach((r) => { r.checked = r.value === (BS_GROUPS.includes(grpSel.value) ? 'BS' : 'IS'); }); syncGroups(); };
      syncGroups();
      syncCats();
      syncFs();
      radios.forEach((r) => r.addEventListener('change', () => { syncGroups(); syncCats(); syncFs(); syncNormal(); }));
      grpSel.addEventListener('change', () => { syncCats(); syncFs(); syncNormal(); });
      fsSel.addEventListener('change', () => {
        const cat = fsCat(fsSel.value);
        if (cat && !catSel.disabled) { catSel.value = cat; syncNormal(); }
      });
      catSel.addEventListener('change', () => { grpSel.value = GROUP[catSel.value]; syncNormal(); });
      // A header (summary) account carries no mappings: set them to "none" when the box is ticked, and
      // tick the box when the FS mapping is set to "none (header only)".
      const hdrBox = $('[name=is_header]', el);
      const noneMappings = () => {
        $('[name=fs_line]', el).value = '';
        $('[name=cf_line]', el).value = 'NONE';
        $('[name=fiscal_treatment]', el).value = 'NONE';
      };
      hdrBox.addEventListener('change', () => { if (hdrBox.checked) noneMappings(); });
      $('[name=fs_line]', el).addEventListener('change', (e) => {
        if (!e.target.value && !hdrBox.disabled && !hdrBox.checked) { hdrBox.checked = true; noneMappings(); }
      });
      $('[name=parent_id]', el).addEventListener('change', (e) => {
        const cat = e.target.selectedOptions[0]?.dataset.cat;
        if (cat && !catSel.disabled) { grpSel.value = GROUP[cat]; syncStmt(); syncCats(); syncFs(); catSel.value = fsCat(fsSel.value) || cat; syncNormal(); }
      });
      $('#acc-save', el).onclick = async () => {
        // A NEW account left at "— none (header only)" is saved as a header. An existing account is never converted
        // silently: if it is not a header it needs an FS mapping.
        if (!$('[name=fs_line]', el).value && !hdrBox.checked) {
          if (!a && !hdrBox.disabled) { hdrBox.checked = true; noneMappings(); }
          else {
            $('#acc-err', el).textContent = 'Akun biasa (bukan header) wajib memilih Financial statement mapping. Pilih mapping-nya, atau centang Header (summary) account.';
            $('[name=fs_line]', el).focus();
            return;
          }
        }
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

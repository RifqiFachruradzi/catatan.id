import { reset, state, capi, esc, $, on, can, toast, parseNum, exportXlsx, printHead, printView, fmtDate, resizableColumns,
  qs, setQs, options, todayStr, modal, download, fileToBase64 } from '../core.js';

// Trial Balance, merged with the opening-balance input (there is no separate Opening Balances page any more).
// Rows come straight from the Chart of Accounts (tree, headers with subtotals) and the General Ledger on every load,
// so a new or changed account shows up here at once.
// Saldo Awal = balance at From. When From is on/before the go-live date it is the opening balance itself and can be
// edited, on the account's normal side (a negative amount is a balance on the opposite side).
const nf = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
const fmt = (minor) => nf.format(minor / 100);            // same look as the Saldo Awal input: 1.500.000
const show = (minor) => (minor ? fmt(minor) : '');
// read-only box that looks like the Saldo Awal input (computed values; zero shows as a dim 0)
const box = (cls, minor = 0) => `<input class="num ob-box ${cls}" readonly tabindex="-1" value="${show(minor)}" placeholder="0">`;
const toMinor = (v) => Math.round(parseNum(v) * 100);

export async function render(view) {
  reset(view);
  const co = state.lookups.company;
  // Debit / Kredit / Mutasi = GL movement From–To; Saldo Akhir = Saldo Awal + Mutasi = balance at To.
  const q = qs(), today = todayStr(), L = state.lookups;
  const p = { from: q.get('from') || co.go_live_date, to: q.get('to') || today, branch: q.get('branch') || '', cc: q.get('cc') || '',
    ba: q.get('ba') || '', seg: q.get('seg') || '' };
  // Business Area / Segment come from the branches (Master Data Perusahaan → Cabang)
  const distinct = (k) => [...new Set(L.branches.map((b) => b[k]).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'id'));
  const pick = (id, list, v, empty) => `<select id="${id}"><option value="">${empty}</option>${list.map((x) => `<option value="${esc(x)}" ${x === v ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`;
  const hier = q.get('hier') !== '0', hideZero = q.get('zero') === '1';
  const tbUrl = (from) => `/trial-balance?${new URLSearchParams(Object.entries({ ...p, from }).filter(([, v]) => v))}`;
  const [data, tb] = await Promise.all([capi('/accounts'), capi(tbUrl(p.from))]);
  const mvBy = new Map(tb.accounts.map((t) => [t.code, t]));
  // movement per Business Area / Segment: one area -> shown on the account row; several -> split rows below it
  const areasOf = (a) => (a.is_header ? [] : tb.areas?.[a.code] || []);
  const dash = (v, what) => (v ? esc(v) : `<span class="dim" title="Tanpa ${what}">—</span>`);
  const areaCells = (x) => (x ? `<td class="mono nw">${dash(x.business_area, 'business area')}</td><td class="small" title="${esc(x.segment || '')}">${dash(x.segment, 'segment')}</td>` : '<td></td><td class="small"></td>');
  const splitRows = (a) => {
    const ar = areasOf(a);
    if (ar.length < 2) return '';
    return ar.map((x) => `<tr class="ob-split" data-of="${a.id}"><td></td><td class="ob-name" style="--ind:${22 + a.level * 16}px">↳ <span class="dim">rincian</span></td><td class="small"></td>
      ${areaCells(x)}<td></td><td class="num">${box('', sg(a) * (x.opening || 0))}</td><td class="num">${box('', x.debit)}</td><td class="num">${box('', x.credit)}</td>
      <td class="num">${box('', sg(a) * (x.debit - x.credit))}</td><td class="num">${box('', sg(a) * ((x.opening || 0) + x.debit - x.credit))}</td>${'<td class="num"></td>'.repeat(6)}</tr>`).join('');
  };
  const atGoLive = p.from <= co.go_live_date;            // Saldo Awal = the opening balance (editable)
  const areaFilter = !!(p.ba || p.seg || p.branch || p.cc);   // opening shown for the selection; edit it without filters
  const w = can.write() && !data.opening_locked && atGoLive && !areaFilter;
  const all = data.accounts;                         // tree order, headers included (same as Chart of Accounts)
  const accts = all.filter((a) => !a.is_header);     // only postable accounts carry an opening balance
  const byIdAll = new Map(all.map((a) => [a.id, a]));
  const sg = (a) => (a.normal_balance === 'D' ? 1 : -1);
  const ancestors = (a) => {
    const out = [];
    for (let p = a.parent_id, n = 0; p && n < 20; p = byIdAll.get(p)?.parent_id, n++) out.push(p);
    return out;
  };
  // Header rows show subtotals of everything below them, on the header's own normal side.
  const compute = (openOf) => {
    // d / c = transactions without Adjustment; ad / ac = Adjustment (AJ, the company's books);
    // ed / ec = Eliminasi (consolidation level, outside the books)
    const acc = new Map(all.map((a) => [a.id, { sd: 0, d: 0, c: 0, ad: 0, ac: 0, ed: 0, ec: 0 }]));   // sd: + = debit
    for (const a of accts) {
      const t = mvBy.get(a.code) || { opening: 0, debit: 0, credit: 0 };
      const s = atGoLive && !areaFilter ? sg(a) * openOf(a) : t.opening;   // after go-live / filtered: from the GL
      const ad = t.adj_debit || 0, ac = t.adj_credit || 0;
      for (const id of [a.id, ...ancestors(a)]) {
        const x = acc.get(id);
        if (x) { x.sd += s; x.d += t.debit - ad; x.c += t.credit - ac; x.ad += ad; x.ac += ac; x.ed += t.el_debit || 0; x.ec += t.el_credit || 0; }
      }
    }
    const out = new Map();
    for (const a of all) {
      const x = acc.get(a.id), open = sg(a) * x.sd, mut = sg(a) * (x.d - x.c), end = open + mut;
      const endA = end + sg(a) * (x.ad - x.ac), endE = endA + sg(a) * (x.ed - x.ec);
      out.set(a.id, { open, d: x.d, c: x.c, mut, end, ad: x.ad, ac: x.ac, endA, ed: x.ed, ec: x.ec, endE, sd: x.sd });
    }
    return out;
  };
  // Collapsible tree, remembered per company (separate from the Chart of Accounts page).
  const foldKey = `ob-collapsed:${state.cid}`;
  let collapsed;
  try { collapsed = new Set(JSON.parse(localStorage.getItem(foldKey) || '[]')); } catch { collapsed = new Set(); }
  const hasKids = new Set(all.map((x) => x.parent_id).filter(Boolean));
  const toggle = (a) => {
    if (!a.is_header) return '';
    if (!hasKids.has(a.id)) return '<span class="tree-tog none" aria-hidden="true">▾</span>';
    const open = !collapsed.has(a.id);
    return `<button type="button" class="tree-tog" data-toggle="${a.id}" aria-expanded="${open}" title="${open ? 'Sembunyikan' : 'Tampilkan'} akun di bawah ${esc(a.name)}">${open ? '▾' : '▸'}</button>`;
  };
  view.innerHTML = `
  ${printHead('Trial Balance', `${fmtDate(p.from)} – ${fmtDate(p.to)}`)}
  <div class="page-head"><div><h1>Trial Balance</h1><div class="sub">Saldo awal · mutasi periode · saldo akhir, langsung dari Chart of Accounts dan General Ledger.
    Saldo awal go-live (${esc(fmtDate(co.go_live_date))}) diisi di sini saat From = tanggal go-live, di sisi saldo normal akun; angka negatif = saldo di sisi sebaliknya.</div></div>
    <div class="actions">${can.write() ? '<button class="btn" id="ob-up">⇪ Upload Excel</button>' : ''}<button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  ${!atGoLive && can.write() && !data.opening_locked ? `<div class="alert info">Saldo Awal di bawah adalah saldo per ${esc(fmtDate(p.from))} (hanya-baca). Untuk mengisi saldo awal go-live, set From = ${esc(fmtDate(co.go_live_date))} atau sebelumnya lalu klik Apply.</div>` : ''}
  ${data.opening_locked ? '<div class="alert info">🔒 Saldo awal terkunci karena periode pertama setelah go-live sudah ditutup. Buka kembali periode tersebut (Settings → Periods &amp; closing) bila saldo awal perlu dikoreksi.</div>' : ''}
  <div id="ob-check"></div>
  <div id="ob-cmp"></div>
  <div class="filters">
    <label>From<input type="date" id="f-from" value="${p.from}"></label><label>To<input type="date" id="f-to" value="${p.to}"></label>
    <div class="seg" id="presets"><button data-p="m">This month</button><button data-p="y">YTD</button><button data-p="py">Prior year</button><button data-p="q1">Q1</button><button data-p="q2">Q2</button><button data-p="q3">Q3</button><button data-p="q4">Q4</button></div>
    <label>Branch<select id="f-branch">${options(L.branches, p.branch, { empty: 'All branches' })}</select></label>
    <label>Business Area${pick('f-ba', distinct('business_area'), p.ba, 'All business areas')}</label>
    <label>Segment${pick('f-seg', distinct('segment'), p.seg, 'All segments')}</label>
    <label>Cost center<select id="f-cc">${options(L.cost_centers, p.cc, { label: (c) => `${c.code} · ${c.name}`, empty: 'All cost centers' })}</select></label>
    <label class="inline"><input type="checkbox" id="hier" ${hier ? 'checked' : ''}> Hierarchy (headers)</label>
    <label class="inline"><input type="checkbox" id="nz" ${hideZero ? 'checked' : ''}> Hide zero rows</label>
    <button class="btn btn-primary" id="apply">Apply</button>
  </div>
  ${tb.filtered ? '<div class="dim small" style="margin:-4px 0 10px">Filter branch / business area / segment / cost center: Mutasi dan Saldo Akhir hanya memuat transaksi tersebut; Saldo awal go-live tidak dicatat per branch / business area / segment / cost center.</div>' : ''}
  <div class="filters">
    <label style="min-width:240px">Search<input id="q" placeholder="Kode, nama, atau sub akun…"></label>
    <span class="dim small" style="margin-bottom:10px">Saldo Awal per ${esc(fmtDate(p.from))} · Mutasi, Adjustment &amp; Eliminasi ${esc(fmtDate(p.from))} – ${esc(fmtDate(p.to))} · Saldo Akhir per ${esc(fmtDate(p.to))}.
      Adjustment = jurnal AJ di buku perusahaan ini; Eliminasi = jurnal eliminasi level konsolidasian yang dicatat di perusahaan ini (induk grup), di luar buku perusahaan.</span>
    <span class="spacer"></span>
    ${w ? '<div class="row" style="margin-bottom:8px"><button class="btn" id="ob-cancel" disabled>✕ Cancel</button><button class="btn btn-gold" id="ob-save" disabled>💾 Save</button></div>' : ''}
  </div>
  <div class="table-wrap tall"><table class="t dense${hier ? '' : ' flat'}" id="ob-t"><thead><tr><th>Chart<br>of<br>Account</th><th data-w="40">Akun</th><th data-w="30">Sub<br>Akun</th><th>Business<br>Area</th><th>Segment</th><th>Normal<br>Balance</th>
    <th class="num">Saldo<br>Awal<br>(Rp)</th><th class="num">Debit<br>Transaksi<br>(Rp)</th><th class="num">Kredit<br>Transaksi<br>(Rp)</th><th class="num">Mutasi<br>Transaksi<br>(Rp)</th>
    <th class="num">Saldo Akhir<br>Sebelum Adj.<br>(Rp)</th><th class="num ob-adj">Adjustment<br>Debit<br>(Rp)</th><th class="num ob-adj">Adjustment<br>Kredit<br>(Rp)</th>
    <th class="num">Saldo Akhir<br>Setelah Adj.<br>(Rp)</th><th class="num ob-el">Eliminasi<br>Debit<br>(Rp)</th><th class="num ob-el">Eliminasi<br>Kredit<br>(Rp)</th>
    <th class="num">Saldo Akhir<br>Setelah Elim.<br>(Rp)</th></tr></thead>
    <tbody>${all.map((a) => `<tr data-id="${a.id}" class="${a.is_header ? 'header-acct' : ''}">
      <td class="mono nw">${esc(a.code)}</td><td class="ob-name" style="--ind:${6 + a.level * 16}px" title="${esc(a.name)}">${toggle(a)}${a.is_header ? esc(a.name) : `<a href="#/ledger?account=${encodeURIComponent(a.code)}&from=${p.from}&to=${p.to}${p.branch ? `&branch=${p.branch}` : ''}${p.ba ? `&ba=${encodeURIComponent(p.ba)}` : ''}${p.seg ? `&seg=${encodeURIComponent(p.seg)}` : ''}${p.cc ? `&cc=${p.cc}` : ''}" title="Buka General Ledger ${esc(a.code)}">${esc(a.name)}</a>`}${a.is_active ? '' : ' <span class="badge b-void">Inactive</span>'}</td>
      <td class="small" title="${esc(a.sub_akun || '')}">${esc(a.sub_akun || '')}</td>
      ${areaCells(areasOf(a).length === 1 ? areasOf(a)[0] : null)}
      <td>${a.normal_balance === 'D' ? 'Debit' : 'Kredit'}</td>
      <td class="num">${a.is_header ? box('ob-open') : w ? `<input class="num ob-in" data-k="opening_balance" value="${show(a.opening_balance)}" placeholder="0">` : box('ob-open')}</td>
      <td class="num">${box('ob-d')}</td><td class="num">${box('ob-c')}</td><td class="num">${box('ob-mut')}</td><td class="num">${box('ob-end')}</td>
      <td class="num">${box('ob-ad')}</td><td class="num">${box('ob-ac')}</td><td class="num">${box('ob-enda')}</td>
      <td class="num">${box('ob-ed')}</td><td class="num">${box('ob-ec')}</td><td class="num">${box('ob-ende')}</td></tr>${splitRows(a)}`).join('')}</tbody>
    <tfoot><tr><th colspan="7">Total</th><th class="num" id="ob-td"></th><th class="num" id="ob-tc"></th><th></th><th></th>
        <th class="num" id="ob-tad"></th><th class="num" id="ob-tac"></th><th></th><th class="num" id="ob-ted"></th><th class="num" id="ob-tec"></th><th></th></tr>
      <tr title="Debit − Kredit; harus 0"><th colspan="6">Selisih (debit − kredit)</th><th class="num" id="ob-dopen"></th><th colspan="2"></th><th class="num" id="ob-dmv"></th><th class="num" id="ob-dend"></th>
        <th colspan="2" class="num" id="ob-dadj"></th><th class="num" id="ob-denda"></th><th colspan="2" class="num" id="ob-del"></th><th class="num" id="ob-dende"></th></tr></tfoot></table></div>
  <div class="form-error" id="ob-err"></div>`;

  resizableColumns($('#ob-t', view), 'tb-v5');
  // the Akun column sticks right after the Chart of Account column (its width can change by resizing)
  const stick = () => { const t = $('#ob-t', view); if (t?.tHead) t.style.setProperty('--c1w', `${t.tHead.rows[0].cells[0].offsetWidth}px`); };
  stick();
  $('#ob-t', view).tHead.addEventListener('mouseup', () => setTimeout(stick, 0));
  const byId = new Map(accts.map((a) => [a.id, a]));
  const trOf = new Map([...view.querySelectorAll('#ob-t tbody tr[data-id]')].map((tr) => [+tr.dataset.id, tr]));
  const splitsOf = new Map();
  view.querySelectorAll('#ob-t tbody tr.ob-split').forEach((tr) => { const k = +tr.dataset.of; splitsOf.set(k, [...(splitsOf.get(k) || []), tr]); });
  const rowVal = (tr, k) => {
    const inp = tr.querySelector(`.ob-in[data-k="${k}"]`);
    return inp ? toMinor(inp.value) : byIdAll.get(+tr.dataset.id)[k] || 0;
  };
  const postRows = () => accts.map((a) => trOf.get(a.id));
  const dirty = () => postRows().filter((tr) => {
    const a = byId.get(+tr.dataset.id);
    return rowVal(tr, 'opening_balance') !== (a.opening_balance || 0) || rowVal(tr, 'opening_balance_fc') !== (a.opening_balance_fc || 0);
  });
  let vals = new Map();
  const upl = new Map();     // account id -> amount filled from the uploaded file (not saved yet)
  const uplAreas = new Map();   // account id -> [{business_area, segment, amount}] from the file
  let uplFile = '';
  const srcOf = (a, tr) => {   // source the row will be saved with: EXCEL while it still holds the uploaded amount
    const v = rowVal(tr, 'opening_balance');
    return upl.has(a.id) && upl.get(a.id) === v ? 'EXCEL' : 'MANUAL';
  };
  const recalc = () => {
    vals = compute((a) => rowVal(trOf.get(a.id), 'opening_balance'));
    let td = 0, tc = 0, od = 0, oc = 0, tad = 0, tac = 0, ted = 0, tec = 0;
    for (const a of all) {
      const tr = trOf.get(a.id), v = vals.get(a.id);
      if (a.is_header || !w) tr.querySelector('.ob-open').value = show(v.open);
      for (const [cls, k] of [['ob-d', 'd'], ['ob-c', 'c'], ['ob-mut', 'mut'], ['ob-end', 'end'], ['ob-ad', 'ad'], ['ob-ac', 'ac'],
        ['ob-enda', 'endA'], ['ob-ed', 'ed'], ['ob-ec', 'ec'], ['ob-ende', 'endE']]) tr.querySelector(`.${cls}`).value = show(v[k]);
      if (!a.is_header) { td += v.d; tc += v.c; tad += v.ad; tac += v.ac; ted += v.ed; tec += v.ec; if (v.sd > 0) od += v.sd; else oc -= v.sd; }
    }
    for (const [id, x] of [['#ob-td', td], ['#ob-tc', tc], ['#ob-tad', tad], ['#ob-tac', tac], ['#ob-ted', ted], ['#ob-tec', tec]]) $(id, view).textContent = fmt(x);
    // Balance check: Saldo Awal, Mutasi and Saldo Akhir must each net to zero (Σ debit = Σ kredit).
    const dOpen = od - oc, dMv = td - tc, dEnd = dOpen + dMv, dAdj = tad - tac, dEndA = dEnd + dAdj, dEl = ted - tec, dEndE = dEndA + dEl;
    const side = (d) => (d > 0 ? 'debit lebih besar' : 'kredit lebih besar');
    // a cost-center filter takes single journal lines, so the selection itself need not balance
    const lineFilter = !!p.cc;
    // a Business Area / Segment selection need not balance on its own (e.g. equity without a business area)
    const partFilter = !!(p.ba || p.seg || p.branch);
    const issues = [];
    if (dOpen && !partFilter) issues.push(`<b>Saldo Awal${atGoLive ? '' : ` per ${esc(fmtDate(p.from))}`}</b> tidak seimbang: Σ debit ${fmt(od)} ≠ Σ kredit ${fmt(oc)}, selisih <b>${fmt(Math.abs(dOpen))}</b> (${side(dOpen)}).`);
    if (dMv && !lineFilter) issues.push(`<b>Mutasi</b> ${esc(fmtDate(p.from))} – ${esc(fmtDate(p.to))} tidak seimbang: Σ debit ${fmt(td)} ≠ Σ kredit ${fmt(tc)}, selisih <b>${fmt(Math.abs(dMv))}</b> (${side(dMv)}).`);
    if (dEnd && !lineFilter && !partFilter) issues.push(`<b>Saldo Akhir sebelum Adjustment</b> per ${esc(fmtDate(p.to))} tidak nol: selisih debit − kredit <b>${fmt(Math.abs(dEnd))}</b> (${side(dEnd)}).`);
    if (dAdj && !lineFilter) issues.push(`<b>Adjustment</b> tidak seimbang: Σ debit ${fmt(tad)} ≠ Σ kredit ${fmt(tac)}, selisih <b>${fmt(Math.abs(dAdj))}</b> (${side(dAdj)}).`);
    if (dEndA && !lineFilter && !partFilter && dEndA !== dEnd) issues.push(`<b>Saldo Akhir setelah Adjustment</b> tidak nol: selisih <b>${fmt(Math.abs(dEndA))}</b> (${side(dEndA)}).`);
    if (dEl && !lineFilter) issues.push(`<b>Eliminasi</b> tidak seimbang: Σ debit ${fmt(ted)} ≠ Σ kredit ${fmt(tec)}, selisih <b>${fmt(Math.abs(dEl))}</b> (${side(dEl)}).`);
    if (dEndE && !lineFilter && !partFilter && dEndE !== dEndA) issues.push(`<b>Saldo Akhir setelah Eliminasi</b> tidak nol: selisih <b>${fmt(Math.abs(dEndE))}</b> (${side(dEndE)}).`);
    const empty = !od && !oc && !td && !tc && !tad && !tac && !ted && !tec;
    $('#ob-check', view).innerHTML = issues.length
      ? `<div class="alert err"><div>⚠ Trial Balance tidak seimbang — total debit harus sama dengan total kredit:<ul class="ob-issues">${issues.map((x) => `<li>${x}</li>`).join('')}</ul></div></div>`
      : empty
        ? '<div class="alert info">Belum ada saldo awal maupun transaksi pada periode ini, jadi belum ada yang bisa dicek keseimbangannya.</div>'
        : partFilter && (dOpen || dEnd)
          ? `<div class="alert info">Mutasi seimbang. Saldo awal / akhir untuk Business Area / Segment / Branch terpilih selisih ${fmt(Math.abs(dEnd))} — wajar bila sebagian saldo (mis. ekuitas) tidak dibagi per Business Area / Segment. Keseimbangan dicek pada Trial Balance tanpa filter.</div>`
        : lineFilter && (dMv || dEnd)
          ? `<div class="alert info">Saldo awal seimbang. Mutasi tidak dicek karena filter cost center memilih sebagian baris jurnal saja (selisih ${fmt(Math.abs(dMv))} wajar).</div>`
          : `<div class="alert ok">✓ Seimbang: Saldo Awal (Σ debit = Σ kredit = ${fmt(od)}), Mutasi transaksi (${fmt(td)}), Adjustment (${fmt(tad)}), Eliminasi (${fmt(ted)}); semua Saldo Akhir selisih 0.</div>`;
    const diffCell = (id, d) => { const c = $(id, view); c.textContent = d ? fmt(d) : '0'; c.classList.toggle('ob-diff-bad', !!d); };
    diffCell('#ob-dopen', dOpen);
    for (const [id, x] of [['#ob-dmv', dMv], ['#ob-dend', dEnd], ['#ob-dadj', dAdj], ['#ob-denda', dEndA], ['#ob-del', dEl], ['#ob-dende', dEndE]]) diffCell(id, lineFilter ? 0 : x);
    const n = w ? dirty().length : 0;
    if (w) { $('#ob-save', view).disabled = !n; $('#ob-cancel', view).disabled = !n; $('#ob-save', view).textContent = n ? `💾 Save (${n})` : '💾 Save'; }
  };
  const filter = () => {
    const q = $('#q', view).value.toLowerCase(), nz = $('#nz', view).checked;
    const hit = (a) => !q || a.code.toLowerCase().includes(q) || a.name.toLowerCase().includes(q) || (a.sub_akun || '').toLowerCase().includes(q);
    const shown = new Set();
    for (const a of accts) {
      const v = vals.get(a.id);
      if (hit(a) && (!nz || v.open || v.d || v.c || v.ad || v.ac || v.ed || v.ec || rowVal(trOf.get(a.id), 'opening_balance_fc'))) {
        shown.add(a.id);
        ancestors(a).forEach((p) => shown.add(p));   // keep the path (Aset › Aset Lancar) above a match
      }
    }
    const hierOn = $('#hier', view).checked;
    $('#ob-t', view).classList.toggle('flat', !hierOn);
    for (const a of all) {
      if (a.is_header && !hierOn) { trOf.get(a.id).hidden = true; continue; }
      let vis = a.is_header ? (shown.has(a.id) || (!nz && (q ? hit(a) : true))) : shown.has(a.id);
      if (vis && !q && hierOn && ancestors(a).some((h) => collapsed.has(h))) vis = false;   // folded (search shows everything)
      trOf.get(a.id).hidden = !vis;
      (splitsOf.get(a.id) || []).forEach((tr) => { tr.hidden = !vis; });   // split rows follow their account
    }
  };
  recalc();
  filter();
  $('#q', view).addEventListener('input', filter);
  // Hierarchy / Hide zero rows act at once (and are kept in the link); dates, branch, cost center need Apply.
  const keepQs = (patch = {}) => setQs({ from: $('#f-from', view).value, to: $('#f-to', view).value, branch: $('#f-branch', view).value,
    ba: $('#f-ba', view).value, seg: $('#f-seg', view).value, cc: $('#f-cc', view).value, hier: $('#hier', view).checked ? '' : '0', zero: $('#nz', view).checked ? '1' : '', ...patch });
  $('#nz', view).addEventListener('change', () => { keepQs(); filter(); });
  $('#hier', view).addEventListener('change', () => { keepQs(); filter(); });
  const apply = (patch = {}) => {
    if (w && dirty().length && !confirm('Perubahan saldo awal belum disimpan dan akan hilang. Lanjutkan?')) return;
    keepQs(patch);
    render(view);
  };
  $('#apply', view).onclick = () => apply();
  on($('#presets', view), 'click', 'button', (e, b) => {
    const y = +today.slice(0, 4);
    const m = { m: [`${today.slice(0, 7)}-01`, today], y: [`${y}-01-01`, today], py: [`${y - 1}-01-01`, `${y - 1}-12-31`],
      // quarters of the current year
      q1: [`${y}-01-01`, `${y}-03-31`], q2: [`${y}-04-01`, `${y}-06-30`], q3: [`${y}-07-01`, `${y}-09-30`], q4: [`${y}-10-01`, `${y}-12-31`] }[b.dataset.p];
    apply({ from: m[0], to: m[1] });
  });
  view.querySelector('#ob-t').addEventListener('click', (e) => {
    const b = e.target.closest('[data-toggle]');
    if (!b) return;
    const id = +b.dataset.toggle, open = collapsed.has(id);
    if (open) collapsed.delete(id); else collapsed.add(id);
    localStorage.setItem(foldKey, JSON.stringify([...collapsed]));
    b.textContent = open ? '▾' : '▸';
    b.setAttribute('aria-expanded', String(open));
    b.title = `${open ? 'Sembunyikan' : 'Tampilkan'} akun di bawah ${byIdAll.get(id).name}`;
    filter();
  });
  view.querySelector('#ob-t').addEventListener('input', (e) => { if (e.target.classList.contains('ob-in')) { recalc(); if ($('#nz', view).checked) filter(); } });
  view.querySelector('#ob-t').addEventListener('focusout', (e) => {   // tidy the typed number
    if (e.target.classList.contains('ob-in') && e.target.value.trim()) e.target.value = show(toMinor(e.target.value));
  });
  if (w) $('#ob-cancel', view).onclick = () => render(view);
  if (can.write()) $('#ob-up', view).onclick = () => uploadDialog();
  // Upload check: the file's Trial Balance (Saldo Awal, Debit, Kredit, Saldo Akhir) next to this one, per account.
  // Nothing is booked; Mutasi = Debit − Kredit on the account's normal side.
  function showCheck(r) {
    const mv = r.mode === 'tb';
    const file = new Map((mv ? r.check : r.rows.map((x) => ({ ...x, opening: x.opening_balance }))).map((x) => [x.account_id, x]));
    const list = [];
    for (const a of accts) {
      const t = mvBy.get(a.code) || { opening: 0, debit: 0, credit: 0 };
      const so = atGoLive && !areaFilter ? a.opening_balance || 0 : sg(a) * t.opening;
      const sd = t.debit - (t.adj_debit || 0), sc = t.credit - (t.adj_credit || 0), sm = sg(a) * (sd - sc);
      const f = file.get(a.id);
      if (!f && !(mv && (so || sd || sc))) continue;
      const fx = f || { opening: 0, debit: 0, credit: 0, mutation: 0, closing: 0, missing: true };
      const x = { a, f: fx, s: { open: so, d: sd, c: sc, mut: sm, end: so + sm } };
      x.dOpen = fx.opening - so;
      x.dD = mv ? fx.debit - sd : 0;
      x.dC = mv ? fx.credit - sc : 0;
      x.dMut = mv ? fx.mutation - sm : 0;
      x.dEnd = mv ? fx.closing - (so + sm) : 0;
      x.bad = !!(x.dOpen || x.dD || x.dC || x.dEnd);
      list.push(x);
    }
    const bad = list.filter((x) => x.bad), missing = list.filter((x) => x.f.missing);
    const cnt = (k) => list.filter((x) => x[k]).length;
    const per = `${esc(fmtDate(p.from))} – ${esc(fmtDate(p.to))}${p.ba ? ` · BA ${esc(p.ba)}` : ''}${p.seg ? ` · Segment ${esc(p.seg)}` : ''}${p.branch ? ' · branch terpilih' : ''}${p.cc ? ' · cost center terpilih' : ''}`;
    const cell = (v, cls = '') => `<td class="num${cls}">${v ? fmt(v) : '<span class="dim">0</span>'}</td>`;
    const dcell = (v) => `<td class="num${v ? ' ob-cmp-bad' : ''}">${v ? fmt(v) : '<span class="dim">0</span>'}</td>`;
    const body = (only) => (only ? bad : list).map((x) => `<tr><td class="mono nw"><a href="#/coa?q=${encodeURIComponent(x.a.code)}">${esc(x.a.code)}</a></td>
      <td>${esc(x.a.name)}${x.f.missing ? ' <span class="badge b-draft" title="Ada saldo / transaksi di sistem, tidak ada di file">tidak ada di file</span>' : ''}</td>
      ${cell(x.f.opening)}${mv ? `${cell(x.f.debit)}${cell(x.f.credit)}${cell(x.f.mutation)}<td class="num" ${x.f.closing_given || x.f.missing ? '' : 'title="Saldo Akhir tidak diisi di file: dihitung Saldo Awal + Mutasi"'}>${x.f.closing ? fmt(x.f.closing) : '<span class="dim">0</span>'}${x.f.closing_given || x.f.missing ? '' : ' <span class="dim">*</span>'}</td>` : ''}
      ${cell(x.s.open, ' ob-cmp-sys')}${mv ? `${cell(x.s.d, ' ob-cmp-sys')}${cell(x.s.c, ' ob-cmp-sys')}${cell(x.s.mut, ' ob-cmp-sys')}${cell(x.s.end, ' ob-cmp-sys')}` : ''}
      ${dcell(x.dOpen)}${mv ? `${dcell(x.dD)}${dcell(x.dC)}${dcell(x.dMut)}${dcell(x.dEnd)}` : ''}
      <td>${x.bad ? '<span class="badge b-rejected">Selisih</span>' : '<span class="badge b-posted">Cocok</span>'}</td></tr>`).join('')
      || `<tr><td colspan="${mv ? 18 : 6}" class="empty">Tidak ada selisih.</td></tr>`;
    const n5 = mv ? 5 : 1;
    const sum = (k, g) => list.reduce((t, x) => t + g(x)[k], 0);
    const el = $('#ob-cmp', view);
    el.innerHTML = `<div class="card no-print" style="margin-bottom:12px">
      <div class="card-head"><h3>Hasil cek upload Trial Balance</h3><span class="sub">${esc(r.filename)} · dibandingkan dengan Trial Balance ${per}</span>
        <div class="right"><label class="inline"><input type="checkbox" id="cmp-only" checked> Hanya yang selisih</label>
          <button class="btn btn-sm" id="cmp-xls">⬇ Excel</button><button class="btn btn-sm" id="cmp-x">✕ Tutup</button></div></div>
      ${bad.length
        ? `<div class="alert err">⚠ ${bad.length} dari ${list.length} akun berbeda dengan sistem — Saldo Awal ${cnt('dOpen')} akun${mv ? `, Debit ${cnt('dD')}, Kredit ${cnt('dC')}, Saldo Akhir ${cnt('dEnd')}` : ''}${missing.length ? `; ${missing.length} akun ada di sistem tetapi tidak ada di file` : ''}.</div>`
        : `<div class="alert ok">✓ Semua ${list.length} akun cocok dengan sistem (Saldo Awal${mv ? ', Debit, Kredit, Mutasi dan Saldo Akhir' : ''}).</div>`}
      ${r.warnings?.length ? `<div class="alert warn"><div>⚠ ${r.warnings.length} baris di file: Saldo Akhir ≠ Saldo Awal + Mutasi (Debit − Kredit). File tetap diproses; kolom Saldo Akhir file memakai angka di file.
        <details><summary>Lihat baris</summary><ul class="ob-issues">${r.warnings.map((x) => `<li>Baris ${esc(x.row)} — ${esc(x.error)}</li>`).join('')}</ul></details></div></div>` : ''}
      <div class="dim small" style="margin-bottom:6px">Mutasi = Debit − Kredit di sisi Normal Balance (dihitung otomatis). Sistem: Debit / Kredit = transaksi sebelum Adjustment; Saldo Awal sistem = ${atGoLive && !areaFilter ? 'saldo awal yang sudah tersimpan' : `saldo per ${esc(fmtDate(p.from))}`}.
        Angka Debit / Kredit dari file tidak dibukukan.${w && r.rows.length ? ' Saldo Awal dari file sudah diisikan ke kolom Saldo Awal — klik <b>Save</b> untuk menyimpan.' : ''} * = Saldo Akhir tidak ada di file, dihitung.</div>
      <div class="table-wrap" style="max-height:420px"><table class="t dense" id="cmp-t"><thead>
        <tr><th rowspan="2">Chart of Account</th><th rowspan="2">Akun</th><th colspan="${n5}" class="ob-cmp-h">File</th><th colspan="${n5}" class="ob-cmp-h ob-cmp-sys">Sistem (catatan.id)</th><th colspan="${n5}" class="ob-cmp-h">Selisih (File − Sistem)</th><th rowspan="2">Status</th></tr>
        <tr>${[0, 1, 2].map((i) => (mv ? ['Saldo Awal', 'Debit', 'Kredit', 'Mutasi', 'Saldo Akhir'] : ['Saldo Awal']).map((l) => `<th class="num${i === 1 ? ' ob-cmp-sys' : ''}">${l}</th>`).join('')).join('')}</tr></thead>
        <tbody></tbody>
        <tfoot><tr><th colspan="2">Total (${list.length} akun)</th>${[['opening', (x) => x.f], ...(mv ? [['debit', (x) => x.f], ['credit', (x) => x.f], ['mutation', (x) => x.f], ['closing', (x) => x.f]] : []),
          ['open', (x) => x.s], ...(mv ? [['d', (x) => x.s], ['c', (x) => x.s], ['mut', (x) => x.s], ['end', (x) => x.s]] : []),
          ['dOpen', (x) => x], ...(mv ? [['dD', (x) => x], ['dC', (x) => x], ['dMut', (x) => x], ['dEnd', (x) => x]] : [])].map(([k, g]) => `<th class="num">${fmt(sum(k, g))}</th>`).join('')}<th></th></tr></tfoot></table></div></div>`;
    const tb_ = $('#cmp-t', el);
    const paint = () => { tb_.tBodies[0].innerHTML = body($('#cmp-only', el).checked); };
    paint();
    resizableColumns(tb_, 'ob-cmp');
    $('#cmp-only', el).onchange = paint;
    $('#cmp-x', el).onclick = () => { el.innerHTML = ''; };
    $('#cmp-xls', el).onclick = () => exportXlsx(`Cek-Trial-Balance-${p.from}-${p.to}`, [{
      name: 'Cek Trial Balance', title: `Cek upload Trial Balance — ${co.name}`, subtitle: `${r.filename} · Trial Balance ${p.from} s.d. ${p.to}`,
      columns: [{ label: 'Chart of Account' }, { label: 'Akun', width: 42 },
        ...['File', 'Sistem', 'Selisih'].flatMap((g) => (mv ? ['Saldo Awal', 'Debit', 'Kredit', 'Mutasi', 'Saldo Akhir'] : ['Saldo Awal']).map((l) => ({ label: `${g} ${l} (Rp)`, type: 'money' }))),
        { label: 'Status' }],
      rows: list.map((x) => [x.a.code, x.a.name, x.f.opening, ...(mv ? [x.f.debit, x.f.credit, x.f.mutation, x.f.closing] : []),
        x.s.open, ...(mv ? [x.s.d, x.s.c, x.s.mut, x.s.end] : []), x.dOpen, ...(mv ? [x.dD, x.dC, x.dMut, x.dEnd] : []),
        x.f.missing ? 'Tidak ada di file' : x.bad ? 'Selisih' : 'Cocok']),
    }]);
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  // Upload Excel: fills the Saldo Awal inputs from the file; the user checks the totals and clicks Save.
  function uploadDialog() {
    modal({
      title: 'Upload Trial Balance dari Excel', wide: true,
      body: `${w ? '' : `<div class="alert info">Saldo Awal tidak bisa diisi pada tampilan ini (${data.opening_locked ? 'saldo awal terkunci' : !atGoLive ? `From setelah go-live ${esc(fmtDate(co.go_live_date))}` : 'filter branch / business area / segment / cost center aktif'}), jadi file hanya <b>dicek</b> terhadap Trial Balance ini.</div>`}
        <p class="muted"><b>Format Trial Balance:</b> kolom <b>Chart of Account</b>, <b>Saldo Awal</b>, <b>Debit</b>, <b>Kredit</b> dan (opsional) <b>Saldo Akhir</b> periode
        ${esc(fmtDate(p.from))} – ${esc(fmtDate(p.to))}. <b>Mutasi</b> dihitung sendiri dari Debit − Kredit. Debit / Kredit / Saldo Akhir hanya dicek
        terhadap catatan.id per akun (hasilnya tampil di atas tabel), tidak dibukukan; Saldo Akhir yang tidak sama dengan Saldo Awal + Mutasi diberi peringatan.</p>
        <p class="muted"><b>Hanya saldo awal:</b> kolom <b>Chart of Account</b> dan <b>Saldo Awal (Rp)</b> di sisi Normal Balance
        (atau kolom <b>Debit (Rp)</b> dan <b>Kredit (Rp)</b>). Kolom <b>Business Area</b> dan <b>Segment</b> opsional: akun yang sama boleh
        muncul di beberapa baris dengan Business Area / Segment berbeda, saldo awal akun = jumlahnya. Angka dari file masuk ke kolom Saldo Awal;
        periksa total lalu klik <b>Save</b>. Bila ada baris yang salah, file ditolak seluruhnya.</p>
        <p><a id="ob-tpl">⬇ Download template</a> (berisi semua akun dan saldo awal saat ini)</p>
        <label class="inline" style="margin-bottom:10px"><input type="checkbox" id="ob-zero"> Akun yang tidak ada di file dikosongkan (saldo 0)</label>
        <div class="dropzone" id="dz">Tarik file .xlsx atau .csv ke sini, atau klik untuk memilih<input type="file" id="file" accept=".xlsx,.csv" class="hidden"></div>
        <div id="imp-res" style="margin-top:12px"></div>`,
      foot: '<button class="btn" data-close>Tutup</button>',
      onOpen: (el, close) => {
        $('#ob-tpl', el).onclick = () => download(`/api/c/${state.cid}/opening/import-template`);
        const dz = $('#dz', el), inp = $('#file', el);
        dz.onclick = () => inp.click();
        dz.ondragover = (e) => { e.preventDefault(); dz.classList.add('over'); };
        dz.ondragleave = () => dz.classList.remove('over');
        const send = async (file) => {
          dz.classList.remove('over');
          $('#imp-res', el).innerHTML = '<div class="empty">Membaca file…</div>';
          try {
            const r = await capi('/opening/import', { method: 'POST', body: { filename: file.name, data: await fileToBase64(file) } });
            if (r.errors.length) {
              $('#imp-res', el).innerHTML = `<div class="alert err">✕ File ditolak — ${r.errors.length} kesalahan. Tidak ada angka yang diisi.</div>
                <div class="table-wrap"><table class="t"><thead><tr><th>Baris</th><th>Kesalahan</th></tr></thead><tbody>${r.errors.map((x) => `<tr><td>${esc(x.row)}</td><td>${esc(x.error)}</td></tr>`).join('')}</tbody></table></div>`;
              return;
            }
            const checkOnly = r.mode === 'tb' || !w;
            if (!r.rows.length && !(r.check || []).length) { $('#imp-res', el).innerHTML = '<div class="alert err">Tidak ada angka di file.</div>'; return; }
            if (!w) { close(); showCheck(r); toast(`${r.filename} dicek — lihat hasilnya di atas tabel`, 'ok'); return; }
            uplFile = r.filename;
            upl.clear();
            uplAreas.clear();
            const inFile = new Set();
            for (const x of r.rows) {
              const i = trOf.get(x.account_id)?.querySelector('.ob-in');
              if (!i) continue;
              i.value = show(x.opening_balance);
              upl.set(x.account_id, x.opening_balance);
              uplAreas.set(x.account_id, x.areas || []);
              inFile.add(x.account_id);
            }
            const nAreas = r.rows.filter((x) => x.areas?.length).length;
            if ($('#ob-zero', el).checked) {
              for (const a of accts) {
                const i = trOf.get(a.id).querySelector('.ob-in');
                if (i && !inFile.has(a.id) && (i.value || a.opening_balance)) { i.value = ''; upl.set(a.id, 0); }
              }
            }
            recalc();
            filter();
            close();
            if (checkOnly) showCheck(r);
            toast(`${inFile.size} akun terisi dari ${r.filename}${nAreas ? ` (${nAreas} akun dengan rincian Business Area / Segment)` : ''} — periksa lalu klik Save`, 'ok');
          } catch (err) { $('#imp-res', el).innerHTML = `<div class="alert err">${esc(err.message)}</div>`; }
        };
        dz.ondrop = (e) => { e.preventDefault(); if (e.dataTransfer.files[0]) send(e.dataTransfer.files[0]); };
        inp.onchange = () => inp.files[0] && send(inp.files[0]);
      },
    });
  }
  if (w) {
    $('#ob-save', view).onclick = async () => {
      const rowsToSave = dirty(), errs = [];
      $('#ob-save', view).disabled = true;
      for (const tr of rowsToSave) {
        const a = byId.get(+tr.dataset.id);
        const body = { opening_balance: String(rowVal(tr, 'opening_balance') / 100), opening_source: srcOf(a, tr), opening_source_ref: uplFile };
        // the file's split per Business Area / Segment goes with it (replaces the account's split; none = no split)
        if (body.opening_source === 'EXCEL' && uplAreas.has(a.id)) body.opening_areas = uplAreas.get(a.id).map((x) => ({ ...x, amount: String(x.amount / 100) }));
        if ((a.currency || 'IDR') !== 'IDR') body.opening_balance_fc = String(rowVal(tr, 'opening_balance_fc') / 100);
        try { await capi(`/accounts/${a.id}`, { method: 'PUT', body }); } catch (err) { errs.push(`${a.code}: ${err.message}`); }
      }
      if (errs.length) {
        $('#ob-err', view).innerHTML = errs.map(esc).join('<br>');
        toast(`${rowsToSave.length - errs.length} akun disimpan, ${errs.length} gagal`, 'err');
        return;
      }
      toast(`Saldo awal ${rowsToSave.length} akun disimpan`, 'ok');
      render(view);
    };
  }
  $('#pdf', view).onclick = printView;
  $('#xls', view).onclick = () => exportXlsx(`Trial-Balance-${p.from}-${p.to}`, [{
    name: 'Trial Balance', title: `Trial Balance — ${co.name}`, subtitle: `Saldo awal per ${p.from} · Mutasi ${p.from} s.d. ${p.to}${p.ba ? ` · BA ${p.ba}` : ''}${p.seg ? ` · Segment ${p.seg}` : ''}`,
    columns: [{ label: 'Chart of Account' }, { label: 'Akun', width: 42 }, { label: 'Sub Akun', width: 30 }, { label: 'Business Area' }, { label: 'Segment', width: 18 }, { label: 'Normal Balance' },
      ...['Saldo Awal', 'Debit Transaksi', 'Kredit Transaksi', 'Mutasi Transaksi', 'Saldo Akhir Sebelum Adjustment', 'Adjustment Debit', 'Adjustment Kredit',
        'Saldo Akhir Setelah Adjustment', 'Eliminasi Debit', 'Eliminasi Kredit', 'Saldo Akhir Setelah Eliminasi'].map((l) => ({ label: `${l} (Rp)`, type: 'money' }))],
    rows: (() => {
      const v = compute((a) => a.opening_balance || 0);
      return all.filter((a) => !trOf.get(a.id).hidden).flatMap((a) => {
        const x = v.get(a.id), ar = areasOf(a), one_ = ar.length === 1 ? ar[0] : null;
        const splits = ar.length > 1 ? ar.map((y) => ({ cells: ['', `${'   '.repeat(a.level + 1)}↳ rincian`, '', y.business_area || '—', y.segment || '—', '', sg(a) * (y.opening || 0),
          y.debit, y.credit, sg(a) * (y.debit - y.credit), sg(a) * ((y.opening || 0) + y.debit - y.credit), '', '', '', '', '', ''] })) : [];
        return [{ cells: [a.code, `${'   '.repeat(a.level)}${a.name}`, a.sub_akun || '', one_ ? one_.business_area || '—' : '', one_ ? one_.segment || '—' : '', a.normal_balance === 'D' ? 'Debit' : 'Kredit', x.open, x.d, x.c, x.mut, x.end, x.ad, x.ac, x.endA, x.ed, x.ec, x.endE], style: a.is_header ? 'bold' : '' }, ...splits];
      });
    })(),
  }]);
}

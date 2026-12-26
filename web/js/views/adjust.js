import { reset, state, api, capi, esc, $, on, can, go, qs, setQs, modal, toast, errToast, confirmDialog, statusBadge, parseNum,
  fmtDate, todayStr, setCrumbs } from '../core.js';

// Two levels of correcting entries:
//   Adjustment (type AJ, scope ENTITY): kept in the company's own books, so it changes its GL, Trial Balance and statements
//               and is carried into the consolidation with the rest of that company's figures.
//   Eliminasi  (type EL, scope CONSOL): kept by the group parent at consolidation level only; it changes the
//               Consolidation worksheet and never the books of any single company.

const nf = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
const rp = (minor) => nf.format((minor || 0) / 100);
const STATUSES = [['', 'Semua (kecuali void)'], ['DRAFT', 'Draft'], ['SUBMITTED', 'Submitted'], ['POSTED', 'Posted'], ['REJECTED', 'Rejected'], ['VOID', 'Void']];
const crumbs = (label) => setCrumbs(state.companies.find((c) => c.id === state.cid)?.code || '', label);

function periodFilters(p) {
  return `<div class="filters">
    <label>Status<select id="f-st">${STATUSES.map(([k, l]) => `<option value="${k}" ${k === p.status ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <label>From<input type="date" id="f-from" value="${p.from}"></label><label>To<input type="date" id="f-to" value="${p.to}"></label>
    <button class="btn btn-primary" id="apply">Apply</button></div>`;
}
const readFilters = (view) => ({ status: $('#f-st', view).value, from: $('#f-from', view).value, to: $('#f-to', view).value });
const qsParams = (p, extra) => new URLSearchParams(Object.entries({ ...extra, status: p.status, from: p.from, to: p.to, size: 500 }).filter(([, v]) => v));

// ================================================================ ADJUSTMENT
export async function renderAdjustment(view) {
  reset(view);
  crumbs('Adjustment');
  const q = qs(), co = state.lookups.company, today = todayStr();
  const p = { status: q.get('status') || '', from: q.get('from') || `${today.slice(0, 4)}-01-01`, to: q.get('to') || today };
  const r = await capi(`/journals?${qsParams(p, { type: 'AJ' })}`);
  view.innerHTML = `
  <div class="page-head"><div><h1>Adjustment</h1><div class="sub">Jurnal penyesuaian <b>level perusahaan</b> · ${esc(co.code)} · ${esc(co.name)}</div></div>
    <div class="actions">${can.write() ? '<button class="btn btn-gold" id="new">+ Input Adjustment</button>' : ''}</div></div>
  <div class="alert info"><div><b>Adjustment</b> dicatat di buku ${esc(co.name)} sendiri (tipe jurnal <b>AJ</b>): mengubah General Ledger, Trial Balance dan
    Laporan Keuangan perusahaan ini, lalu ikut terbawa ke konsolidasi. Penyesuaian yang hanya berlaku di laporan konsolidasian grup dicatat di
    <a href="#/elimination">Eliminasi</a>. Adjustment mengikuti alur persetujuan jurnal biasa (Draft → Submit → Approve &amp; post).</div></div>
  ${periodFilters(p)}
  <div class="table-wrap"><table class="t" id="adj-t"><thead><tr><th>Tanggal</th><th>Nomor</th><th data-w="40">Keterangan</th><th>Referensi</th>
    <th class="num">Total (Rp)</th><th>Status</th><th>Dibuat oleh</th></tr></thead><tbody>
    ${r.items.map((j) => `<tr class="clickable" data-id="${j.id}"><td>${fmtDate(j.date)}</td><td class="mono">${esc(j.number)}</td><td>${esc(j.description)}</td>
      <td>${esc(j.reference || '')}</td><td class="num">${rp(j.total)}</td><td>${statusBadge(j.status)}</td><td class="small">${esc(j.created_by_name || '')}</td></tr>`).join('')
      || '<tr><td colspan="7" class="empty">Belum ada adjustment pada periode ini.</td></tr>'}</tbody>
    <tfoot><tr><th colspan="4">${r.total} adjustment</th><th class="num">${rp(r.sum)}</th><th colspan="2"></th></tr></tfoot></table></div>`;
  $('#new', view)?.addEventListener('click', () => go('#/journals/new?type=AJ'));
  $('#apply', view).onclick = () => { setQs(readFilters(view)); renderAdjustment(view); };
  on($('#adj-t', view), 'click', 'tr[data-id]', (e, tr) => go(`#/journals/${tr.dataset.id}`));
}

// ================================================================ ELIMINASI
export async function renderElimination(view) {
  reset(view);
  crumbs('Eliminasi');
  const q = qs(), today = todayStr();
  let g;
  try { g = await api('/api/consolidation/group'); } catch (err) {
    view.innerHTML = `<div class="page-head"><div><h1>Eliminasi</h1><div class="sub">Jurnal eliminasi level konsolidasian</div></div></div>
      <div class="alert info">${esc(err.message)} Atur Status Perusahaan di Master Data Perusahaan (Entitas Anak dari perusahaan induk) agar grup konsolidasi terbentuk.</div>`;
    return;
  }
  const pid = g.parent_id, parent = g.entities.find((e) => e.id === pid);
  const mine = state.companies.some((c) => c.id === pid);             // the user can open the parent's books
  const w = can.write() && mine;
  const p = { status: q.get('status') || '', from: q.get('from') || `${today.slice(0, 4)}-01-01`, to: q.get('to') || today };
  const [r, cons, lk] = await Promise.all([
    mine ? api(`/api/c/${pid}/journals?${qsParams(p, { scope: 'CONSOL', type: 'EL' })}`) : Promise.resolve({ items: [], total: 0, sum: 0 }),
    api(`/api/consolidation?parent=${pid}&as_of=${p.to}`).catch(() => null),
    mine ? api(`/api/c/${pid}/lookups`) : Promise.resolve(null),
  ]);
  const auto = (cons?.eliminations || []).filter((e) => !e.manual);
  const accts = (lk?.accounts || []).filter((a) => !a.is_header && a.is_active);
  const acctBy = new Map(accts.map((a) => [a.code, a]));
  const act = (j) => {
    const b = [];
    if (w && ['DRAFT', 'REJECTED'].includes(j.status)) b.push(['edit', '✎ Edit'], ['submit', 'Submit'], ['void', 'Void']);
    if (can.approve() && mine && j.status === 'SUBMITTED') b.push(['approve', '✓ Approve'], ['reject', '✕ Reject']);
    if (w && j.status === 'POSTED') b.push(['reverse', '↺ Reverse']);
    return b.map(([k, l]) => `<button class="btn btn-sm ${k === 'void' || k === 'reject' ? 'btn-danger' : k === 'approve' ? 'btn-good' : ''}" data-act="${k}" data-id="${j.id}">${l}</button>`).join(' ');
  };
  view.innerHTML = `
  <div class="page-head"><div><h1>Eliminasi</h1><div class="sub">Jurnal eliminasi <b>level konsolidasian</b> · grup ${g.entities.map((e) => esc(e.code)).join(' + ')}</div></div>
    <div class="actions">${w ? '<button class="btn btn-gold" id="new">+ Input Eliminasi</button>' : ''}<a class="btn" href="#/consolidation?as_of=${p.to}">⧉ Consolidation</a></div></div>
  <div class="alert info"><div><b>Eliminasi</b> hanya berlaku di laporan konsolidasian (tipe jurnal <b>EL</b>, disimpan di perusahaan induk
    ${esc(parent ? `${parent.code} · ${parent.name}` : '')}): mengubah worksheet Consolidation dan <b>tidak</b> mengubah buku, Trial Balance maupun laporan
    perusahaan mana pun. Eliminasi yang sudah di-posting dipakai pada konsolidasi per tanggal di tahun buku yang sama (1 Jan s.d. tanggal konsolidasi).
    Penyesuaian di buku satu perusahaan dicatat di <a href="#/adjustment">Adjustment</a>.</div></div>
  ${mine ? '' : '<div class="alert warn">Anda tidak punya akses ke perusahaan induk grup, jadi eliminasi manual tidak dapat dilihat atau diinput.</div>'}
  <div class="card" style="margin-bottom:16px"><div class="card-head"><h3>Eliminasi otomatis</h3>
    <span class="sub">Dihitung sistem dari akun antar-perusahaan (tipe akun IC_*, investasi pada entitas anak) per ${fmtDate(p.to)}</span></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Eliminasi</th><th>Debit</th><th>Kredit</th><th class="num">Jumlah (Rp)</th></tr></thead><tbody>
    ${auto.map((e) => `<tr><td>${esc(e.label)}</td><td>${esc(e.debit)}</td><td>${esc(e.credit)}</td><td class="num">${rp(e.amount)}</td></tr>`).join('')
      || '<tr><td colspan="4" class="empty">Tidak ada saldo antar-perusahaan yang dieliminasi otomatis.</td></tr>'}</tbody></table></div>
    ${(cons?.exceptions || []).map((x) => `<div class="alert warn" style="margin-top:10px">⚠ ${esc(x)}</div>`).join('')}</div>
  <div class="card"><div class="card-head"><h3>Jurnal eliminasi manual</h3><span class="sub">Diinput di sini, mengikuti alur persetujuan (Draft → Submit → Approve &amp; post)</span></div>
    ${periodFilters(p)}
    <div class="table-wrap"><table class="t" id="el-t"><thead><tr><th>Tanggal</th><th>Nomor</th><th data-w="40">Keterangan</th><th>Referensi</th>
      <th class="num">Total (Rp)</th><th>Status</th><th class="num">Aksi</th></tr></thead><tbody>
      ${r.items.map((j) => `<tr data-id="${j.id}"><td>${fmtDate(j.date)}</td><td class="mono"><a data-show="${j.id}" title="Lihat baris jurnal">${esc(j.number)}</a></td><td>${esc(j.description)}</td>
        <td>${esc(j.reference || '')}</td><td class="num">${rp(j.total)}</td><td>${statusBadge(j.status)}</td><td class="num nw">${act(j)}</td></tr>
        <tr class="el-lines" data-of="${j.id}" hidden><td></td><td colspan="6"></td></tr>`).join('')
        || '<tr><td colspan="7" class="empty">Belum ada jurnal eliminasi manual pada periode ini.</td></tr>'}</tbody>
      <tfoot><tr><th colspan="4">${r.total} jurnal eliminasi</th><th class="num">${rp(r.sum)}</th><th colspan="2"></th></tr></tfoot></table></div></div>`;
  $('#apply', view).onclick = () => { setQs(readFilters(view)); renderElimination(view); };
  $('#new', view)?.addEventListener('click', () => editor(null));
  const jApi = (path, opts) => api(`/api/c/${pid}/journals${path}`, opts);
  on($('#el-t', view), 'click', '[data-show]', async (e, a) => {
    const tr = view.querySelector(`tr.el-lines[data-of="${a.dataset.show}"]`);
    if (!tr.hidden) { tr.hidden = true; return; }
    const j = await jApi(`/${a.dataset.show}`);
    tr.cells[1].innerHTML = `<table class="t dense"><thead><tr><th>Akun</th><th>Keterangan</th><th class="num">Debit</th><th class="num">Kredit</th></tr></thead><tbody>
      ${j.lines.map((l) => `<tr><td><span class="mono">${esc(l.account_code)}</span> ${esc(l.account_name)}</td><td class="small">${esc(l.description || '')}</td>
        <td class="num">${l.debit ? rp(l.debit) : ''}</td><td class="num">${l.credit ? rp(l.credit) : ''}</td></tr>`).join('')}</tbody></table>
      ${j.reject_reason ? `<div class="alert err" style="margin-top:6px">Ditolak: ${esc(j.reject_reason)}</div>` : ''}`;
    tr.hidden = false;
  });
  on($('#el-t', view), 'click', '[data-act]', async (e, b) => {
    const id = b.dataset.id, k = b.dataset.act;
    try {
      if (k === 'edit') { editor(await jApi(`/${id}`)); return; }
      let body = {};
      if (k === 'void' && !(await confirmDialog('Void jurnal eliminasi', 'Jurnal draft ini akan dibatalkan (status VOID).', { okText: 'Void', danger: true }))) return;
      if (k === 'reject') { const reason = await confirmDialog('Tolak jurnal eliminasi', 'Alasan penolakan wajib diisi.', { okText: 'Reject', danger: true, input: 'Alasan' }); if (!reason) return; body = { reason }; }
      if (k === 'reverse') {
        if (!(await confirmDialog('Reverse jurnal eliminasi', 'Dibuat jurnal eliminasi balik (draft) dengan tanggal hari ini; submit dan approve untuk membatalkan efeknya di konsolidasi.', { okText: 'Reverse' }))) return;
        body = { date: todayStr() };
      }
      await jApi(`/${id}/${k}`, { method: 'POST', body });
      toast({ submit: 'Disubmit', approve: 'Disetujui & diposting', reject: 'Ditolak', void: 'Di-void', reverse: 'Jurnal balik dibuat (draft)' }[k], 'ok');
      renderElimination(view);
    } catch (err) { errToast(err); }
  });

  // ---- input / edit form (lines on the parent's Chart of Accounts: the one COA every company uses)
  function editor(j) {
    const lineRow = (l = {}) => `<tr><td><input class="el-acct mono" list="el-accts" value="${esc(l.account_code || '')}" placeholder="Kode akun" autocomplete="off"><div class="small dim el-aname">${esc(l.account_name || '')}</div></td>
      <td><input class="el-desc" value="${esc(l.description || '')}" placeholder="Keterangan baris"></td>
      <td><input class="num el-d" value="${l.debit ? rp(l.debit) : ''}" placeholder="0"></td><td><input class="num el-c" value="${l.credit ? rp(l.credit) : ''}" placeholder="0"></td>
      <td><button type="button" class="btn btn-sm btn-danger" data-del title="Hapus baris">✕</button></td></tr>`;
    const lines = j ? j.lines : [{}, {}];
    modal({
      title: j ? `Edit eliminasi · ${j.number}` : 'Input Eliminasi (level konsolidasian)', wide: true,
      body: `<form id="el-f" class="form-grid">
        <label>Tanggal<input type="date" name="date" value="${j?.date || p.to}" required></label>
        <label class="span2">Keterangan<input name="description" value="${esc(j?.description || '')}" required placeholder="mis. Eliminasi penjualan antar-perusahaan Q4"></label>
        <label>Referensi<input name="reference" value="${esc(j?.reference || '')}" placeholder="opsional"></label></form>
        <datalist id="el-accts">${accts.map((a) => `<option value="${esc(a.code)}">${esc(a.name)}</option>`).join('')}</datalist>
        <div class="table-wrap" style="margin-top:10px"><table class="t dense" id="el-lines"><thead><tr><th style="width:220px">Akun</th><th>Keterangan</th><th class="num" style="width:150px">Debit (Rp)</th><th class="num" style="width:150px">Kredit (Rp)</th><th></th></tr></thead>
          <tbody>${lines.map(lineRow).join('')}</tbody>
          <tfoot><tr><th colspan="2"><button type="button" class="btn btn-sm" id="el-add">+ Tambah baris</button></th><th class="num" id="el-td"></th><th class="num" id="el-tc"></th><th></th></tr></tfoot></table></div>
        <div id="el-bal" class="small" style="margin-top:6px"></div><div class="form-error" id="el-err"></div>`,
      foot: `<button class="btn" data-close>Batal</button><button class="btn" id="el-save">💾 Simpan draft</button><button class="btn btn-gold" id="el-submit">Simpan &amp; submit</button>`,
      onOpen: (el, close) => {
        const tb = $('#el-lines tbody', el);
        const read = () => [...tb.querySelectorAll('tr')].map((tr) => ({ code: tr.querySelector('.el-acct').value.trim(), description: tr.querySelector('.el-desc').value.trim(),
          debit: parseNum(tr.querySelector('.el-d').value), credit: parseNum(tr.querySelector('.el-c').value) }));
        const recalc = () => {
          const ls = read(), d = ls.reduce((s, l) => s + Math.round(l.debit * 100), 0), c = ls.reduce((s, l) => s + Math.round(l.credit * 100), 0);
          $('#el-td', el).textContent = rp(d); $('#el-tc', el).textContent = rp(c);
          $('#el-bal', el).innerHTML = d === c && d ? '<span style="color:var(--good-text)">✓ Seimbang</span>' : `<span class="neg">Selisih debit − kredit: ${rp(d - c)}</span>`;
        };
        tb.addEventListener('input', (e) => {
          if (e.target.classList.contains('el-acct')) { const a = acctBy.get(e.target.value.trim()); e.target.nextElementSibling.textContent = a ? a.name : (e.target.value ? 'akun tidak ditemukan' : ''); }
          recalc();
        });
        tb.addEventListener('focusout', (e) => { if (e.target.matches('.el-d, .el-c') && e.target.value.trim()) e.target.value = rp(Math.round(parseNum(e.target.value) * 100)); });
        on(tb, 'click', '[data-del]', (e, b) => { if (tb.rows.length > 2) { b.closest('tr').remove(); recalc(); } });
        $('#el-add', el).onclick = () => { tb.insertAdjacentHTML('beforeend', lineRow()); tb.lastElementChild.querySelector('.el-acct').focus(); };
        recalc();
        const save = async (submit) => {
          const f = Object.fromEntries(new FormData($('#el-f', el)));
          const ls = read().filter((l) => l.code || l.debit || l.credit);
          const bad = ls.find((l) => !acctBy.has(l.code));
          if (bad) { $('#el-err', el).textContent = `Akun ${bad.code || '(kosong)'} tidak ada di Chart of Accounts perusahaan induk (atau akun header / tidak aktif).`; return; }
          const body = { ...f, journal_type: 'EL', scope: 'CONSOL', submit,
            lines: ls.map((l) => ({ account_id: acctBy.get(l.code).id, description: l.description, debit: l.debit, credit: l.credit })) };
          try {
            await jApi(j ? `/${j.id}` : '', { method: j ? 'PUT' : 'POST', body });
            close(); toast(submit ? 'Eliminasi disimpan & disubmit' : 'Eliminasi disimpan sebagai draft', 'ok'); renderElimination(view);
          } catch (err) { $('#el-err', el).textContent = err.message; }
        };
        $('#el-save', el).onclick = () => save(false);
        $('#el-submit', el).onclick = () => save(true);
      },
    });
  }
}

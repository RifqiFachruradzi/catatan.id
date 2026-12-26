import { reset, state, api, capi, esc, $, on, can, modal, formData, toast, errToast, options, confirmDialog, setCrumbs, parseNum } from '../core.js';

const FRAMEWORKS = ['SAK Indonesia (PSAK)', 'SAK EP (Entitas Privat)', 'SAK EMKM', 'SAK Syariah'];
const DIMS = {
  branches: { title: 'Cabang (Branches)', one: 'cabang', sub: 'Dimensi pelaporan per cabang, dengan Business Area (BA) dan Segment',
    ph: ['mis. JKT', 'mis. Head Office - DKI Jakarta'] },
  cost_centers: { title: 'Pusat Biaya (Cost Centers)', one: 'pusat biaya', sub: 'Dimensi analitis per baris jurnal' },
};
const PROVINCES = ['Aceh', 'Sumatera Utara', 'Sumatera Barat', 'Riau', 'Kepulauan Riau', 'Jambi', 'Sumatera Selatan', 'Kepulauan Bangka Belitung', 'Bengkulu', 'Lampung', 'DKI Jakarta', 'Jawa Barat', 'Banten', 'Jawa Tengah', 'DI Yogyakarta', 'Jawa Timur', 'Bali', 'Nusa Tenggara Barat', 'Nusa Tenggara Timur', 'Kalimantan Barat', 'Kalimantan Tengah', 'Kalimantan Selatan', 'Kalimantan Timur', 'Kalimantan Utara', 'Sulawesi Utara', 'Gorontalo', 'Sulawesi Tengah', 'Sulawesi Barat', 'Sulawesi Selatan', 'Sulawesi Tenggara', 'Maluku', 'Maluku Utara', 'Papua', 'Papua Barat', 'Papua Barat Daya', 'Papua Tengah', 'Papua Pegunungan', 'Papua Selatan'];
const LEGAL_FORMS = ['PT', 'CV', 'Firma', 'Koperasi', 'Yayasan', 'Perorangan'];
const STATUS = [
  ['PARENT', 'Induk Perusahaan'],
  ['SUBSIDIARY_DIRECT', 'Entitas Anak Langsung / Direct Ownership'],
  ['SUBSIDIARY_INDIRECT', 'Entitas Anak Tidak Langsung / Indirect Ownership'],
  ['ASSOCIATE', 'Entitas Asosiasi / Associate'],
];
const statusOf = (co) => co.entity_status || (co.parent_id ? 'SUBSIDIARY_DIRECT' : 'PARENT');
// who may be the owner for each status (same rules as the server)
const ownerChoices = (status) => state.companies.filter((x) => x.id !== state.cid && ({
  SUBSIDIARY_DIRECT: (s) => s === 'PARENT', SUBSIDIARY_INDIRECT: (s) => s === 'SUBSIDIARY_DIRECT', ASSOCIATE: (s) => s !== 'ASSOCIATE',
}[status] || (() => false))(statusOf(x)));
const OWNER_LABEL = { SUBSIDIARY_DIRECT: 'Induk perusahaan', SUBSIDIARY_INDIRECT: 'Dimiliki melalui (entitas anak langsung)', ASSOCIATE: 'Investor' };
const PROFILE = [
  { k: 'company_code', label: 'Company Code', req: true, mono: true, hint: '4 digit sesuai level status: 1xxx Induk, 2xxx Entitas Anak Langsung, 3xxx Entitas Anak Tidak Langsung, 4xxx Entitas Asosiasi' },
  { k: 'name', label: 'Nama Badan Hukum', req: true },
  { k: 'legal_form', label: 'Bentuk Badan Hukum', opts: () => LEGAL_FORMS.map((x) => [x, x]) },
  { k: 'code', label: 'Kode Perusahaan', req: true, hint: '2–10 huruf/angka, unik', upper: true },
  { k: 'npwp', label: 'NPWP', hint: '15 atau 16 digit' },
  { k: 'sak_framework', label: 'Standar Akuntansi', req: true, opts: () => FRAMEWORKS.map((x) => [x, x]) },
  { k: 'functional_currency', label: 'Mata Uang fungsional', req: true, opts: () => state.lookups.currencies.map((x) => [x.code, `${x.code} · ${x.name}`]),
    hint: 'Hanya dapat diubah sebelum ada jurnal' },
  { k: 'founding_date', label: 'Tanggal Pendirian', type: 'date', hint: 'Sesuai akta pendirian' },
  { k: 'akta_notaris', label: 'Notaris', group: ['akta_nomor', 'akta_tanggal'], groupLabel: 'Akta Pendirian', cols: '1fr 1fr', span: 2, hint: 'mis. Dr. Budi Santoso, S.H., M.Kn.' },
  { k: 'akta_nomor', label: 'Nomor', inGroup: true, hint: 'mis. 15' },
  { k: 'akta_tanggal', label: 'Tanggal', type: 'date', inGroup: true },
  { k: 'sk_menteri_nomor', label: 'No.', group: ['sk_menteri_tanggal'], groupLabel: 'Menteri Kehakiman dan Hak Asasi Manusia Republik Indonesia', cols: '1fr 1fr', span: 2,
    hint: 'mis. AHU-0012345.AH.01.01.Tahun 2012' },
  { k: 'sk_menteri_tanggal', label: 'Tanggal', type: 'date', inGroup: true },
  { k: 'address', label: 'Alamat Utama' },
  { k: 'rt', label: 'RT', hint: '1–3 digit, mis. 005', group: ['rw'], groupLabel: 'RT / RW' },
  { k: 'rw', label: 'RW', hint: '1–3 digit, mis. 012', inGroup: true },
  { k: 'kelurahan', label: 'Kelurahan', group: ['kecamatan', 'provinsi', 'kode_pos'], groupLabel: 'Wilayah', cols: '1fr 1fr' },
  { k: 'kecamatan', label: 'Kecamatan', inGroup: true },
  { k: 'provinsi', label: 'Provinsi', opts: () => PROVINCES.map((x) => [x, x]), inGroup: true },
  { k: 'kode_pos', label: 'Kode Pos', hint: '5 digit, mis. 12930', inGroup: true },
  { k: 'address_2', label: 'Alamat Domisili' },
  { k: 'business_activities', label: 'Kegiatan Usaha Utama', custom: true },
  { k: 'entity_status', label: 'Status Perusahaan', req: true, opts: () => STATUS },
  { k: 'parent_id', label: 'Induk perusahaan', dynamic: true },
];
// KBLI 2025 (Peraturan BPS No. 7 Tahun 2025): 1.559 kode 5 digit. KLU pajak wajib pajak badan = KBLI (PER-12/PJ/2022),
// jadi tidak ada kolom KLU terpisah.
let kbliCache = null;
const loadKbli = () => (kbliCache ||= fetch('/data/kbli2025.json').then((r) => r.json()).then((d) => ({ ...d, map: new Map(d.codes) })));
const kbliLine = (K, label, code) => (code ? `<div><b>${label} ${esc(code)}</b> · ${esc(K?.map.get(code) || 'kode tidak ada di KBLI 2025')}</div>` : '');
// ---- KBLI search: code prefix or every word of the title; all matches are listed (scrollable)
const kbliNorm = (x) => x.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
function kbliSearch(list, q) {
  q = kbliNorm(q.trim());
  if (!list || !q) return [];
  const codeQ = q.match(/^\d+/)?.[0] || '', words = q.slice(codeQ.length).split(/\s+/).filter(Boolean);
  return list.filter(([c, t]) => (!codeQ || c.startsWith(codeQ)) && words.every((w) => kbliNorm(t).includes(w)));
}
const kbliMark = (t, q) => {   // highlight the searched words in one pass over the plain title
  const ws = kbliNorm(q).replace(/^\d+/, '').split(/\s+/).filter((w) => w.length > 1).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (!ws.length) return esc(t);
  return t.split(new RegExp(`(${ws.join('|')})`, 'i')).map((part, i) => (i % 2 ? `<mark>${esc(part)}</mark>` : esc(part))).join('');
};

// ---- business activities: a list, the first one is the main activity (its KBLI is also the tax KLU utama)
const actTag = (i) => (i === 0 ? '<span class="badge b-closed">Utama</span>' : '');
const actTitles = (K, a) => `<div class="pf-kbli small">${kbliLine(K, 'KBLI', a.kbli)}</div>`;
const actView = (K, a, i) => `<div class="act-item"><div class="act-head small dim">Kegiatan ${i + 1} ${actTag(i)}</div>
  <div class="act-grid"><div><span class="pf-sub small dim">Uraian</span>${a.uraian ? esc(a.uraian) : '<span class="dim">—</span>'}</div>
  <div><span class="pf-sub small dim">KBLI</span><span class="mono">${esc(a.kbli || '—')}</span></div></div>${actTitles(K, a)}</div>`;
const actEdit = (K, a, i, n) => `<div class="act-item" data-i="${i}"><div class="act-head small dim">Kegiatan ${i + 1} ${actTag(i)}<span class="spacer"></span>
    ${i > 0 ? '<button type="button" class="btn btn-sm" data-act-main title="Jadikan kegiatan usaha utama">★ Jadikan utama</button>' : ''}
    ${n > 1 ? '<button type="button" class="btn btn-sm btn-danger" data-act-del title="Hapus kegiatan ini">✕</button>' : ''}</div>
  <div class="act-grid-edit"><label><span class="pf-sub small dim">Uraian</span><input class="act-in" data-a="uraian" value="${esc(a.uraian || '')}" maxlength="300" placeholder="mis. Perdagangan besar komputer"></label>
  <label><span class="pf-sub small dim">KBLI</span><input class="act-in kbli-search" data-a="kbli" autocomplete="off" spellcheck="false" value="${esc(a.kbli || '')}" placeholder="Ketik kode atau nama kegiatan"></label></div>
  ${actTitles(K, a)}</div>`;
function activitiesRow(f, c, K) {
  const acts = c.business_activities || [];
  return `<div class="pf-row" data-k="${f.k}">
    <div class="pf-label">${esc(f.label)}</div>
    <div class="pf-val"><div class="pf-show act-list">${acts.length ? acts.map((a, i) => actView(K, a, i)).join('') : '<span class="dim">—</span>'}</div>
      <div class="act-edit"><div class="act-list" id="act-list"></div>
        <button type="button" class="btn btn-sm" id="act-add">+ Tambah kegiatan usaha</button>
        <div class="pf-hint small dim">Ketik kode atau nama kegiatan untuk mencari di ${esc(K?.version || 'KBLI 2025')} (${esc(K?.basis || 'Peraturan BPS Nomor 7 Tahun 2025')}).
        Kegiatan pertama adalah kegiatan usaha utama; KBLI-nya sekaligus menjadi KLU utama untuk pajak, karena KLU wajib pajak badan memakai KBLI (PER-12/PJ/2022).</div></div></div>
  </div>`;
}
const rawValue = (f, c) => (f.k === 'entity_status' ? statusOf(c) : c[f.k] === null || c[f.k] === undefined ? '' : String(c[f.k]));
function displayValue(f, c) {
  const v = rawValue(f, c);
  if (!v) return '';
  if (f.k === 'entity_status') return STATUS.find(([k]) => k === v)?.[1] || v;
  if (f.k === 'parent_id') { const p = state.companies.find((x) => x.id === +v); return p ? `${p.code} · ${p.name}` : v; }
  if (f.type === 'date') return new Date(`${v}T00:00:00`).toLocaleDateString('id-ID', { day: '2-digit', month: 'long', year: 'numeric' });
  if (f.k === 'functional_currency') { const x = state.lookups.currencies.find((y) => y.code === v); return x ? `${v} · ${x.name}` : v; }
  return v;
}
const ownerOptions = (status, v) => ownerChoices(status).map((x) => `<option value="${x.id}" ${String(x.id) === v ? 'selected' : ''}>${esc(x.code)} · ${esc(x.name)}</option>`).join('');
function fieldCell(f, c) {
  const v = rawValue(f, c), shown = displayValue(f, c);
  let input;
  if (f.k === 'parent_id') input = `<select class="pf-input" data-f="${f.k}"><option value="">—</option>${ownerOptions(statusOf(c), v)}</select>`;
  else if (f.opts) {
    input = `<select class="pf-input" data-f="${f.k}">${!v && !f.req ? '<option value="" selected>—</option>' : ''}${f.opts().map(([val, lab]) => `<option value="${esc(val)}" ${val === v ? 'selected' : ''}>${esc(lab)}</option>`).join('')}${v && !f.opts().some(([val]) => val === v) ? `<option value="${esc(v)}" selected>${esc(v)}</option>` : ''}</select>`;
  } else input = `<input class="pf-input${f.mono ? ' mono' : ''}" data-f="${f.k}" type="${f.type || 'text'}" value="${esc(v)}" ${f.upper ? 'style="text-transform:uppercase"' : ''} placeholder="${esc(f.mono ? 'mis. 1000' : f.hint || '')}" ${f.mono ? 'inputmode="numeric" maxlength="4"' : ''}>`;
  return `<span class="pf-show ${v ? '' : 'dim'}">${v ? esc(shown) : '—'}</span>${input}${f.hint ? `<div class="pf-hint small dim">${esc(f.hint)}</div>` : ''}`;
}
function fieldRow(f, c, K) {
  if (f.inGroup) return '';
  if (f.custom) return activitiesRow(f, c, K);
  if (f.group) {   // several short fields side by side in one row (RT / RW, akta, SK)
    const fs = [f, ...f.group.map((k) => PROFILE.find((x) => x.k === k))];
    return `<div class="pf-row" data-k="${f.k}">
    <div class="pf-label">${esc(f.groupLabel)}</div>
    <div class="pf-val pf-pair" style="grid-template-columns:${f.cols || `repeat(${fs.length}, 1fr)`}">${fs.map((x) => `<div ${x.span ? `style="grid-column: span ${x.span}"` : ''}><span class="pf-sub small dim">${esc(x.label)}</span>${fieldCell(x, c)}</div>`).join('')}</div>
  </div>`;
  }
  const hidden = f.k === 'parent_id' && statusOf(c) === 'PARENT';
  const label = f.k === 'parent_id' ? (OWNER_LABEL[statusOf(c)] || 'Induk perusahaan') : f.label;
  return `<div class="pf-row" data-k="${f.k}" ${hidden ? 'hidden' : ''}>
    <div class="pf-label">${esc(label)}${f.req ? ' <span class="pf-req" title="Wajib">*</span>' : ''}</div>
    <div class="pf-val">${fieldCell(f, c)}</div>
  </div>`;
}
const rateFmt = (v) => new Intl.NumberFormat('id-ID', { maximumFractionDigits: 6 }).format(v);

export async function render(view) {
  reset(view);
  const L = state.lookups;
  const c = L.company;
  const admin = can.admin();
  const K = await loadKbli().catch(() => null);
  setCrumbs(state.companies.find((x) => x.id === state.cid)?.code || '', 'Master Data Perusahaan');
  const actions = (attrs, name) => (admin ? `<td class="row-actions nw"><button class="btn btn-sm" data-edit ${attrs} title="Edit ${esc(name)}">✎ Edit</button>
    <button class="btn btn-sm btn-danger" data-del ${attrs} title="Delete ${esc(name)}">🗑 Delete</button></td>` : '');
  const dimCard = (table) => `<div class="card"><div class="card-head"><h3>${DIMS[table].title}</h3><span class="sub">${DIMS[table].sub}</span>
      <div class="right">${admin ? `<button class="btn btn-sm btn-gold" data-add="${table}">+ Add</button>` : ''}</div></div>
    <div class="table-wrap"><table class="t"><thead><tr>${table === 'branches' ? '<th>Kode</th><th>BA</th><th>Nama</th><th>Segment</th>' : '<th>Kode</th><th>Nama</th>'}${admin ? '<th class="num">Aksi</th>' : ''}</tr></thead><tbody>
    ${L[table].map((b) => `<tr><td class="mono">${esc(b.code)}</td>${table === 'branches' ? `<td class="mono">${esc(b.business_area || '')}</td>` : ''}<td>${esc(b.name)}</td>${table === 'branches' ? `<td>${esc(b.segment || '')}</td>` : ''}${actions(`data-t="${table}" data-id="${b.id}"`, b.code)}</tr>`).join('')
      || `<tr><td colspan="${table === 'branches' ? 5 : 3}" class="empty">Belum ada ${DIMS[table].one}.</td></tr>`}</tbody></table></div></div>`;

  view.innerHTML = `
  <div class="page-head"><div><h1>Master Data Perusahaan</h1><div class="sub">Profil perusahaan, cabang, pusat biaya, mata uang dan pos laporan keuangan yang dipakai semua modul</div></div></div>
  ${admin ? '' : '<div class="alert info">Hanya admin yang dapat menambah, mengubah atau menghapus master data. Anda dalam mode lihat saja.</div>'}
  <div class="grid g2">
    <div class="card" id="company-card"><div class="card-head"><h3>Profil Perusahaan</h3><span class="sub">Dipakai di laporan keuangan, CaLK, pajak dan konsolidasi</span>
      <div class="right">${admin ? '<button type="button" class="btn btn-sm" id="cf-edit">✎ Edit</button>' : ''}</div></div>
      <div class="pf-list">${PROFILE.map((f) => fieldRow(f, c, K)).join('')}</div>
      <div class="form-error" id="cf-err"></div>
      <div class="row hidden" id="cf-save-row" style="margin-top:14px"><span class="spacer"></span><button type="button" class="btn" id="cf-cancel">✕ Cancel</button><button type="button" class="btn btn-gold" id="cf-save">💾 Save</button></div>
    </div>
    <div class="stack">${dimCard('branches')}${dimCard('cost_centers')}</div>
    <div class="card"><div class="card-head"><h3>Mata Uang &amp; Kurs Default</h3><span class="sub">Kurs ke IDR; setiap jurnal dapat memakai kurs transaksinya sendiri</span>
      <div class="right">${admin ? '<button class="btn btn-sm btn-gold" data-add="currencies">+ Add</button>' : ''}</div></div>
      <div class="table-wrap"><table class="t"><thead><tr><th>Kode</th><th>Nama</th><th class="num">Kurs (IDR)</th>${admin ? '<th class="num">Aksi</th>' : ''}</tr></thead><tbody>
      ${L.currencies.map((x) => `<tr><td class="mono">${esc(x.code)}</td><td>${esc(x.name)}${x.code === 'IDR' ? ' <span class="badge b-closed">Fungsional</span>' : ''}</td><td class="num">${rateFmt(x.rate)}</td>
        ${admin ? (x.code === 'IDR' ? '<td class="num dim small">—</td>' : actions(`data-t="currencies" data-id="${x.code}"`, x.code)) : ''}</tr>`).join('')}
      </tbody></table></div></div>
    <div class="card"><div class="card-head"><h3>Pos Laporan Keuangan</h3><span class="sub">Target pemetaan COA → Neraca / Laba Rugi, dengan nomor catatan CaLK</span></div>
      <div class="table-wrap tall" style="max-height:360px"><table class="t"><thead><tr><th>Laporan</th><th>Bagian</th><th>Pos</th><th>Catatan</th></tr></thead><tbody>
      ${L.fs_lines.map((f) => `<tr><td>${f.statement}</td><td>${f.section}</td><td>${esc(f.label)} <span class="dim">· ${esc(f.label_en)}</span></td><td>${f.note_no ? `<span class="note-ref">${f.note_no}</span>` : ''}</td></tr>`).join('')}
      </tbody></table></div></div>
  </div>
  ${admin ? `<div class="card danger-zone"><div class="card-head"><h3>Delete Profil Perusahaan</h3>
      <span class="sub">Mengarsipkan ${esc(c.code)} · ${esc(c.name)}: perusahaan hilang dari semua menu dan dari konsolidasi</span></div>
    <div class="row"><div class="small dim" style="max-width:820px">Jurnal, lampiran dan jejak audit <b>tetap disimpan</b> (kewajiban penyimpanan catatan 10 tahun, UU KUP); tidak ada data akuntansi yang dihapus permanen.
      Tidak dapat dilakukan bila perusahaan masih menjadi induk/investor perusahaan lain, masih ada jurnal draft atau menunggu persetujuan, atau ini satu-satunya perusahaan aktif.</div>
      <span class="spacer"></span><button type="button" class="btn btn-danger" id="co-delete">🗑 Delete Profil Perusahaan</button></div></div>` : ''}`;

  const reload = async () => { state.lookups = await capi('/lookups'); render(view); };

  // ---- company profile: one Edit button -> every field editable -> Save / Cancel
  const card = $('#company-card', view);
  const rowEl = (k) => card.querySelector(`.pf-row[data-k="${k}"]`);
  const input = (k) => card.querySelector(`.pf-input[data-f="${k}"]`);
  const syncOwner = () => {   // the owner field follows the chosen status
    const st = input('entity_status').value, r = rowEl('parent_id'), sel = input('parent_id'), cur = sel.value;
    r.hidden = st === 'PARENT';
    r.querySelector('.pf-label').firstChild.textContent = OWNER_LABEL[st] || 'Induk perusahaan';
    sel.innerHTML = `<option value="">— pilih —</option>${ownerOptions(st, cur)}`;
  };
  const eb = $('#cf-edit', view);
  if (eb) eb.onclick = () => {
    card.classList.add('editing-all');
    card.querySelectorAll('.pf-row').forEach((r) => r.classList.add('editing'));
    $('#cf-save-row', view).classList.remove('hidden'); eb.hidden = true;
    syncOwner();
    input('name').focus();
  };
  if (admin) input('entity_status').addEventListener('change', syncOwner);
  // Company Code follows the level of the status: a new status gets the next free code of its series
  const CODE_LEVEL = { PARENT: '1', SUBSIDIARY_DIRECT: '2', SUBSIDIARY_INDIRECT: '3', ASSOCIATE: '4' };
  if (admin) input('entity_status').addEventListener('change', async () => {
    const st = input('entity_status').value, cc = input('company_code');
    if (st === statusOf(c) && cc.value === (c.company_code || '')) return;
    if (st === statusOf(c)) { cc.value = c.company_code || ''; return; }
    if (cc.value.startsWith(CODE_LEVEL[st])) return;
    try { cc.value = (await api(`/api/companies/${state.cid}/next-code?status=${st}`)).company_code; } catch (err) { errToast(err); }
  });
  // business activities editor: the KBLI title updates as the code is typed
  const actList = $('#act-list', view);
  const readAct = (it) => Object.fromEntries([...it.querySelectorAll('.act-in')].map((x) => [x.dataset.a, x.value.trim()]));
  const readActs = () => [...actList.querySelectorAll('.act-item')].map(readAct);
  const drawActs = (acts) => { actList.innerHTML = acts.map((a, i) => actEdit(K, a, i, acts.length)).join(''); };
  if (admin) {
    drawActs((c.business_activities || []).length ? c.business_activities : [{}]);
    $('#act-add', view).onclick = () => { drawActs([...readActs(), {}]); actList.querySelector('.act-item:last-child [data-a=uraian]').focus(); };
    actList.addEventListener('click', (e) => {
      const b = e.target.closest('[data-act-main],[data-act-del]'); if (!b) return;
      const acts = readActs(), i = +b.closest('.act-item').dataset.i;
      const [a] = acts.splice(i, 1);
      if (b.hasAttribute('data-act-main')) acts.unshift(a);
      drawActs(acts.length ? acts : [{}]);
    });
    const refreshTitles = (it) => { it.querySelector('.pf-kbli').innerHTML = kbliLine(K, 'KBLI', readAct(it).kbli); };
    const setCode = (inp, code) => { inp.value = code; refreshTitles(inp.closest('.act-item')); };
    // the result list: one panel per editor, under the field being typed in
    const pop = document.createElement('div');
    pop.className = 'kbli-pop'; pop.hidden = true;
    let popFor = null, popSel = -1;
    const closePop = () => { pop.hidden = true; popFor = null; };
    const openPop = (inp) => {
      if (!K) return;
      const hits = kbliSearch(K.codes, inp.value);
      popFor = inp; popSel = hits.length ? 0 : -1;
      const it = inp.closest('.act-item');
      if (pop.parentNode !== it) it.appendChild(pop);
      pop.style.top = `${inp.offsetTop + inp.offsetHeight + 4}px`;
      pop.innerHTML = `<div class="kbli-pop-head small dim">${inp.value.trim() ? `${hits.length} hasil di ${esc(K.version)}` : `Ketik kode (mis. 465) atau nama kegiatan (mis. komputer) · ${K.codes.length} kode ${esc(K.version)}`}</div>
        ${hits.map(([c, t], j) => `<div class="kbli-opt ${j === 0 ? 'sel' : ''}" data-code="${c}"><span class="mono">${c}</span><span>${kbliMark(t, inp.value)}</span></div>`).join('')
          || (inp.value.trim() ? '<div class="kbli-empty small dim">Tidak ada kode yang cocok.</div>' : '')}`;
      pop.hidden = false;
    };
    const moveSel = (d) => {
      const opts = pop.querySelectorAll('.kbli-opt'); if (!opts.length) return;
      opts[popSel]?.classList.remove('sel');
      popSel = (popSel + d + opts.length) % opts.length;
      opts[popSel].classList.add('sel'); opts[popSel].scrollIntoView({ block: 'nearest' });
    };
    pop.addEventListener('mousedown', (e) => {   // mousedown keeps the focus in the field
      const o = e.target.closest('.kbli-opt'); e.preventDefault();
      if (o && popFor) { setCode(popFor, o.dataset.code); closePop(); }
    });
    actList.addEventListener('input', (e) => {
      const it = e.target.closest('.act-item'); if (!it) return;
      if (e.target.classList.contains('kbli-search')) {
        const v = e.target.value.trim();
        if (/^\d{5}$/.test(v) && K?.map.has(v)) setCode(e.target, v);
        openPop(e.target);
      }
      refreshTitles(it);
    });
    actList.addEventListener('focusin', (e) => { if (e.target.classList.contains('kbli-search')) openPop(e.target); });
    actList.addEventListener('focusout', (e) => { if (e.target === popFor) setTimeout(() => { if (document.activeElement !== popFor) closePop(); }, 120); });
    actList.addEventListener('keydown', (e) => {
      if (!e.target.classList.contains('kbli-search') || pop.hidden) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); moveSel(e.key === 'ArrowDown' ? 1 : -1); }
      else if (e.key === 'Enter') {
        e.preventDefault();
        const o = pop.querySelectorAll('.kbli-opt')[popSel];
        if (o) { setCode(e.target, o.dataset.code); closePop(); }
      } else if (e.key === 'Escape') closePop();
    });
  }
  $('#cf-cancel', view).onclick = () => render(view);
  $('#cf-save', view).onclick = async () => {
    const changes = {};
    PROFILE.forEach((f) => { if (f.custom) return; const v = input(f.k).value; if (v !== rawValue(f, c)) changes[f.k] = v === '' ? null : v; });
    const norm = (list) => list.map((a) => ({ uraian: a.uraian || null, kbli: a.kbli || null })).filter((a) => a.uraian || a.kbli);
    const acts = norm(readActs());
    if (JSON.stringify(acts) !== JSON.stringify(norm(c.business_activities || []))) changes.business_activities = acts;
    if (changes.entity_status === 'PARENT') changes.parent_id = null;
    const st = input('entity_status').value, cc = input('company_code').value.trim();
    if (!/^[1-9]\d{3}$/.test(cc)) { $('#cf-err', view).textContent = 'Company Code harus 4 digit angka, mis. 1000.'; return; }
    if (cc[0] !== CODE_LEVEL[st]) {
      $('#cf-err', view).textContent = `Company Code untuk ${STATUS.find(([k]) => k === st)[1]} harus di seri ${CODE_LEVEL[st]}000–${CODE_LEVEL[st]}999 (1xxx Induk, 2xxx Entitas Anak Langsung, 3xxx Entitas Anak Tidak Langsung, 4xxx Entitas Asosiasi).`;
      return;
    }
    const seen = new Set();
    for (const [i, a] of (changes.business_activities || []).entries()) {
      if (a.kbli && K && !K.map.has(a.kbli)) { $('#cf-err', view).textContent = `Kegiatan ${i + 1}: kode KBLI ${a.kbli} tidak terdapat dalam KBLI 2025 (5 digit). Pilih dari daftar.`; return; }
      if (!a.uraian && !a.kbli) { $('#cf-err', view).textContent = `Kegiatan ${i + 1}: isi uraian atau kode KBLI.`; return; }
      if (a.kbli && seen.has(a.kbli)) { $('#cf-err', view).textContent = `KBLI ${a.kbli} tercantum lebih dari sekali.`; return; }
      seen.add(a.kbli);
    }
    if (!Object.keys(changes).length) { render(view); return; }
    try {
      await api(`/api/companies/${state.cid}`, { method: 'PUT', body: changes });
      const me = await api('/api/me'); state.companies = me.companies;
      const opt = document.querySelector(`#company-select option[value="${state.cid}"]`), co = me.companies.find((x) => x.id === state.cid);
      if (opt && co) opt.textContent = `${co.company_code ? `${co.company_code} · ` : ''}${co.name}`;
      toast('Profil perusahaan disimpan', 'ok'); await reload();
    } catch (err) { $('#cf-err', view).textContent = err.message; }
  };
  const del = $('#co-delete', view);
  if (del) del.onclick = async () => {
    const code = await confirmDialog(`Delete Profil Perusahaan ${c.code}`,
      `${c.name} akan diarsipkan dan hilang dari semua menu. Jurnal dan jejak audit tetap disimpan. Ketik kode perusahaan (${c.code}) untuk konfirmasi.`,
      { okText: 'Delete Profil Perusahaan', danger: true, input: `Kode perusahaan (${c.code})` });
    if (!code) return;
    try {
      const r = await api(`/api/companies/${state.cid}`, { method: 'DELETE', body: { confirm: code } });
      toast(`${c.code} diarsipkan · ${r.journals_kept} jurnal tetap tersimpan`, 'ok');
      localStorage.removeItem('cid');
      history.replaceState(null, '', '#/dashboard');   // no hashchange: avoid a request that the reload would cut off
      setTimeout(() => location.reload(), 600);
    } catch (err) { errToast(err); }
  };

  // ---- add / edit (modal with Save)
  const openForm = (table, rec) => {
    const isCur = table === 'currencies';
    const what = isCur ? 'mata uang' : DIMS[table].one;
    modal({
      title: `${rec ? 'Edit' : 'Tambah'} ${what}${rec ? ` · ${rec.code}` : ''}`,
      body: `<form id="md-form" class="form-grid">
        <label>Kode<input name="code" value="${esc(rec?.code || '')}" required maxlength="${isCur ? 3 : 12}" ${isCur && rec ? 'disabled title="Kode ISO mata uang tidak dapat diubah"' : ''} ${isCur ? 'placeholder="mis. SGD" style="text-transform:uppercase"' : DIMS[table]?.ph ? `placeholder="${DIMS[table].ph[0]}" style="text-transform:uppercase"` : ''}></label>
        <label class="span2">Nama<input name="name" value="${esc(rec?.name || '')}" required ${DIMS[table]?.ph ? `placeholder="${DIMS[table].ph[1]}"` : ''}></label>
        ${table === 'branches' ? `<label>Business Area (BA)<input name="business_area" value="${esc(rec?.business_area || '')}" maxlength="12" placeholder="mis. 1100"></label>
        <label class="span2">Segment<input name="segment" value="${esc(rec?.segment || '')}" maxlength="60" list="seg-list" placeholder="Pilih atau ketik segment baru, mis. Rental"></label>
        <datalist id="seg-list">${[...new Set(['Rental', 'Juru Mudi', 'Logistik', 'Used Cars', ...L.branches.map((b) => b.segment).filter(Boolean)])].sort().map((x) => `<option value="${esc(x)}">`).join('')}</datalist>` : ''}
        ${isCur ? `<label>Kurs default ke IDR<input name="rate" class="num" value="${rec ? String(rec.rate).replace('.', ',') : ''}" required></label>` : ''}
      </form>${rec && !isCur ? '<div class="dim small">Mengubah kode/nama tidak mengubah jurnal yang sudah ada; laporan akan menampilkan nama baru.</div>' : ''}
      <div class="form-error" id="md-err"></div>`,
      foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="md-save">💾 Save</button>',
      onOpen: (el, close) => {
        const save = async () => {
          const f = formData($('#md-form', el));
          if (isCur) f.rate = parseNum(f.rate);
          try {
            if (isCur) await api(rec ? `/api/currencies/${rec.code}` : '/api/currencies', { method: rec ? 'PUT' : 'POST', body: f });
            else await capi(rec ? `/${table}/${rec.id}` : `/${table}`, { method: rec ? 'PUT' : 'POST', body: f });
            close(); toast(`${what[0].toUpperCase()}${what.slice(1)} ${rec ? 'diperbarui' : 'ditambahkan'}`, 'ok'); reload();
          } catch (err) { $('#md-err', el).textContent = err.message; }
        };
        $('#md-save', el).onclick = save;
        $('#md-form', el).addEventListener('submit', (e) => { e.preventDefault(); save(); });
      },
    });
  };
  const find = (b) => (b.dataset.t === 'currencies' ? L.currencies.find((x) => x.code === b.dataset.id) : L[b.dataset.t].find((x) => x.id === +b.dataset.id));
  on(view, 'click', '[data-add]', (e, b) => openForm(b.dataset.add, null));
  on(view, 'click', '[data-edit]', (e, b) => openForm(b.dataset.t, find(b)));
  on(view, 'click', '[data-del]', async (e, b) => {
    const t = b.dataset.t, rec = find(b);
    const what = t === 'currencies' ? 'mata uang' : DIMS[t].one;
    if (!(await confirmDialog(`Hapus ${what} ${rec.code}`, `${rec.code} · ${rec.name} akan dihapus. Data yang sudah dipakai di transaksi tidak dapat dihapus (jejak audit).`, { okText: 'Delete', danger: true }))) return;
    try {
      if (t === 'currencies') await api(`/api/currencies/${rec.code}`, { method: 'DELETE' });
      else await capi(`/${t}/${rec.id}`, { method: 'DELETE' });
      toast(`${rec.code} dihapus`, 'ok'); reload();
    } catch (err) { errToast(err); }
  });
}

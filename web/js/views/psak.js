// Accounting modules: PSAK 71 (expected credit loss on trade receivables), PSAK 73 (leases, lessee) and
// investments in subsidiaries / associates (PSAK 227 / 228). Every amount reaches the books through journals.
import {
  reset, state, capi, esc, $, money, fmtDate, todayStr, can, toast, errToast, modal, formData, options, setCrumbs,
  statusBadge, go, qs, setQs, checkBadge, resizableColumns, download, fileToBase64, fmtDateTime,
} from '../core.js';

const code = () => state.companies.find((c) => c.id === state.cid)?.code || '';
const accts = (filter) => (state.lookups.accounts || []).filter((a) => !a.is_header && a.is_active && (!filter || filter(a)));
const acctOpts = (filter, sel, empty = '— pilih akun —') => options(accts(filter), sel, { empty, label: (a) => `${a.code} · ${a.name}` });
const kpi = (label, val, foot, accent) => `<div class="kpi static" style="--kpi-accent:${accent}"><div class="lbl">${label}</div><div class="val">${val}</div><div class="foot">${foot || ''}</div></div>`;
const pctTxt = (v) => `${(+v).toLocaleString('id-ID', { maximumFractionDigits: 2 })}%`;
const jLink = (id, num, st) => (id ? `<a href="#/journals/${id}">${esc(num || `#${id}`)}</a> ${st ? statusBadge(st) : ''}` : '—');
const resize = (box, key) => box.querySelectorAll('table.t').forEach((t, n) => resizableColumns(t, `${key}:${n}`));
const head = (view, title, sub) => {
  view.innerHTML = `<div class="page-head"><div><h1>${title}</h1><div class="sub">${sub}</div></div><div class="actions" id="acts"></div></div><div id="box"></div>`;
  return $('#box', view);
};
function submitForm(el, close, path, method, build, after) {
  const f = $('form', el);
  const err = $('.form-error', el);
  $('#ok', el).onclick = async () => {
    err.textContent = '';
    try {
      const body = build(formData(f), f);
      const r = await capi(path, { method, body });
      close();
      after(r);
    } catch (e) { err.textContent = e.message; }
  };
}

// ================================================================ PSAK 71
export async function renderECL(view) {
  reset(view);
  setCrumbs(code(), 'PSAK 71 · Piutang Usaha');
  const box = head(view, 'PSAK 71 · Kerugian Kredit Ekspektasian (ECL) Piutang Usaha',
    'Pendekatan sederhana dengan matriks provisi: umur piutang × tarif kerugian historis, disesuaikan informasi forward-looking');
  const asOf = qs().get('as_of') || todayStr();
  const src = qs().get('src') || 'auto';
  const d = await capi(`/ecl?as_of=${asOf}&source=${src}`);
  $('#acts', view).innerHTML = can.write() ? `<button class="btn" id="upl">⇪ Upload data AR (Excel)</button><button class="btn" id="cfg">⚙ Pengaturan</button>
    <button class="btn btn-gold" id="run" ${d.ready && d.adjustment ? '' : 'disabled'}>Buat jurnal penyesuaian</button>` : '';
  const U = d.upload;
  const srcBar = U ? `<div class="alert ${d.source === 'UPLOAD' ? 'info' : 'warn'}" style="justify-content:space-between">
      <span>${d.source === 'UPLOAD' ? `Sumber data: <b>Upload Excel</b> — ${esc(U.filename || '')} · ${U.n} invoice · ${money(U.total)} · diupload ${fmtDateTime(U.created_at)}${U.created_by_name ? ` oleh ${esc(U.created_by_name)}` : ''}`
      : `Sumber data: <b>General Ledger</b>. Ada upload Excel untuk tanggal ini (${esc(U.filename || '')}) yang tidak dipakai.`}</span>
      <span class="seg"><button data-src="auto" class="${d.source === 'UPLOAD' ? 'on' : ''}">Upload Excel</button><button data-src="gl" class="${d.source === 'GL' ? 'on' : ''}">General Ledger</button></span>
      ${can.write() ? '<button class="btn btn-sm btn-ghost" id="upl-del">Hapus upload</button>' : ''}</div>`
    : '<div class="dim small" style="margin-bottom:10px">Sumber data: General Ledger (umur dihitung dari jurnal). Gunakan ⇪ Upload data AR bila daftar invoice terbuka ada di Excel.</div>';
  const A = d.accounts;
  const rc = d.reconciliation;
  box.innerHTML = `
  <div class="filters"><label>Per tanggal<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Apply</button>
    <span class="spacer"></span>${checkBadge(!rc.difference, d.source === 'UPLOAD' ? 'Data upload = General Ledger' : 'Umur piutang = General Ledger', `${d.source === 'UPLOAD' ? 'Data upload' : 'Umur piutang'} berbeda dengan GL ${money(rc.difference)}`)}</div>
  ${srcBar}
  ${d.ready ? '' : `<div class="alert warn">Lengkapi pengaturan: ${[!A.receivables.length && 'akun Piutang Usaha', !A.allowance && 'akun Cadangan Kerugian Penurunan Nilai (aset, saldo kredit)', !A.expense && 'akun Beban Kerugian Kredit'].filter(Boolean).join(', ')}. Klik ⚙ Pengaturan. Kalau akunnya belum ada, tambahkan dulu di Chart of Accounts.</div>`}
  <div class="kpis">
    ${kpi('Piutang usaha bruto', money(d.gross), `${A.receivables.length} akun · termin ${d.config.terms_days} hari`, 'var(--s1)')}
    ${kpi('Cadangan diperlukan (ECL)', money(d.required), `cakupan ${pctTxt(d.coverage)} dari piutang`, 'var(--s4)')}
    ${kpi('Cadangan saat ini', money(d.existing), d.allowance_pending ? `termasuk ${money(d.allowance_pending)} belum diposting` : (A.allowance ? `${esc(A.allowance.code)}` : 'akun belum dipilih'), 'var(--s3)')}
    ${kpi(d.adjustment >= 0 ? 'Penyesuaian (tambah cadangan)' : 'Penyesuaian (pemulihan)', money(Math.abs(d.adjustment)), d.adjustment ? 'jurnal AJ: beban ↔ cadangan' : 'sudah sesuai', 'var(--s2)')}
  </div>
  <div class="grid g2" style="margin-bottom:16px">
    <div class="card"><div class="card-head"><h3>Matriks provisi</h3><span class="sub">Forward-looking ${d.config.forward_pct >= 0 ? '+' : ''}${pctTxt(d.config.forward_pct)} atas tarif historis</span></div>
      <div class="table-wrap"><table class="t"><thead><tr><th>Umur (lewat jatuh tempo)</th><th class="num">Saldo piutang</th><th class="num">Tarif historis</th><th class="num">Tarif disesuaikan</th><th class="num">ECL</th></tr></thead><tbody>
      ${d.matrix.map((m) => `<tr><td>${esc(m.label)}</td><td class="num">${money(m.gross)}</td><td class="num">${pctTxt(m.rate)}</td><td class="num">${pctTxt(m.rate_adj)}</td><td class="num">${money(m.ecl)}</td></tr>`).join('')}
      </tbody><tfoot><tr class="total"><td>Total</td><td class="num">${money(d.gross)}</td><td></td><td class="num">${pctTxt(d.coverage)}</td><td class="num">${money(d.required)}</td></tr></tfoot></table></div></div>
    <div class="card"><div class="card-head"><h3>Rekonsiliasi & akun</h3></div>
      <table class="t"><tbody>
        <tr><td>Saldo Piutang Usaha di General Ledger</td><td class="num">${money(rc.gl)}</td></tr>
        <tr><td>${d.source === 'UPLOAD' ? 'Piutang menurut upload Excel' : 'Piutang yang diumurkan'}</td><td class="num">${money(d.gross)}</td></tr>
        <tr><td>Kelebihan bayar / uang muka pelanggan</td><td class="num">${money(-d.advance)}</td></tr>
        <tr class="subtotal"><td>Selisih</td><td class="num ${rc.difference ? 'ob-diff-bad' : ''}">${money(rc.difference)}</td></tr>
        <tr><td>Cadangan terposting${A.allowance ? ` (${esc(A.allowance.code)} ${esc(A.allowance.name)})` : ''}</td><td class="num">${money(d.allowance_posted)}</td></tr>
        <tr><td>Akun beban</td><td>${A.expense ? `${esc(A.expense.code)} ${esc(A.expense.name)}` : '—'}</td></tr>
      </tbody></table>
      <div class="dim small" style="margin-top:8px">Umur dihitung dari tanggal jurnal + termin; penerimaan melunasi piutang tertua lebih dulu (FIFO) per pelanggan. Saldo awal dianggap terbit sehari sebelum go-live.</div></div>
  </div>
  <div class="card" style="margin-bottom:16px"><div class="card-head"><h3>Rincian per pelanggan</h3></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Pelanggan</th><th>Akun</th>${d.matrix.map((m) => `<th class="num">${esc(m.label)}</th>`).join('')}<th class="num">Total</th><th class="num">ECL</th></tr></thead><tbody>
    ${d.customers.length ? d.customers.map((c) => `<tr><td>${esc(c.partner)}</td><td class="small">${esc(c.account)}</td>${d.matrix.map((m) => `<td class="num">${money(c[m.key])}</td>`).join('')}<td class="num"><b>${money(c.gross)}</b></td><td class="num">${money(c.ecl)}</td></tr>`).join('')
    : `<tr><td colspan="${d.matrix.length + 4}" class="dim">Belum ada piutang terbuka per ${fmtDate(asOf)}.</td></tr>`}</tbody></table></div></div>
  <div class="card"><div class="card-head"><h3>Riwayat jurnal ECL</h3></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Per tanggal</th><th class="num">Piutang</th><th class="num">ECL diperlukan</th><th class="num">Cadangan sebelumnya</th><th class="num">Penyesuaian</th><th>Jurnal</th></tr></thead><tbody>
    ${d.runs.length ? d.runs.map((r) => `<tr><td>${fmtDate(r.as_of)}</td><td class="num">${money(r.gross)}</td><td class="num">${money(r.required)}</td><td class="num">${money(r.existing)}</td><td class="num">${money(r.adjustment)}</td><td>${jLink(r.journal_id, r.number, r.status)}</td></tr>`).join('')
    : '<tr><td colspan="6" class="dim">Belum ada.</td></tr>'}</tbody></table></div></div>`;
  resize(box, 'ecl');
  $('#apply', box).onclick = () => { setQs({ as_of: $('#f-asof', box).value }); renderECL(view); };
  box.querySelectorAll('[data-src]').forEach((b) => { b.onclick = () => { setQs({ src: b.dataset.src === 'auto' ? '' : 'gl' }); renderECL(view); }; });
  if (!can.write()) return;
  $('#upl', view).onclick = () => eclUpload(asOf, () => { setQs({ src: '' }); renderECL(view); });
  const del = $('#upl-del', box);
  if (del) {
    del.onclick = async () => {
      try { await capi('/ecl/upload', { method: 'DELETE', body: { as_of: asOf } }); toast('Upload dihapus', 'ok'); renderECL(view); } catch (e) { errToast(e); }
    };
  }
  $('#cfg', view).onclick = () => eclConfig(d, () => renderECL(view));
  $('#run', view).onclick = () => {
    modal({
      title: 'Buat jurnal penyesuaian PSAK 71',
      body: `<p>${d.adjustment > 0 ? `Dr Beban kerugian kredit / Cr Cadangan kerugian sebesar <b>${money(d.adjustment)}</b>` : `Dr Cadangan kerugian / Cr Beban (pemulihan) sebesar <b>${money(-d.adjustment)}</b>`}, tanggal ${fmtDate(asOf)} (jurnal Adjustment).</p>
        <form><label class="inline"><input type="checkbox" name="submit" checked> Ajukan untuk approval</label></form><div class="form-error"></div>`,
      foot: '<button class="btn" data-close>Batal</button><button class="btn btn-gold" id="ok">Buat jurnal</button>',
      onOpen: (el, close) => submitForm(el, close, '/ecl/run', 'POST', (b) => ({ as_of: asOf, submit: b.submit, source: src }),
        (r) => { toast('Jurnal ECL dibuat', 'ok'); go(`#/journals/${r.journal_id}`); }),
    });
  };
}

function eclUpload(asOf, done) {
  modal({
    title: 'Upload data AR (umur piutang) dari Excel', wide: true,
    body: `<p class="muted">Satu baris per invoice yang masih terbuka: <b>Kode / Nama Pelanggan</b>, <b>No. Invoice</b>, <b>Tanggal Invoice</b>,
      <b>Jatuh Tempo</b> dan <b>Sisa Piutang (Rp)</b>. Data ini dipakai untuk perhitungan ECL per tanggal di bawah, menggantikan umur piutang dari General Ledger.
      Kalau ada baris yang salah, file ditolak seluruhnya.</p>
      <p><a id="ecl-tpl">⬇ Download template</a> (berisi daftar pelanggan)</p>
      <label style="max-width:220px">Data per tanggal<input type="date" id="ecl-asof" value="${asOf}"></label>
      <div class="dropzone" id="dz" style="margin-top:10px">Tarik file .xlsx atau .csv ke sini, atau klik untuk memilih<input type="file" id="file" accept=".xlsx,.csv" class="hidden"></div>
      <div id="imp-res" style="margin-top:12px"></div>`,
    foot: '<button class="btn" data-close>Tutup</button>',
    onOpen: (el, close) => {
      $('#ecl-tpl', el).onclick = () => download(`/api/c/${state.cid}/ecl/upload-template`);
      const dz = $('#dz', el), inp = $('#file', el), res = $('#imp-res', el);
      dz.onclick = () => inp.click();
      dz.ondragover = (e) => { e.preventDefault(); dz.classList.add('over'); };
      dz.ondragleave = () => dz.classList.remove('over');
      const send = async (file) => {
        dz.classList.remove('over');
        res.innerHTML = '<div class="empty">Membaca file…</div>';
        const day = $('#ecl-asof', el).value;
        try {
          const r = await capi('/ecl/upload', { method: 'POST', body: { as_of: day, filename: file.name, data: await fileToBase64(file) } });
          close();
          toast(`${r.rows} invoice diupload · total ${money(r.total)} · ${r.matched_customers} cocok dengan master pelanggan`, 'ok');
          setQs({ as_of: day });
          done();
        } catch (e) {
          const det = e.data?.details || e.details;
          res.innerHTML = `<div class="alert err">✕ ${esc(e.message)}</div>${Array.isArray(det) && det.length ? `<div class="table-wrap"><table class="t"><thead><tr><th>Baris</th><th>Kesalahan</th></tr></thead><tbody>${det.map((x) => `<tr><td>${esc(x.row)}</td><td>${esc(x.error)}</td></tr>`).join('')}</tbody></table></div>` : ''}`;
        }
      };
      inp.onchange = () => inp.files[0] && send(inp.files[0]);
      dz.ondrop = (e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) send(f); };
    },
  });
}

function eclConfig(d, done) {
  const c = d.config;
  modal({
    title: 'Pengaturan PSAK 71', wide: true,
    body: `<form class="form-grid">
      <label class="full">Akun Piutang Usaha (bisa lebih dari satu, tahan Ctrl)<select name="recv" multiple size="6">${options(accts((a) => a.category === 'ASSET'), null, { label: (a) => `${a.code} · ${a.name}` })}</select></label>
      <label>Akun Cadangan Kerugian Penurunan Nilai<select name="allowance_account_id">${acctOpts((a) => a.category === 'ASSET', c.allowance_account_id)}</select></label>
      <label>Akun Beban Kerugian Kredit<select name="expense_account_id">${acctOpts((a) => ['OPEX', 'OTHER_EXPENSE', 'COGS'].includes(a.category), c.expense_account_id)}</select></label>
      <label>Termin pembayaran standar (hari)<input name="terms_days" class="num" value="${c.terms_days}"></label>
      <label>Penyesuaian forward-looking (%)<input name="forward_pct" class="num" value="${c.forward_pct}"><span class="dim small">mis. 10 = tarif historis × 1,10 karena prospek ekonomi memburuk</span></label>
      <fieldset class="full"><legend>Tarif kerugian historis per umur (%)</legend><div class="form-grid">
        ${d.matrix.map((m) => `<label>${esc(m.label)}<input name="rate_${m.key}" class="num" value="${c.rates[m.key]}"></label>`).join('')}</div></fieldset>
    </form><div class="form-error"></div>`,
    foot: '<button class="btn" data-close>Batal</button><button class="btn btn-gold" id="ok">Simpan</button>',
    onOpen: (el, close) => {
      const sel = $('select[name=recv]', el);
      [...sel.options].forEach((o) => { o.selected = c.receivable_account_ids.includes(+o.value); });
      submitForm(el, close, '/ecl/config', 'PUT', (b) => ({
        receivable_account_ids: [...sel.selectedOptions].map((o) => +o.value), allowance_account_id: b.allowance_account_id,
        expense_account_id: b.expense_account_id, terms_days: b.terms_days, forward_pct: b.forward_pct,
        rates: Object.fromEntries(d.matrix.map((m) => [m.key, b[`rate_${m.key}`]])),
      }), () => { toast('Pengaturan disimpan', 'ok'); done(); });
    },
  });
}

// ================================================================ PSAK 73
const FREQ = { 1: 'Bulanan', 3: 'Triwulanan', 6: 'Semesteran', 12: 'Tahunan' };
export async function renderLeases(view) {
  reset(view);
  setCrumbs(code(), 'PSAK 73 · Sewa');
  const box = head(view, 'PSAK 73 · Sewa (Penyewa)', 'Aset hak guna dan liabilitas sewa sebesar nilai kini pembayaran sewa · bunga efektif dan penyusutan garis lurus dijurnal bulanan');
  const asOf = qs().get('as_of') || todayStr();
  const d = await capi(`/leases?as_of=${asOf}`);
  $('#acts', view).innerHTML = can.write() ? '<button class="btn" id="runm">Jurnal bulanan</button><button class="btn btn-gold" id="add">+ Tambah sewa</button>' : '';
  const L = d.leases;
  const sum = (k) => L.reduce((t, x) => t + x[k], 0);
  const unbooked = L.reduce((t, x) => t + x.unbooked_months, 0);
  box.innerHTML = `
  <div class="filters"><label>Per tanggal<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Apply</button><span class="spacer"></span>
    ${checkBadge(!unbooked, 'Semua bulan sudah dijurnal', `${unbooked} bulan sewa belum dijurnal`)}</div>
  <div class="kpis">
    ${kpi('Aset hak guna (nilai buku)', money(sum('rou_nbv')), `${L.filter((x) => x.status === 'ACTIVE').length} sewa aktif`, 'var(--s1)')}
    ${kpi('Liabilitas sewa', money(sum('liability')), 'sesuai jadwal amortisasi', 'var(--s4)')}
    ${kpi('Jangka pendek', money(sum('current')), 'jatuh tempo ≤ 12 bulan', 'var(--s3)')}
    ${kpi('Jangka panjang', money(sum('non_current')), '> 12 bulan', 'var(--s2)')}
  </div>
  <div class="table-wrap"><table class="t"><thead><tr><th>Kode</th><th>Sewa / Lessor</th><th>Mulai</th><th class="num">Jangka</th><th class="num">Pembayaran</th><th class="num">IBR</th>
    <th class="num">Nilai kini awal</th><th class="num">NBV aset hak guna</th><th class="num">Liabilitas</th><th class="num">Jk. pendek</th><th class="num">Jk. panjang</th><th>Dijurnal s.d.</th></tr></thead><tbody>
  ${L.length ? L.map((x) => `<tr class="clickable" data-id="${x.id}"><td class="mono">${esc(x.code)}</td><td>${esc(x.name)}<div class="dim small">${esc(x.lessor || '')} · ${esc(x.rou_code)} / ${esc(x.liab_code)}</div></td>
    <td>${fmtDate(x.start_date)}</td><td class="num">${x.term_months} bln</td><td class="num">${money(x.payment)}<div class="dim small">${FREQ[x.frequency]} · ${x.timing === 'ADVANCE' ? 'di muka' : 'di belakang'}</div></td>
    <td class="num">${pctTxt(x.rate)}</td><td class="num">${money(x.pv)}</td><td class="num">${money(x.rou_nbv)}</td><td class="num">${money(x.liability)}</td><td class="num">${money(x.current)}</td><td class="num">${money(x.non_current)}</td>
    <td>${x.booked_through || '—'}${x.unbooked_months ? ` <span class="badge b-submitted">${x.unbooked_months} bln tertunda</span>` : ''}</td></tr>`).join('')
  : '<tr><td colspan="12" class="dim">Belum ada sewa. Sewa jangka pendek (≤ 12 bulan) dan aset bernilai rendah boleh langsung dibebankan (pengecualian PSAK 73).</td></tr>'}
  </tbody></table></div>`;
  resize(box, 'lease');
  $('#apply', box).onclick = () => { setQs({ as_of: $('#f-asof', box).value }); renderLeases(view); };
  box.querySelectorAll('tr[data-id]').forEach((tr) => { tr.onclick = () => leaseSchedule(+tr.dataset.id, () => renderLeases(view)); });
  if (!can.write()) return;
  $('#add', view).onclick = () => leaseForm(() => renderLeases(view));
  $('#runm', view).onclick = () => leaseRun(asOf, () => renderLeases(view));
}

function leaseForm(done) {
  const L = state.lookups;
  const byName = (re, cat) => accts((a) => a.category === cat && re.test(a.name))[0]?.id;
  modal({
    title: 'Tambah sewa (PSAK 73)', wide: true,
    body: `<form class="form-grid">
      <label>Kode<input name="code" required></label><label class="span2">Objek sewa<input name="name" placeholder="mis. Sewa gedung kantor Jakarta" required></label>
      <label>Lessor<input name="lessor"></label><label>Tanggal mulai<input type="date" name="start_date" value="${todayStr()}"></label>
      <label>Jangka waktu (bulan)<input name="term_months" class="num" value="36"></label>
      <label>Pembayaran per periode (Rp)<input name="payment" class="num"></label>
      <label>Frekuensi<select name="frequency">${Object.entries(FREQ).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
      <label>Waktu bayar<select name="timing"><option value="ADVANCE">Di muka (awal periode)</option><option value="ARREARS">Di belakang (akhir periode)</option></select></label>
      <label>Suku bunga pinjaman inkremental / IBR (% per tahun)<input name="rate" class="num" value="10"></label>
      <label>Biaya langsung awal (Rp)<input name="idc" class="num" value="0"></label>
      <label>Akun aset hak guna<select name="rou_account_id">${acctOpts((a) => a.category === 'ASSET', byName(/hak guna/i, 'ASSET'))}</select></label>
      <label>Akun akumulasi penyusutan (kosong = langsung ke aset)<select name="accum_account_id">${acctOpts((a) => a.category === 'ASSET', null, '—')}</select></label>
      <label>Akun beban penyusutan<select name="depr_account_id">${acctOpts((a) => ['COGS', 'OPEX'].includes(a.category), byName(/hak guna/i, 'OPEX'))}</select></label>
      <label>Akun liabilitas sewa<select name="liability_account_id">${acctOpts((a) => a.category === 'LIABILITY', byName(/sewa/i, 'LIABILITY'))}</select></label>
      <label>Akun beban bunga<select name="interest_account_id">${acctOpts((a) => ['OTHER_EXPENSE', 'OPEX', 'COGS'].includes(a.category), byName(/bunga hak guna|bunga sewa/i, 'OTHER_EXPENSE'))}</select></label>
      <label>Akun pembayaran (kosong = dicatat manual)<select name="payment_account_id">${acctOpts((a) => ['ASSET', 'LIABILITY'].includes(a.category), null, '—')}</select></label>
      <label>Cost center<select name="cost_center_id">${options(L.cost_centers, null, { empty: '—', label: (c) => `${c.code} · ${c.name}` })}</select></label>
      <fieldset class="full"><legend>Jurnal pengakuan awal</legend><div class="form-grid">
        <label class="inline"><input type="checkbox" name="recognize" checked> Buat jurnal Dr Aset hak guna / Cr Liabilitas sewa</label>
        <label>Sumber biaya langsung awal<select name="idc_account_id">${acctOpts(null, null, '—')}</select></label>
        <label class="inline"><input type="checkbox" name="submit" checked> Ajukan untuk approval</label></div>
        <div class="dim small">Sewa yang dimulai sebelum go-live tidak dibuatkan jurnal awal (saldo awal sudah di COA); jurnal bulanan dimulai dari bulan go-live.</div></fieldset>
      <label class="full">Catatan<input name="notes"></label>
    </form><div class="form-error"></div>`,
    foot: '<button class="btn" data-close>Batal</button><button class="btn btn-gold" id="ok">Simpan</button>',
    onOpen: (el, close) => submitForm(el, close, '/leases', 'POST', (b) => b,
      (r) => { toast(`Sewa disimpan · nilai kini ${money(r.pv)}`, 'ok'); done(); }),
  });
}

async function leaseSchedule(id, done) {
  const d = await capi(`/leases/${id}`);
  const l = d.lease, s = d.schedule;
  const m = modal({
    title: `${l.code} · ${l.name}`, wide: true,
    body: `<div class="dim small" style="margin-bottom:8px">Nilai kini ${money(s.pv)} · aset hak guna ${money(s.rou)} · bunga efektif ${(s.monthly_rate * 100).toFixed(4)}% per bulan · ${l.recog_journal_id ? `jurnal awal <a href="#/journals/${l.recog_journal_id}">#${l.recog_journal_id}</a>` : 'tanpa jurnal awal'}</div>
      <div class="table-wrap tall"><table class="t"><thead><tr><th>Bulan</th><th class="num">Saldo awal</th><th class="num">Pembayaran</th><th class="num">Bunga</th><th class="num">Saldo akhir</th><th class="num">Penyusutan</th><th class="num">NBV aset hak guna</th><th>Status</th></tr></thead><tbody>
      ${s.months.map((x) => `<tr><td>${x.ym}</td><td class="num">${money(x.opening)}</td><td class="num">${money(x.payment)}</td><td class="num">${money(x.interest)}</td><td class="num">${money(x.closing)}</td><td class="num">${money(x.depreciation)}</td><td class="num">${money(x.rou_nbv)}</td><td>${x.booked ? '<span class="badge b-posted">dijurnal</span>' : ''}</td></tr>`).join('')}
      </tbody><tfoot><tr class="total"><td>Total</td><td></td><td class="num">${money(s.months.reduce((t, x) => t + x.payment, 0))}</td><td class="num">${money(s.months.reduce((t, x) => t + x.interest, 0))}</td><td></td><td class="num">${money(s.months.reduce((t, x) => t + x.depreciation, 0))}</td><td></td><td></td></tr></tfoot></table></div>`,
    foot: `${can.write() ? '<button class="btn btn-danger" id="del">Hapus sewa</button>' : ''}<span class="spacer"></span><button class="btn" data-close>Tutup</button>`,
  });
  const del = $('#del', m.el);
  if (del) {
    del.onclick = async () => {
      try { await capi(`/leases/${id}`, { method: 'DELETE' }); m.close(); toast('Sewa dihapus', 'ok'); done(); } catch (e) { errToast(e); }
    };
  }
}

async function leaseRun(asOf, done) {
  const m = modal({
    title: 'Jurnal bulanan sewa (PSAK 73)', wide: true,
    body: `<form class="form-grid"><label>Sampai bulan<input type="month" name="ym" value="${asOf.slice(0, 7)}"></label>
      <label class="inline"><input type="checkbox" name="submit" checked> Ajukan untuk approval</label></form><div id="prev"></div><div class="form-error"></div>`,
    foot: '<button class="btn" data-close>Batal</button><button class="btn btn-gold" id="ok">Buat jurnal</button>',
  });
  const f = $('form', m.el);
  const load = async () => {
    const [y, mo] = f.ym.value.split('-').map(Number);
    const p = await capi(`/lease-run?year=${y}&month=${mo}`);
    $('#prev', m.el).innerHTML = p.items.length ? `<div class="dim small" style="margin:8px 0">Termasuk bulan-bulan sebelumnya yang belum dijurnal (catch-up). Pembayaran hanya untuk sewa yang punya akun pembayaran.</div>
      <div class="table-wrap"><table class="t"><thead><tr><th>Sewa</th><th>Bulan</th><th class="num">Bunga</th><th class="num">Penyusutan</th><th class="num">Pembayaran</th></tr></thead><tbody>
      ${p.items.map((i) => `<tr><td>${esc(i.code)} ${esc(i.name)}</td><td>${i.ym}</td><td class="num">${money(i.interest)}</td><td class="num">${money(i.depreciation)}</td><td class="num">${money(i.payment)}</td></tr>`).join('')}</tbody>
      <tfoot><tr class="total"><td colspan="2">Total</td><td class="num">${money(p.totals.interest)}</td><td class="num">${money(p.totals.depreciation)}</td><td class="num">${money(p.totals.payment)}</td></tr></tfoot></table></div>`
      : '<div class="alert ok" style="margin-top:8px">Semua bulan sampai periode ini sudah dijurnal.</div>';
  };
  f.ym.onchange = load;
  await load();
  $('#ok', m.el).onclick = async () => {
    const [y, mo] = f.ym.value.split('-').map(Number);
    try {
      const r = await capi('/lease-run', { method: 'POST', body: { year: y, month: mo, submit: f.submit.checked } });
      m.close(); toast('Jurnal sewa dibuat', 'ok'); go(`#/journals/${r.journal_id}`);
    } catch (e) { $('.form-error', m.el).textContent = e.message; }
  };
  void done;
}

// ===================================================== Investments
export async function renderInvestments(view) {
  reset(view);
  setCrumbs(code(), 'Investasi Entitas Anak / Asosiasi');
  const box = head(view, 'Investasi pada Entitas Anak, Asosiasi & Ventura Bersama',
    'Entitas anak: metode biaya atau ekuitas di laporan tersendiri (PSAK 227) · entitas asosiasi / ventura bersama: metode ekuitas (PSAK 228)');
  const asOf = qs().get('as_of') || todayStr();
  const d = await capi(`/investments?as_of=${asOf}`);
  $('#acts', view).innerHTML = can.write() ? '<button class="btn btn-gold" id="add">+ Tambah investasi</button>' : '';
  const I = d.investments;
  const sum = (k) => I.reduce((t, x) => t + x[k], 0);
  box.innerHTML = `
  <div class="filters"><label>Per tanggal<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Apply</button><span class="spacer"></span>
    ${checkBadge(d.ok, 'Register = General Ledger', 'Register berbeda dengan General Ledger')}</div>
  <div class="kpis">
    ${kpi('Biaya perolehan', money(sum('cost')), `${I.length} investasi`, 'var(--s1)')}
    ${kpi('Bagian laba (rugi)', money(sum('share_profit')), 'metode ekuitas, kumulatif', 'var(--s3)')}
    ${kpi('Dividen diterima', money(sum('dividends')), 'mengurangi nilai tercatat (ekuitas)', 'var(--s4)')}
    ${kpi('Nilai tercatat', money(sum('carrying')), sum('pending') ? `${money(sum('pending'))} belum diposting` : 'semua terposting', 'var(--s2)')}
  </div>
  <div class="table-wrap" style="margin-bottom:16px"><table class="t"><thead><tr><th>Kode</th><th>Investee</th><th>Hubungan</th><th>Metode</th><th class="num">Kepemilikan</th><th>Tgl perolehan</th>
    <th class="num">Biaya perolehan</th><th class="num">Bagian laba</th><th class="num">Dividen</th><th class="num">Penurunan nilai</th><th class="num">Nilai tercatat</th><th>Aksi</th></tr></thead><tbody>
  ${I.length ? I.map((x) => `<tr class="clickable" data-id="${x.id}"><td class="mono">${esc(x.code)}</td><td>${esc(x.investee_name)}<div class="dim small">${esc(x.account_code)} ${esc(x.account_name)}${x.investee_code ? ` · data dari ${esc(x.investee_code)}` : ''}</div></td>
    <td>${esc(d.relations[x.relation])}</td><td>${x.method === 'EQUITY' ? 'Ekuitas' : 'Biaya'}</td><td class="num">${pctTxt(x.ownership)}</td><td>${fmtDate(x.acquisition_date)}</td>
    <td class="num">${money(x.cost)}</td><td class="num">${money(x.share_profit)}</td><td class="num">${money(x.dividends)}</td><td class="num">${money(x.impairment)}</td><td class="num"><b>${money(x.carrying)}</b></td>
    <td class="nowrap">${can.write() ? `${x.method === 'EQUITY' ? `<button class="btn btn-sm" data-act="PROFIT" data-id="${x.id}">Bagian laba</button>` : ''}<button class="btn btn-sm" data-act="DIVIDEND" data-id="${x.id}">Dividen</button><button class="btn btn-sm" data-act="IMPAIRMENT" data-id="${x.id}">Penurunan nilai</button>` : ''}</td></tr>`).join('')
  : '<tr><td colspan="12" class="dim">Belum ada investasi.</td></tr>'}</tbody></table></div>
  ${d.reconciliation.length ? `<div class="card"><div class="card-head"><h3>Rekonsiliasi ke General Ledger</h3><span class="sub">Jurnal terposting saja</span></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Akun</th><th class="num">General Ledger</th><th class="num">Register</th><th class="num">Selisih</th></tr></thead><tbody>
    ${d.reconciliation.map((r) => `<tr><td><span class="mono">${esc(r.code)}</span> ${esc(r.name)}</td><td class="num">${money(r.gl)}</td><td class="num">${money(r.register)}</td><td class="num ${r.difference ? 'ob-diff-bad' : ''}">${money(r.difference)}</td></tr>`).join('')}</tbody></table></div>
    <div class="dim small" style="margin-top:6px">Selisih bisa muncul bila akun investasi juga dipakai untuk investasi lain yang tidak didaftarkan di sini, atau saldo awal belum dipecah per investee.</div></div>` : ''}`;
  resize(box, 'inv');
  $('#apply', box).onclick = () => { setQs({ as_of: $('#f-asof', box).value }); renderInvestments(view); };
  box.querySelectorAll('tr[data-id]').forEach((tr) => { tr.onclick = (e) => { if (!e.target.closest('button')) invDetail(+tr.dataset.id); }; });
  box.querySelectorAll('button[data-act]').forEach((b) => {
    b.onclick = () => invMove(I.find((x) => x.id === +b.dataset.id), b.dataset.act, () => renderInvestments(view));
  });
  if (can.write()) $('#add', view).onclick = () => invForm(() => renderInvestments(view));
}

function invForm(done) {
  const others = state.companies.filter((c) => c.id !== state.cid);
  modal({
    title: 'Tambah investasi', wide: true,
    body: `<form class="form-grid">
      <label>Kode<input name="code" required></label><label class="span2">Nama investee<input name="investee_name" required></label>
      <label>Investee terdaftar di sistem (opsional)<select name="investee_company_id">${options(others, null, { empty: '— tidak / perusahaan luar —', label: (c) => `${c.code} · ${c.name}` })}</select><span class="dim small">Kalau dipilih, laba investee diambil otomatis dari laporan keuangannya.</span></label>
      <label>Hubungan<select name="relation"><option value="SUBSIDIARY">Entitas Anak (pengendalian, PSAK 110)</option><option value="ASSOCIATE">Entitas Asosiasi (pengaruh signifikan)</option><option value="JV">Ventura Bersama (PSAK 66)</option></select></label>
      <label>Metode pencatatan<select name="method"><option value="COST">Metode biaya (PSAK 227)</option><option value="EQUITY">Metode ekuitas (PSAK 228)</option></select></label>
      <label>Kepemilikan (%)<input name="ownership" class="num"></label>
      <label>Tanggal perolehan<input type="date" name="acquisition_date" value="${todayStr()}"></label>
      <label>Biaya perolehan (Rp)<input name="cost" class="num"></label>
      <label>Akun investasi<select name="investment_account_id">${acctOpts((a) => a.category === 'ASSET')}</select></label>
      <label>Akun bagian laba / pendapatan dividen<select name="income_account_id">${acctOpts((a) => ['OTHER_INCOME', 'REVENUE'].includes(a.category), null, '—')}</select></label>
      <fieldset class="full"><legend>Jurnal perolehan</legend><div class="form-grid">
        <label class="inline"><input type="checkbox" name="recognize"> Buat jurnal Dr Investasi / Cr sumber pembayaran</label>
        <label>Sumber pembayaran<select name="source_account_id">${acctOpts(null, null, '—')}</select></label>
        <label class="inline"><input type="checkbox" name="submit" checked> Ajukan untuk approval</label></div>
        <div class="dim small">Kosongkan bila perolehan sudah dijurnal atau termasuk saldo awal.</div></fieldset>
      <label class="full">Catatan<input name="notes"></label>
    </form><div class="form-error"></div>`,
    foot: '<button class="btn" data-close>Batal</button><button class="btn btn-gold" id="ok">Simpan</button>',
    onOpen: (el, close) => {
      const f = $('form', el);
      f.relation.onchange = () => { if (f.relation.value !== 'SUBSIDIARY') f.method.value = 'EQUITY'; };
      submitForm(el, close, '/investments', 'POST', (b) => b, () => { toast('Investasi disimpan', 'ok'); done(); });
    },
  });
}

function invMove(x, kind, done) {
  const year = todayStr().slice(0, 4);
  const T = { PROFIT: 'Bagian laba (rugi) investee', DIVIDEND: 'Dividen', IMPAIRMENT: 'Penurunan nilai investasi' };
  const fields = {
    PROFIT: `<label>Periode laba dari<input type="date" name="period_from" value="${year}-01-01"></label><label>s.d.<input type="date" name="period_to" value="${todayStr()}"></label>
      <label>Laba (rugi) investee (Rp)<input name="investee_profit" class="num" ${x.investee_company_id ? 'placeholder="otomatis dari laporan investee"' : ''}></label>
      <label>Bagian ${pctTxt(x.ownership)}<input id="share" disabled></label>
      ${x.investee_company_id ? '<label class="inline"><input type="checkbox" name="manual"> Isi laba manual (bukan dari laporan investee)</label>' : ''}`,
    DIVIDEND: `<label>Jumlah dividen (Rp)<input name="amount" class="num"></label><label>Diterima di (kas/bank/piutang dividen)<select name="account_id">${acctOpts((a) => a.category === 'ASSET')}</select></label>
      <div class="dim small full">${x.method === 'EQUITY' ? 'Metode ekuitas: dividen mengurangi nilai tercatat investasi.' : 'Metode biaya: dividen diakui sebagai pendapatan; nilai tercatat tetap.'}</div>`,
    IMPAIRMENT: `<label>Jumlah penurunan nilai (Rp)<input name="amount" class="num"></label><label>Akun beban penurunan nilai<select name="account_id">${acctOpts((a) => ['OPEX', 'OTHER_EXPENSE', 'OTHER_INCOME'].includes(a.category))}</select></label>`,
  };
  modal({
    title: `${T[kind]} · ${x.investee_name}`, wide: true,
    body: `<form class="form-grid"><label>Tanggal jurnal<input type="date" name="date" value="${todayStr()}"></label>${fields[kind]}
      <label class="full">Keterangan (opsional)<input name="description"></label>
      <label class="inline"><input type="checkbox" name="submit" checked> Ajukan untuk approval</label></form><div class="form-error"></div>`,
    foot: '<button class="btn" data-close>Batal</button><button class="btn btn-gold" id="ok">Buat jurnal</button>',
    onOpen: (el, close) => {
      const f = $('form', el);
      if (kind === 'PROFIT') {
        const calc = async () => {
          if (x.investee_company_id && !f.manual?.checked) {
            try {
              const p = await capi(`/investments/${x.id}/investee-profit?from=${f.period_from.value}&to=${f.period_to.value}`);
              f.investee_profit.value = p.profit / 100; $('#share', el).value = money(p.share);
            } catch (e) { errToast(e); }
          } else {
            const v = parseFloat(String(f.investee_profit.value).replace(/\./g, '').replace(',', '.')) || 0;
            $('#share', el).value = money(Math.round(v * 100 * x.ownership / 100));
          }
          f.investee_profit.disabled = !!x.investee_company_id && !f.manual?.checked;
        };
        [f.period_from, f.period_to, f.investee_profit, f.manual].forEach((i) => i && (i.oninput = calc, i.onchange = calc));
        calc();
      }
      submitForm(el, close, `/investments/${x.id}/moves`, 'POST', (b) => ({ ...b, kind }),
        (r) => { toast('Jurnal investasi dibuat', 'ok'); go(`#/journals/${r.journal_id}`); void done; });
    },
  });
}

async function invDetail(id) {
  const d = await capi(`/investments/${id}`);
  const i = d.investment;
  const K = { PROFIT: 'Bagian laba (rugi)', DIVIDEND: 'Dividen', IMPAIRMENT: 'Penurunan nilai' };
  modal({
    title: `${i.code} · ${i.investee_name}`, wide: true,
    body: `<div class="dim small" style="margin-bottom:8px">Kepemilikan ${pctTxt(i.ownership)} · biaya perolehan ${money(i.cost)} per ${fmtDate(i.acquisition_date)}${i.acq_journal_id ? ` · <a href="#/journals/${i.acq_journal_id}">jurnal perolehan</a>` : ''}${i.notes ? ` · ${esc(i.notes)}` : ''}</div>
      <div class="table-wrap"><table class="t"><thead><tr><th>Tanggal</th><th>Jenis</th><th>Keterangan</th><th class="num">Laba investee</th><th class="num">Efek ke nilai tercatat</th><th>Jurnal</th></tr></thead><tbody>
      ${d.moves.length ? d.moves.map((m) => `<tr><td>${fmtDate(m.date)}</td><td>${K[m.kind]}</td><td>${esc(m.description || '')}</td><td class="num">${m.investee_profit != null ? money(m.investee_profit) : ''}</td><td class="num">${money(m.amount)}</td><td>${jLink(m.journal_id, m.number, m.status)}</td></tr>`).join('')
      : '<tr><td colspan="6" class="dim">Belum ada transaksi.</td></tr>'}</tbody></table></div>`,
    foot: '<button class="btn" data-close>Tutup</button>',
  });
}

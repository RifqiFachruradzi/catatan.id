import { reset, state, capi, esc, $, can, toast, money2, parseNum, exportXlsx, printHead, printView, fmtDate, resizableColumns } from '../core.js';

// Opening balances at the go-live date, per postable account (moved out of the Chart of Accounts master data).
// Amounts are entered on the account's normal side; a negative amount is a balance on the opposite side.
const nf = new Intl.NumberFormat('id-ID', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
const show = (minor) => (minor ? nf.format(minor / 100) : '');
const toMinor = (v) => Math.round(parseNum(v) * 100);

export async function render(view) {
  reset(view);
  const data = await capi('/accounts');
  const co = state.lookups.company;
  const w = can.write() && !data.opening_locked;
  const accts = data.accounts.filter((a) => !a.is_header);
  view.innerHTML = `
  ${printHead('Opening Balances', `Saldo awal per ${fmtDate(co.go_live_date)}`)}
  <div class="page-head"><div><h1>Opening Balances</h1><div class="sub">Saldo awal per tanggal go-live ${esc(fmtDate(co.go_live_date))} · diisi di sisi saldo normal akun; angka negatif = saldo di sisi sebaliknya</div></div>
    <div class="actions"><button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  ${data.opening_locked ? '<div class="alert info">🔒 Saldo awal terkunci karena periode pertama setelah go-live sudah ditutup. Buka kembali periode tersebut (Settings → Periods &amp; closing) bila saldo awal perlu dikoreksi.</div>' : ''}
  <div id="ob-check"></div>
  <div class="filters">
    <label style="min-width:240px">Search<input id="q" placeholder="Code or name…"></label>
    <label class="inline" style="margin-bottom:8px"><input type="checkbox" id="nz"> Hanya yang bersaldo</label>
    <span class="spacer"></span>
    ${w ? '<div class="row" style="margin-bottom:8px"><button class="btn" id="ob-cancel" disabled>✕ Cancel</button><button class="btn btn-gold" id="ob-save" disabled>💾 Save</button></div>' : ''}
  </div>
  <div class="table-wrap tall"><table class="t dense" id="ob-t"><thead><tr><th>Code</th><th data-w="40">Account name</th><th>Normal</th><th>Currency</th>
    <th class="num">Saldo awal (valas)</th><th class="num">Saldo awal (Rp)</th><th class="num">Debit</th><th class="num">Kredit</th></tr></thead>
    <tbody>${accts.map((a) => `<tr data-id="${a.id}">
      <td class="mono nw">${esc(a.code)}</td><td title="${esc(a.name)}">${esc(a.name)}${a.is_active ? '' : ' <span class="badge b-void">Inactive</span>'}</td>
      <td>${a.normal_balance === 'D' ? 'Debit' : 'Credit'}</td><td class="small">${esc(a.currency || 'IDR')}</td>
      <td class="num">${(a.currency || 'IDR') !== 'IDR' ? (w ? `<input class="num ob-in" data-k="opening_balance_fc" value="${show(a.opening_balance_fc)}" placeholder="0">` : show(a.opening_balance_fc)) : ''}</td>
      <td class="num">${w ? `<input class="num ob-in" data-k="opening_balance" value="${show(a.opening_balance)}" placeholder="0">` : show(a.opening_balance)}</td>
      <td class="num ob-d"></td><td class="num ob-c"></td></tr>`).join('')}</tbody>
    <tfoot><tr><th colspan="6">Total</th><th class="num" id="ob-td"></th><th class="num" id="ob-tc"></th></tr></tfoot></table></div>
  <div class="form-error" id="ob-err"></div>`;

  resizableColumns($('#ob-t', view), 'opening');
  const byId = new Map(accts.map((a) => [a.id, a]));
  const rowVal = (tr, k) => {
    const inp = tr.querySelector(`.ob-in[data-k="${k}"]`);
    return inp ? toMinor(inp.value) : byId.get(+tr.dataset.id)[k] || 0;
  };
  const dirty = () => [...view.querySelectorAll('#ob-t tbody tr')].filter((tr) => {
    const a = byId.get(+tr.dataset.id);
    return rowVal(tr, 'opening_balance') !== (a.opening_balance || 0) || rowVal(tr, 'opening_balance_fc') !== (a.opening_balance_fc || 0);
  });
  const recalc = () => {
    let td = 0, tc = 0;
    view.querySelectorAll('#ob-t tbody tr').forEach((tr) => {
      const a = byId.get(+tr.dataset.id), v = rowVal(tr, 'opening_balance');
      const signed = a.normal_balance === 'D' ? v : -v;   // + debit, - credit
      tr.querySelector('.ob-d').textContent = signed > 0 ? money2(signed) : '';
      tr.querySelector('.ob-c').textContent = signed < 0 ? money2(-signed) : '';
      if (signed > 0) td += signed; else tc -= signed;
    });
    $('#ob-td', view).textContent = money2(td);
    $('#ob-tc', view).textContent = money2(tc);
    $('#ob-check', view).innerHTML = td === tc
      ? '<div class="alert ok">✓ Saldo awal seimbang (total debit = total kredit).</div>'
      : `<div class="alert err">⚠ Saldo awal belum seimbang: selisih ${money2(Math.abs(td - tc))} (${td > tc ? 'debit lebih besar' : 'kredit lebih besar'}). Total debit harus sama dengan total kredit.</div>`;
    const n = w ? dirty().length : 0;
    if (w) { $('#ob-save', view).disabled = !n; $('#ob-cancel', view).disabled = !n; $('#ob-save', view).textContent = n ? `💾 Save (${n})` : '💾 Save'; }
  };
  const filter = () => {
    const q = $('#q', view).value.toLowerCase(), nz = $('#nz', view).checked;
    view.querySelectorAll('#ob-t tbody tr').forEach((tr) => {
      const a = byId.get(+tr.dataset.id);
      tr.hidden = (q && !a.code.toLowerCase().includes(q) && !a.name.toLowerCase().includes(q))
        || (nz && !rowVal(tr, 'opening_balance') && !rowVal(tr, 'opening_balance_fc'));
    });
  };
  recalc();
  $('#q', view).addEventListener('input', filter);
  $('#nz', view).addEventListener('change', filter);
  view.querySelector('#ob-t').addEventListener('input', (e) => { if (e.target.classList.contains('ob-in')) recalc(); });
  view.querySelector('#ob-t').addEventListener('focusout', (e) => {   // tidy the typed number
    if (e.target.classList.contains('ob-in') && e.target.value.trim()) e.target.value = show(toMinor(e.target.value));
  });
  if (w) {
    $('#ob-cancel', view).onclick = () => render(view);
    $('#ob-save', view).onclick = async () => {
      const rowsToSave = dirty(), errs = [];
      $('#ob-save', view).disabled = true;
      for (const tr of rowsToSave) {
        const a = byId.get(+tr.dataset.id);
        const body = { opening_balance: String(rowVal(tr, 'opening_balance') / 100) };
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
  $('#xls', view).onclick = () => exportXlsx('Opening-Balances', [{
    name: 'Opening', title: `Opening Balances — ${co.name}`, subtitle: `Saldo awal per ${co.go_live_date}`,
    columns: [{ label: 'Code' }, { label: 'Name', width: 42 }, { label: 'Normal' }, { label: 'Currency' }, { label: 'Opening (FC)', type: 'money' },
      { label: 'Opening (Rp)', type: 'money' }, { label: 'Debit', type: 'money' }, { label: 'Credit', type: 'money' }],
    rows: accts.map((a) => {
      const s = a.normal_balance === 'D' ? a.opening_balance : -a.opening_balance;
      return [a.code, a.name, a.normal_balance, a.currency || 'IDR', a.opening_balance_fc || 0, a.opening_balance, s > 0 ? s : 0, s < 0 ? -s : 0];
    }),
  }]);
}

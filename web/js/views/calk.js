import { reset, state, capi, esc, $, on, can, money, fmtDateTime, qs, setQs, download, printView, printHead, toast, errToast, confirmDialog, unitLabel, todayStr } from '../core.js';

export async function render(view) {
  reset(view);
  const q = qs();
  const today = todayStr();
  const asOf = q.get('as_of') || `${+today.slice(0, 4) - 1}-12-31`;
  const d = await capi(`/calk?as_of=${asOf}`);
  const anchor = (location.hash.match(/#note-(\d+)/) || [])[1];
  const fmt = (v, t) => t === 'money' ? money(v) : t === 'pct' ? (typeof v === 'number' ? `${v.toLocaleString('id-ID', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%` : '') : esc(v);
  view.innerHTML = `
  ${printHead('Catatan atas Laporan Keuangan', `Untuk periode yang berakhir ${d.as_of_label}`)}
  <div class="page-head"><div><h1>Notes to Financial Statements <span class="dim">(CaLK)</span></h1>
    <div class="sub">Generated from the ledger for the period ending ${esc(d.as_of_label)} · comparative ${esc(d.compare_to)} · in ${esc(unitLabel())}</div></div>
    <div class="actions"><button class="btn" id="docx">⬇ Word (.docx)</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  <div class="filters"><label>Reporting date<input type="date" id="f-asof" value="${asOf}"></label>
    <div class="seg" id="presets"><button data-d="${+today.slice(0, 4) - 1}-12-31">FY ${+today.slice(0, 4) - 1}</button><button data-d="${today}">YTD ${today.slice(0, 4)}</button></div>
    <button class="btn btn-primary" id="apply">Generate</button><span class="spacer"></span>
    ${d.all_consistent && d.bs_balanced ? '<span class="check ok">✓ All notes reconcile to BS / IS</span>' : '<span class="check bad">✕ Inconsistency detected</span>'}</div>
  <div class="calk">
    <nav class="calk-index">${d.notes.map((n) => `<a href="#note-${n.no}" data-note="${n.no}"><span class="gold" style="width:20px">${n.no}</span><span>${esc(n.title_en)}${n.consistent === false ? ' <span class="neg">✕</span>' : ''}${n.edited ? ' <span class="dim">✎</span>' : ''}</span></a>`).join('')}</nav>
    <div>${d.notes.map((n) => `
      <section class="calk-note" id="note-${n.no}">
        <h2><span class="no">${n.no}.</span><span>${esc(n.title)}</span><span class="en">${esc(n.title_en)}</span>
          <span class="spacer"></span>${can.write() ? `<button class="btn btn-sm btn-ghost no-print" data-edit="${n.no}">✎ Edit narrative</button>` : ''}</h2>
        <div class="narr" data-narr="${n.no}">${esc(n.narrative)}</div>
        ${n.edited ? `<div class="dim small no-print" style="margin:-8px 0 10px">Edited by ${esc(n.updated_by || '')} · ${fmtDateTime(n.updated_at)}</div>` : ''}
        ${n.tables.map((t) => `${t.title ? `<h3 style="margin:14px 0 8px">${esc(t.title)}</h3>` : ''}
          <div class="table-wrap"><table class="t"><thead><tr>${t.columns.map((c, i) => `<th class="${['money', 'pct'].includes(t.types[i]) ? 'num' : ''}">${esc(c)}</th>`).join('')}</tr></thead>
          <tbody>${t.rows.length ? t.rows.map((r) => `<tr>${r.map((v, i) => `<td class="${['money', 'pct'].includes(t.types[i]) ? 'num' : i === 0 && t.columns[0] === 'Kode' ? 'mono' : ''}">${fmt(v, t.types[i])}</td>`).join('')}</tr>`).join('') : `<tr><td colspan="${t.columns.length}" class="dim">Tidak ada saldo / transaksi.</td></tr>`}</tbody>
          ${t.total ? `<tfoot><tr>${t.total.map((v, i) => `<td class="${['money', 'pct'].includes(t.types[i]) ? 'num' : ''}">${fmt(v, t.types[i])}</td>`).join('')}</tr></tfoot>` : ''}</table></div>`).join('')}
        ${n.xref.length ? `<div class="xref">${n.xref.map((x) => `<a class="badge b-open" href="#/fs/${x.statement === 'BS' ? 'bs' : 'is'}?${x.statement === 'BS' ? `as_of=${asOf}` : `from=${asOf.slice(0, 4)}-01-01&to=${asOf}`}">↔ ${x.statement === 'BS' ? 'Balance Sheet' : 'Income Statement'}: ${esc(x.line)} ${money(x.amount)}</a>`).join('')}
          ${n.consistent === true ? '<span class="check ok">✓ Agrees to statement</span>' : n.consistent === false ? '<span class="check bad">✕ Does not agree</span>' : ''}</div>` : ''}
      </section>`).join('')}</div>
  </div>`;

  if (anchor) setTimeout(() => document.getElementById(`note-${anchor}`)?.scrollIntoView({ behavior: 'smooth' }), 50);
  on($('.calk-index', view), 'click', 'a', (e, a) => { e.preventDefault(); document.getElementById(`note-${a.dataset.note}`).scrollIntoView({ behavior: 'smooth' }); });
  $('#apply', view).onclick = () => { setQs({ as_of: $('#f-asof', view).value }); render(view); };
  on($('#presets', view), 'click', 'button', (e, b) => { setQs({ as_of: b.dataset.d }); render(view); });
  $('#pdf', view).onclick = printView;
  $('#docx', view).onclick = async () => { try { await download(`/api/c/${state.cid}/calk.docx?as_of=${asOf}`); toast('CaLK exported to Word', 'ok'); } catch (e) { errToast(e); } };
  on(view, 'click', '[data-edit]', (e, b) => {
    const n = d.notes.find((x) => x.no === +b.dataset.edit);
    const box = view.querySelector(`[data-narr="${n.no}"]`);
    box.outerHTML = `<div class="no-print" data-editor="${n.no}" style="margin:10px 0 14px">
      <textarea id="ta-${n.no}" style="min-height:200px">${esc(n.narrative_raw)}</textarea>
      <div class="dim small" style="margin:6px 0">Placeholders: <code>{company}</code> <code>{year}</code> <code>{prior_year}</code> <code>{as_of}</code> <code>{framework}</code> <code>{npwp}</code> <code>{address}</code> <code>{industry}</code> <code>{currency}</code> — stored per company &amp; fiscal year ${d.year}; every change is audited.</div>
      <div class="row"><button class="btn btn-gold btn-sm" data-save="${n.no}">Save</button><button class="btn btn-sm" data-cancel>Cancel</button>${n.edited ? `<button class="btn btn-sm btn-danger" data-reset="${n.no}">Reset to default</button>` : ''}</div></div>`;
  });
  on(view, 'click', '[data-cancel]', () => render(view));
  on(view, 'click', '[data-save]', async (e, b) => {
    const no = +b.dataset.save;
    try { await capi(`/calk/${no}`, { method: 'PUT', body: { year: d.year, narrative: $(`#ta-${no}`, view).value } }); toast('Narrative saved', 'ok'); await render(view); document.getElementById(`note-${no}`)?.scrollIntoView(); } catch (err) { errToast(err); }
  });
  on(view, 'click', '[data-reset]', async (e, b) => {
    if (!await confirmDialog('Reset narrative', 'Discard the edited narrative and restore the generated default?', { danger: true, okText: 'Reset' })) return;
    try { await capi(`/calk/${b.dataset.reset}`, { method: 'PUT', body: { year: d.year, reset: true } }); render(view); } catch (err) { errToast(err); }
  });
}

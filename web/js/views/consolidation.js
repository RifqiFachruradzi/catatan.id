import { reset, state, api, esc, $, money, qs, setQs, fmtDate, todayStr, exportXlsx, tableToSheet, printHead, printView, checkBadge, unitLabel } from '../core.js';

const SECTIONS = { CA: 'Current Assets', NCA: 'Non-Current Assets', CL: 'Current Liabilities', NCL: 'Non-Current Liabilities', EQ: 'Equity',
  REV: 'Revenue', COGS: 'Cost of Goods Sold', OPEX: 'Operating Expenses', OI: 'Other Income', OE: 'Other Expenses', TAX: 'Income Tax' };

export async function render(view) {
  reset(view);
  const q = qs();
  const asOf = q.get('as_of') || todayStr();
  const d = await api(`/api/consolidation?as_of=${asOf}`);
  const n = d.entities.length;
  const cols = (r) => `${r.entities.map((v) => `<td class="num" data-v="${v}">${money(v)}</td>`).join('')}<td class="num" data-v="${r.elimination}">${r.elimination ? `<span class="gold">${money(r.elimination)}</span>` : '–'}</td><td class="num" data-v="${r.consolidated}"><b>${money(r.consolidated)}</b></td>`;
  let html = '';
  const block = (stmt, keys) => {
    keys.forEach((k) => {
      const rows = d.sheet.filter((r) => r.statement === stmt && r.section === k);
      if (!rows.length) return;
      html += `<tr class="section"><td colspan="${n + 3}">${SECTIONS[k]}</td></tr>`;
      rows.forEach((r) => { html += `<tr><td>${esc(r.label)}</td>${cols(r)}</tr>`; });
      const tot = { entities: d.entities.map((_, i) => rows.reduce((a, r) => a + r.entities[i], 0)), elimination: rows.reduce((a, r) => a + r.elimination, 0), consolidated: rows.reduce((a, r) => a + r.consolidated, 0) };
      html += `<tr class="subtotal"><td>Total ${SECTIONS[k]}</td>${cols(tot)}</tr>`;
    });
  };
  html += `<tr class="section"><td colspan="${n + 3}" style="background:var(--panel-3)">CONSOLIDATED STATEMENT OF FINANCIAL POSITION</td></tr>`;
  block('BS', ['CA', 'NCA', 'CL', 'NCL', 'EQ']);
  html += `<tr class="section"><td colspan="${n + 3}" style="background:var(--panel-3)">CONSOLIDATED PROFIT OR LOSS (YTD ${fmtDate(d.from)} – ${fmtDate(d.as_of)})</td></tr>`;
  block('IS', ['REV', 'COGS', 'OPEX', 'OI', 'OE', 'TAX']);
  view.innerHTML = `
  ${printHead('Consolidation Worksheet', `As at ${fmtDate(asOf)}`)}
  <div class="page-head"><div><h1>Consolidation</h1><div class="sub">Group: ${d.entities.map((e) => esc(e.name)).join(' + ')} · as at ${fmtDate(asOf)} · in ${esc(unitLabel())}</div></div>
    <div class="actions"><button class="btn" id="xls">⬇ Excel</button><button class="btn" id="pdf">⎙ PDF</button></div></div>
  ${(d.associates || []).length ? `<div class="alert info">Entitas asosiasi tidak dikonsolidasi (metode ekuitas, PSAK 215): ${d.associates.map((a) => esc(`${a.code} · ${a.name}`)).join(', ')}.</div>` : ''}
  <div class="filters"><label>As at<input type="date" id="f-asof" value="${asOf}"></label><button class="btn btn-primary" id="apply">Consolidate</button><span class="spacer"></span>
    ${checkBadge(d.balanced, `Consolidated BS balanced (${money(d.total_assets)})`, 'Consolidated BS not balanced')}</div>
  ${d.exceptions.map((x) => `<div class="alert warn">⚠ ${esc(x)}</div>`).join('')}
  <div class="card" style="margin-bottom:16px"><div class="card-head"><h3>Elimination entries</h3><span class="sub">Otomatis dari akun antar-perusahaan (tipe akun IC_*, investasi pada entitas anak) dan manual dari menu <a href="#/elimination">Eliminasi</a></span></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>#</th><th>Elimination</th><th>Debit</th><th>Credit</th><th class="num">Amount</th></tr></thead><tbody>
    ${d.eliminations.map((e, i) => `<tr><td>${e.manual ? '<span class="badge b-posted" title="Jurnal eliminasi manual">Manual</span>' : `EL-${i + 1}`}</td><td>${esc(e.label)}</td><td>${esc(e.debit)}</td><td>${esc(e.credit)}</td><td class="num">${money(e.amount)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No intercompany balances to eliminate.</td></tr>'}
    </tbody></table></div></div>
  <div class="table-wrap tall"><table class="t" id="cons-t"><thead><tr><th data-w="40">Line item</th>${d.entities.map((e) => `<th class="num">${esc(e.code)}</th>`).join('')}<th class="num">Eliminations</th><th class="num">Consolidated</th></tr></thead><tbody>${html}</tbody></table></div>`;
  $('#apply', view).onclick = () => { setQs({ as_of: $('#f-asof', view).value }); render(view); };
  $('#pdf', view).onclick = printView;
  $('#xls', view).onclick = () => exportXlsx(`Consolidation-${asOf}`, [tableToSheet($('#cons-t', view), 'Consolidation', 'Consolidation Worksheet', `As at ${asOf}`)]);
}

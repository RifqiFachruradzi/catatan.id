import { reset, state, capi, esc, $, on, go, download, exportXlsx, toast, errToast, todayStr, fmtDate } from '../core.js';

const REPORTS = [
  ['Financial statements pack', 'Balance Sheet, Income Statement, Cash Flow, Changes in Equity and Trial Balance in one Excel workbook', 'pack', '⬇ Excel workbook'],
  ['Notes to Financial Statements (CaLK)', 'Full notes with narratives, account breakdowns and comparatives', 'calk', '⬇ Word (.docx)'],
  ['Balance Sheet', 'Statement of financial position with comparatives and drill-down', '#/fs/bs', 'Open'],
  ['Income Statement', 'Actual vs prior year vs budget, % of revenue, monthly trend', '#/fs/is', 'Open'],
  ['Cash Flow Statement', 'Indirect method, reconciled to Balance Sheet cash', '#/fs/cf', 'Open'],
  ['Statement of Changes in Equity', 'Capital, APIC, other equity and retained earnings movements', '#/fs/sce', 'Open'],
  ['Trial Balance', 'Opening, movement, ending — filter by period, branch, cost center', '#/tb', 'Open'],
  ['General Ledger', 'Account-level entries with running balances', '#/ledger', 'Open'],
  ['Journal register', 'All transactions with status and approval trail', '#/journals', 'Open'],
  ['Financial analysis', 'Ratios with Healthy / Attention / Critical indicators', '#/analysis', 'Open'],
  ['Budget vs actual', 'Variance and full-year forecast', '#/budget', 'Open'],
  ['Tax reports', 'PPN per masa, withholding taxes, fiscal reconciliation', '#/tax', 'Open'],
  ['Consolidation worksheet', 'Group entities, eliminations, consolidated statements', '#/consolidation', 'Open'],
  ['Management dashboard', 'KPI, charts and ratios — export from the dashboard', '#/dashboard', 'Open'],
];

export async function render(view) {
  reset(view);
  const today = todayStr();
  const fy = `${+today.slice(0, 4) - 1}-12-31`;
  view.innerHTML = `
  <div class="page-head"><div><h1>Reports</h1><div class="sub">Report center · every report is generated live from the General Ledger</div></div></div>
  <div class="filters"><label>Reporting date<input type="date" id="asof" value="${fy}"></label><span class="dim small">Used by the statements pack and CaLK downloads. Period = 1 January to the reporting date.</span></div>
  <div class="grid g3">${REPORTS.map(([t, s, k, btn]) => `<div class="card"><h3>${esc(t)}</h3><p class="muted small" style="min-height:38px">${esc(s)}</p><button class="btn ${k.startsWith('#') ? '' : 'btn-gold'}" data-r="${k}">${btn}</button></div>`).join('')}</div>`;
  on(view, 'click', '[data-r]', async (e, b) => {
    const k = b.dataset.r;
    const asOf = $('#asof', view).value;
    if (k.startsWith('#')) return go(k);
    b.disabled = true;
    try {
      if (k === 'calk') { await download(`/api/c/${state.cid}/calk.docx?as_of=${asOf}`); toast('CaLK exported', 'ok'); }
      if (k === 'pack') await statementsPack(asOf);
    } catch (err) { errToast(err); } finally { b.disabled = false; }
  });
}

async function statementsPack(asOf) {
  const from = `${asOf.slice(0, 4)}-01-01`;
  const [bs, is, cf, sce, tb] = await Promise.all([capi(`/balance-sheet?as_of=${asOf}`), capi(`/income-statement?from=${from}&to=${asOf}`),
    capi(`/cash-flow?from=${from}&to=${asOf}`), capi(`/equity?from=${from}&to=${asOf}`), capi(`/trial-balance?from=${from}&to=${asOf}`)]);
  const co = state.lookups.company.name;
  const sub = `Periode ${fmtDate(from)} – ${fmtDate(asOf)} (dalam Rupiah)`;
  const money = { type: 'money' };
  const bsRows = [];
  const t = bs.totals;
  const sec = Object.fromEntries(bs.sections.map((s) => [s.key, s]));
  const addSec = (keys, label, a, b) => {
    keys.forEach((k) => {
      const s = sec[k];
      bsRows.push({ cells: [s.label, '', '', ''], style: 'section' });
      s.lines.forEach((l) => bsRows.push([l.label, l.note_no || '', l.amount, l.compare]));
      bsRows.push({ cells: [`Total ${s.label}`, '', s.total, s.compare_total], style: 'subtotal' });
    });
    bsRows.push({ cells: [label, '', a, b], style: 'total' });
  };
  addSec(['CA', 'NCA'], 'TOTAL ASSETS', t.assets, t.compare_assets);
  addSec(['CL', 'NCL'], 'TOTAL LIABILITIES', t.liabilities, t.compare_liabilities);
  addSec(['EQ'], 'TOTAL EQUITY', t.equity, t.compare_equity);
  bsRows.push({ cells: ['TOTAL LIABILITIES & EQUITY', '', t.liabilities_equity, t.compare_liabilities_equity], style: 'total' });

  const isRows = [];
  const S = is.summary, P = is.compare_summary;
  const isSec = Object.fromEntries(is.sections.map((s) => [s.key, s]));
  const addIs = (k) => { const s = isSec[k]; if (!s) return; isRows.push({ cells: [s.label, '', '', '', ''], style: 'section' }); s.lines.forEach((l) => isRows.push([l.label, l.note_no || '', l.amount, l.compare, l.budget])); isRows.push({ cells: [`Total ${s.label}`, '', s.total, s.compare_total, s.budget_total], style: 'subtotal' }); };
  const tot = (l, k) => isRows.push({ cells: [l, '', S[k], P[k], is.budget_summary[k]], style: 'total' });
  addIs('REV'); addIs('COGS'); tot('GROSS PROFIT', 'gross_profit'); addIs('OPEX'); tot('OPERATING PROFIT', 'operating_profit');
  addIs('OI'); addIs('OE'); tot('PROFIT BEFORE TAX', 'pbt'); addIs('TAX'); tot('NET PROFIT AFTER TAX', 'net_profit');

  const cfRows = [];
  cf.sections.forEach((s) => { cfRows.push({ cells: [s.label, ''], style: 'section' }); s.items.forEach((i) => cfRows.push([i.label, i.amount])); cfRows.push({ cells: [`Net cash from ${s.label.toLowerCase()}`, s.total], style: 'subtotal' }); });
  cfRows.push({ cells: ['Net increase/(decrease) in cash', cf.net_change], style: 'total' }, ...(cf.fx_effect ? [['Effect of exchange rate changes on cash', cf.fx_effect]] : []), ['Cash at beginning of period', cf.beginning_cash], { cells: ['Cash at end of period', cf.ending_cash], style: 'total' });

  await exportXlsx(`Financial-Statements-${state.lookups.company.code}-${asOf}`, [
    { name: 'Balance Sheet', title: `${co} — Laporan Posisi Keuangan`, subtitle: `Per ${fmtDate(asOf)} dan ${fmtDate(bs.compare_to)} (dalam Rupiah)`, columns: [{ label: 'Description', width: 46 }, { label: 'Note' }, { label: fmtDate(asOf), ...money }, { label: fmtDate(bs.compare_to), ...money }], rows: bsRows },
    { name: 'Income Statement', title: `${co} — Laporan Laba Rugi`, subtitle: sub, columns: [{ label: 'Description', width: 46 }, { label: 'Note' }, { label: 'Actual', ...money }, { label: 'Prior year', ...money }, { label: 'Budget', ...money }], rows: isRows },
    { name: 'Cash Flow', title: `${co} — Laporan Arus Kas (metode tidak langsung)`, subtitle: sub, columns: [{ label: 'Description', width: 56 }, { label: 'Amount', ...money }], rows: cfRows },
    { name: 'Changes in Equity', title: `${co} — Laporan Perubahan Ekuitas`, subtitle: sub, columns: [{ label: 'Description', width: 36 }, ...sce.columns.map((c) => ({ label: c.label, ...money })), { label: 'Total', ...money }],
      rows: sce.rows.map((r) => ({ cells: [r.label, ...sce.columns.map((c) => r[c.key]), r.total], style: ['beginning', 'ending'].includes(r.key) ? 'total' : '' })) },
    { name: 'Trial Balance', title: `${co} — Neraca Saldo`, subtitle: sub, columns: [{ label: 'Code' }, { label: 'Account', width: 40 }, { label: 'Opening', ...money }, { label: 'Debit', ...money }, { label: 'Credit', ...money }, { label: 'Ending', ...money }],
      rows: tb.accounts.filter((a) => !a.is_header && (a.opening || a.debit || a.credit || a.ending)).map((a) => [a.code, a.name, a.opening, a.debit, a.credit, a.ending]).concat([{ cells: ['', 'TOTAL', tb.totals.opening, tb.totals.debit, tb.totals.credit, tb.totals.ending], style: 'total' }]) },
  ]);
}

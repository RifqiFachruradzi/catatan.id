import { reset, state, api, capi, esc, $, on, can, modal, formData, toast, errToast, qs, setQs, MONTHS_LONG, fmtDateTime, todayStr, confirmDialog,
  statusBadge, pager, go, options, money, monthEnd, fmtDate } from '../core.js';

const TABS = [['validation', 'Internal control'], ['periods', 'Periods & closing'], ['workflow', 'Workflow'], ['users', 'Users & roles'], ['audit', 'Audit trail'], ['account', 'My account']];

export async function render(view) {
  reset(view);
  const q = qs();
  const tab = q.get('tab') || 'validation';
  view.innerHTML = `<div class="page-head"><div><h1>Settings</h1><div class="sub">Controls, closing, security and audit</div></div></div>
    <div class="tabs" id="tabs">${TABS.filter(([k]) => k !== 'users' || can.admin()).map(([k, l]) => `<a data-t="${k}" class="${k === tab ? 'on' : ''}">${l}</a>`).join('')}</div><div id="sb"></div>`;
  on($('#tabs', view), 'click', 'a', (e, a) => { setQs({ tab: a.dataset.t }); render(view); });
  const box = $('#sb', view);
  await ({ validation, periods, workflow, users, audit, account }[tab] || validation)(box, view);
}

async function validation(box) {
  const asOf = qs().get('as_of') || todayStr();
  const v = await capi(`/validation?as_of=${asOf}`);
  box.innerHTML = `<div class="filters"><label>As at<input type="date" id="f" value="${asOf}"></label><button class="btn btn-primary" id="run">Run checks</button><span class="spacer"></span>
    ${v.all_ok ? '<span class="check ok">✓ All integrity checks passed</span>' : '<span class="check bad">✕ Exceptions found</span>'}</div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Control</th><th>Result</th><th>Detail</th></tr></thead><tbody>
    ${v.checks.map((c) => `<tr><td>${esc(c.label)}</td><td>${c.info ? `<span class="badge ${c.ok ? 'b-posted' : 'b-submitted'}">${c.ok ? 'None' : 'Pending'}</span>` : c.ok ? '<span class="check ok">✓ Pass</span>' : '<span class="check bad">✕ Fail</span>'}</td><td class="small dim">${esc(c.detail || '')}</td></tr>`).join('')}
    </tbody></table></div>
    <div class="card" style="margin-top:16px"><h3>Built-in controls</h3><ul class="muted" style="line-height:1.9;margin:8px 0 0">
      <li>Every journal is validated server-side: ≥ 2 lines, one-sided non-negative lines, postable &amp; active accounts, <b>total debit = total credit</b>, also re-checked at approval.</li>
      <li>Posted journals are immutable — corrections only via reversal; drafts can be voided but never deleted.</li>
      <li>Maker-checker approval with optional segregation of duties (creator cannot approve).</li>
      <li>Closed periods block create / edit / approve; reopening is admin-only, requires a reason and is audited.</li>
      <li>All statements, CaLK, ratios, tax and dashboard figures are computed from the same posted ledger lines (single source of truth).</li>
      <li>Amounts are stored as integers in sen — no floating-point rounding drift.</li></ul></div>`;
  $('#run', box).onclick = () => { setQs({ tab: 'validation', as_of: $('#f', box).value }); validation(box); };
}

async function periods(box, view) {
  const year = +(qs().get('year') || todayStr().slice(0, 4));
  const d = await capi(`/periods?year=${year}`);
  const years = []; for (let y = +todayStr().slice(0, 4); y >= 2025; y--) years.push(y);
  const firstOpen = d.months.find((m) => m.status === 'OPEN');
  const meMonth = +(qs().get('me') || firstOpen?.month || 12);
  box.innerHTML = `<div class="filters"><label>Fiscal year<select id="y">${years.map((y) => `<option ${y === year ? 'selected' : ''}>${y}</option>`).join('')}</select></label>
    <span class="spacer"></span>${d.annual_closed ? '<span class="badge b-closed">Fiscal year closed (closing entry posted)</span>' : can.approve() ? '<button class="btn btn-gold" id="annual">Run annual closing</button>' : ''}</div>
    <div class="alert info">ℹ Close months in order. Closing requires no draft or pending journals in the month. Annual closing posts the closing entry (P&amp;L → retained earnings) dated 31 December and closes December.</div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Period</th><th>Status</th><th>Journals</th><th>Closed by</th><th></th></tr></thead><tbody>
    ${d.months.map((m) => `<tr><td>${MONTHS_LONG[m.month - 1]} ${year}</td><td>${statusBadge(m.status)}</td>
      <td class="small">${Object.entries(m.journals).map(([k, v]) => `${statusBadge(k)} ${v}`).join(' ') || '<span class="dim">—</span>'}</td>
      <td class="small">${esc(m.closed_by || '')} ${fmtDateTime(m.closed_at)}</td>
      <td>${m.status === 'OPEN' && can.approve() ? `<button class="btn btn-sm" data-close="${m.month}">Close period</button>` : ''}${m.status === 'CLOSED' && can.admin() ? `<button class="btn btn-sm btn-danger" data-reopen="${m.month}">Reopen…</button>` : ''}</td></tr>`).join('')}
    </tbody></table></div>
    <div class="card" style="margin-top:16px"><div class="card-head"><h3>Month-end checklist</h3><span class="sub">Tasks before closing a month</span>
      <div class="right"><select id="me-m">${d.months.map((m) => `<option value="${m.month}" ${m.month === meMonth ? 'selected' : ''}>${MONTHS_LONG[m.month - 1]} ${year}${m.status === 'CLOSED' ? ' (closed)' : ''}</option>`).join('')}</select></div></div>
      <div id="me"><div class="empty">Loading…</div></div></div>`;
  $('#me-m', box).onchange = (e) => { setQs({ tab: 'periods', year, me: e.target.value }); monthEnd_(box, year, +e.target.value, d); };
  monthEnd_(box, year, meMonth, d);
  $('#y', box).onchange = (e) => { setQs({ tab: 'periods', year: e.target.value }); periods(box, view); };
  const act = async (path, body, msg) => { try { await capi(path, { method: 'POST', body }); toast(msg, 'ok'); periods(box, view); } catch (err) { errToast(err); } };
  box.querySelectorAll('[data-close]').forEach((b) => { b.onclick = async () => { if (await confirmDialog('Close period', `Close ${MONTHS_LONG[b.dataset.close - 1]} ${year}? No further postings will be accepted.`, { okText: 'Close period' })) act('/periods/close', { year, month: +b.dataset.close }, 'Period closed'); }; });
  box.querySelectorAll('[data-reopen]').forEach((b) => { b.onclick = async () => { const r = await confirmDialog('Reopen period', `Reopen ${MONTHS_LONG[b.dataset.reopen - 1]} ${year}? This is recorded in the audit trail.`, { danger: true, okText: 'Reopen', input: 'Authorisation reason (required)' }); if (r) act('/periods/reopen', { year, month: +b.dataset.reopen, reason: r }, 'Period reopened'); }; });
  const an = $('#annual', box);
  if (an) an.onclick = async () => { if (await confirmDialog('Annual closing', `Post the FY${year} closing entry and close December ${year}? January–November must already be closed.`, { okText: 'Run annual closing' })) act('/periods/annual-close', { year }, 'Fiscal year closed'); };
}

async function monthEnd_(box, year, month, d) {
  const el = $('#me', box);
  const asOf = monthEnd(year, month);
  const pm = d.months.find((m) => m.month === month);
  const closed = pm.status === 'CLOSED';
  const [dep, fxp, val] = await Promise.all([capi(`/depreciation?year=${year}&month=${month}`), capi(`/fx-revaluation?as_of=${asOf}`), capi(`/validation?as_of=${asOf}`)]);
  const rvDone = fxp.history.find((h) => h.date === asOf && h.status !== 'VOID');
  const fxNeeded = fxp.lines.some((l) => l.difference);
  const pending = (pm.journals.DRAFT || 0) + (pm.journals.SUBMITTED || 0);
  const ck = (ok, txt) => `<span class="ck ${ok ? 'ok' : 'warn'}" title="${ok ? 'Done' : 'Open'}">${ok ? '✓' : '!'}</span><span class="sr-only">${ok ? 'Done' : 'Open'}</span>${txt}`;
  const depOk = !!dep.existing_run || !dep.items.length;
  const fxOk = !!rvDone || !fxp.lines.length;
  const checks = val.checks.filter((c) => !c.info);
  el.innerHTML = `<ul class="checklist">
    <li>${ck(depOk, `<div class="grow"><b>Fixed asset depreciation</b><div class="dim small">${dep.existing_run ? `Run ${esc(dep.existing_run.number)} · ${dep.existing_run.status}` : dep.items.length ? `${dep.items.length} assets, ${money(dep.total)} to book` : 'Nothing to depreciate'}</div></div>`)}
      ${dep.existing_run ? `<a href="#/journals/${dep.existing_run.journal_id}">Open journal →</a>` : dep.items.length ? `<a class="btn btn-sm" href="#/assets?tab=depreciation&year=${year}&month=${month}">Review &amp; run →</a>` : ''}</li>
    <li>${ck(fxOk, `<div class="grow"><b>Foreign-currency revaluation</b><div class="dim small">${!fxp.lines.length ? 'No foreign-currency accounts'
      : rvDone ? `Revalued: <a href="#/journals/${rvDone.id}">${esc(rvDone.number)}</a> ${statusBadge(rvDone.status)}`
        : `${fxp.lines.map((l) => `${esc(l.code)} ${esc(l.currency)} ${(l.fc_balance / 100).toLocaleString('id-ID', { minimumFractionDigits: 2 })}`).join(' · ')} at closing rate`}</div></div>`)}
      ${fxp.lines.length && !rvDone && !closed && can.write() ? `<span class="row" style="gap:6px">${Object.entries(fxp.rates).map(([c, r]) => `<label class="inline small">${c}<input class="num fx-rate" data-c="${c}" value="${r}" style="width:110px"></label>`).join('')}
        <button class="btn btn-sm" id="fx-prev">Preview</button></span>` : ''}</li>
    <li>${ck(!pending, `<div class="grow"><b>No unposted journals in the month</b><div class="dim small">${pending ? `${pm.journals.DRAFT || 0} draft · ${pm.journals.SUBMITTED || 0} awaiting approval` : 'All journals posted, voided or rejected'}</div></div>`)}
      ${pending ? `<a href="#/journals?from=${year}-${String(month).padStart(2, '0')}-01&to=${asOf}&status=${pm.journals.SUBMITTED ? 'SUBMITTED' : 'DRAFT'}">Review →</a>` : ''}</li>
    ${checks.map((c) => `<li>${ck(c.ok, `<div class="grow">${esc(c.label)}${c.ok ? '' : `<div class="dim small">${esc(c.detail)}</div>`}</div>`)}</li>`).join('')}
  </ul><div id="fx-out"></div>
  <div class="row" style="margin-top:12px"><span class="spacer"></span>${closed ? '<span class="badge b-closed">Period closed</span>'
    : can.approve() ? `<button class="btn btn-gold" id="me-close" ${depOk && fxOk && !pending && checks.every((c) => c.ok) ? '' : 'title="Some tasks are still open"'}>Close ${MONTHS_LONG[month - 1]} ${year}</button>` : ''}</div>`;
  const prev = $('#fx-prev', el);
  if (prev) {
    prev.onclick = async () => {
      const rates = Object.fromEntries([...el.querySelectorAll('.fx-rate')].map((i) => [i.dataset.c, i.value.replace(/\./g, '').replace(',', '.')]));
      try {
        const p = await capi(`/fx-revaluation?as_of=${asOf}&${Object.entries(rates).map(([c, r]) => `rate_${c}=${encodeURIComponent(r)}`).join('&')}`);
        $('#fx-out', el).innerHTML = `<div class="table-wrap" style="margin-top:10px"><table class="t"><thead><tr><th>Account</th><th class="num">FC balance</th><th class="num">IDR (books)</th><th class="num">Rate</th><th class="num">IDR (revalued)</th><th class="num">Gain / (loss)</th></tr></thead><tbody>
          ${p.lines.map((l) => `<tr><td><span class="mono">${esc(l.code)}</span> ${esc(l.name)}</td><td class="num">${l.currency} ${(l.fc_balance / 100).toLocaleString('id-ID', { minimumFractionDigits: 2 })}</td><td class="num">${money(l.idr_balance)}</td><td class="num">${l.rate.toLocaleString('id-ID')}</td><td class="num">${money(l.revalued)}</td><td class="num ${l.difference < 0 ? 'neg' : ''}">${money(l.difference)}</td></tr>`).join('')}
          </tbody><tfoot><tr><td colspan="5">Net unrealised gain / (loss) → ${esc(p.gain_account || '')} / ${esc(p.loss_account || '')}</td><td class="num">${money(p.net)}</td></tr></tfoot></table></div>
          <div class="row" style="margin-top:8px"><span class="dim small">Posted as one FX revaluation journal (type RV) dated ${fmtDate(asOf)}, through the approval workflow. No reversal is needed next month.</span><span class="spacer"></span>
          ${p.net ? '<button class="btn btn-gold btn-sm" id="fx-run">Create revaluation journal</button>' : '<span class="dim">No difference at these rates.</span>'}</div>`;
        const run = $('#fx-run', el);
        if (run) run.onclick = async () => {
          try {
            const r = await capi('/fx-revaluation', { method: 'POST', body: { as_of: asOf, rates, submit: true } });
            toast('Revaluation journal created and submitted', 'ok');
            window.dispatchEvent(new Event('app:pending'));
            go(`#/journals/${r.journal_id}`);
          } catch (err) { errToast(err); }
        };
      } catch (err) { errToast(err); }
    };
  }
  const cl = $('#me-close', el);
  if (cl) cl.onclick = () => { const b = box.querySelector(`[data-close="${month}"]`); if (b) b.click(); else toast('Close earlier months first (months close in order).'); };
}

async function workflow(box) {
  const st = state.lookups.settings;
  const dis = can.admin() ? '' : 'disabled';
  box.innerHTML = `<form class="card" id="wf" style="max-width:720px"><div class="card-head"><h3>Journal approval workflow</h3><span class="sub">${can.admin() ? 'Administrator' : 'Read only'}</span></div>
    <label class="inline" style="margin-bottom:10px"><input type="checkbox" name="approval_required" ${st.approval_required === '1' ? 'checked' : ''} ${dis}> Approval required — submitted journals wait for an approver (otherwise they are posted automatically on submit)</label>
    <label class="inline"><input type="checkbox" name="segregation_of_duties" ${st.segregation_of_duties === '1' ? 'checked' : ''} ${dis}> Segregation of duties — the preparer of a journal cannot approve it</label>
    ${can.admin() ? '<div class="row" style="margin-top:14px"><span class="spacer"></span><button class="btn btn-gold">Save</button></div>' : ''}</form>
    <div class="card" style="margin-top:16px;max-width:720px"><h3>Role permissions</h3><div class="table-wrap" style="margin-top:10px"><table class="t"><thead><tr><th>Capability</th><th>Admin</th><th>Accountant</th><th>Approver</th><th>Viewer</th></tr></thead><tbody>
    ${[['View reports & ledgers', 1, 1, 1, 1], ['Create / edit / submit journals, COA, budgets, CaLK narratives', 1, 1, 0, 0], ['Approve / reject journals', 1, 0, 1, 0], ['Close periods, annual closing', 1, 0, 1, 0],
      ['Reopen closed periods', 1, 0, 0, 0], ['Configure ratios & tax codes', 1, 0, 1, 0], ['Users, company profile, workflow & tax scheme', 1, 0, 0, 0], ['View audit trail', 1, 0, 1, 1]]
      .map(([l, ...r]) => `<tr><td>${l}</td>${r.map((x) => `<td>${x ? '<span class="pos">✓</span>' : '<span class="dim">—</span>'}</td>`).join('')}</tr>`).join('')}</tbody></table></div></div>`;
  $('#wf', box).addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    try { await capi('/settings', { method: 'PUT', body: { approval_required: f.approval_required ? '1' : '0', segregation_of_duties: f.segregation_of_duties ? '1' : '0' } }); state.lookups = await capi('/lookups'); toast('Workflow settings saved', 'ok'); } catch (err) { errToast(err); }
  });
}

async function users(box) {
  const d = await api('/api/users');
  box.innerHTML = `<div class="row" style="margin-bottom:12px"><span class="spacer"></span><button class="btn btn-gold" id="add">+ New user</button></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Username</th><th>Full name</th><th>Role</th><th>Status</th><th>Created</th><th></th></tr></thead><tbody>
    ${d.users.map((u) => `<tr><td class="mono">${esc(u.username)}</td><td>${esc(u.full_name)}</td><td>${esc(u.role)}</td><td>${u.is_active ? '<span class="badge b-posted">Active</span>' : '<span class="badge b-void">Disabled</span>'}</td><td class="small dim">${fmtDateTime(u.created_at)}</td><td><button class="btn btn-sm" data-u="${u.id}">Edit</button></td></tr>`).join('')}
    </tbody></table></div>`;
  const edit = (u) => modal({
    title: u ? `Edit ${u.username}` : 'New user',
    body: `<form id="uf" class="form-grid">${u ? '' : '<label>Username<input name="username" required></label>'}
      <label class="span2">Full name<input name="full_name" value="${esc(u?.full_name || '')}" required></label>
      <label>Role<select name="role">${options(['admin', 'accountant', 'approver', 'viewer'], u?.role || 'accountant')}</select></label>
      <label>${u ? 'Reset password (optional)' : 'Password'}<input type="password" name="password" autocomplete="new-password" ${u ? '' : 'required'}></label>
      ${u ? `<label class="inline"><input type="checkbox" name="is_active" ${u.is_active ? 'checked' : ''}> Active</label>` : ''}</form><div class="form-error" id="uf-err"></div>`,
    foot: '<button class="btn" data-close>Cancel</button><button class="btn btn-gold" id="uf-save">Save</button>',
    onOpen: (el, close) => {
      $('#uf-save', el).onclick = async () => {
        const f = formData($('#uf', el));
        if (!f.password) delete f.password;
        try { if (u) await api(`/api/users/${u.id}`, { method: 'PUT', body: f }); else await api('/api/users', { method: 'POST', body: f }); close(); toast('User saved', 'ok'); users(box); } catch (err) { $('#uf-err', el).textContent = err.message; }
      };
    },
  });
  on(box, 'click', '[data-u]', (e, b) => edit(d.users.find((x) => x.id === +b.dataset.u)));
  $('#add', box).onclick = () => edit(null);
}

async function audit(box) {
  if (state.user.role === 'accountant') { box.innerHTML = '<div class="alert warn">The audit trail is available to administrators, approvers and auditors.</div>'; return; }
  const q = qs();
  const page = +(q.get('page') || 1), search = q.get('q') || '', entity = q.get('entity') || '';
  const d = await api(`/api/audit?company=${state.cid}&page=${page}${search ? `&q=${encodeURIComponent(search)}` : ''}${entity ? `&entity=${entity}` : ''}`);
  box.innerHTML = `<div class="filters"><label style="min-width:240px">Search<input id="s" value="${esc(search)}" placeholder="User, id, details…"></label>
    <label>Entity<select id="e">${options(['', 'journal', 'account', 'period', 'fiscal_year', 'calk_note', 'budget', 'settings', 'tax_code', 'ratio_config', 'user', 'company', 'report'], entity, { label: (x) => x || 'All' })}</select></label>
    <button class="btn btn-primary" id="go">Filter</button></div>
    <div class="table-wrap"><table class="t"><thead><tr><th>Timestamp (UTC)</th><th>User</th><th>Action</th><th>Entity</th><th>Details</th><th>IP</th></tr></thead><tbody>
    ${d.items.map((a) => `<tr class="${a.entity === 'journal' ? 'clickable' : ''}" data-j="${a.entity === 'journal' ? a.entity_id : ''}"><td class="small">${fmtDateTime(a.ts)}</td><td>${esc(a.user_name || '—')}</td><td><b>${esc(a.action)}</b></td><td>${esc(a.entity)} <span class="mono dim">${esc(a.entity_id || '')}</span></td>
      <td class="small dim mono" style="max-width:520px;word-break:break-all">${esc((a.details || '').slice(0, 260))}</td><td class="small dim">${esc(a.ip || '')}</td></tr>`).join('')}
    </tbody></table></div>`;
  box.appendChild(pager(d.total, d.page, d.size, (p) => { setQs({ tab: 'audit', page: p, q: search, entity }); audit(box); }));
  $('#go', box).onclick = () => { setQs({ tab: 'audit', q: $('#s', box).value, entity: $('#e', box).value }); audit(box); };
  on(box, 'click', 'tr[data-j]', (e, tr) => tr.dataset.j && go(`#/journals/${tr.dataset.j}`));
}

async function account(box) {
  box.innerHTML = `<form class="card" id="pf" style="max-width:520px"><div class="card-head"><h3>Change password</h3></div>
    <div class="form-grid"><label class="full">Current password<input type="password" name="old_password" autocomplete="current-password" required></label>
    <label class="full">New password<input type="password" name="new_password" autocomplete="new-password" required minlength="8"></label></div>
    <div class="dim small" style="margin-top:8px">At least 8 characters with letters and digits. Passwords are stored as salted PBKDF2-SHA256 hashes.</div>
    <div class="form-error" id="pf-err"></div><div class="row" style="margin-top:12px"><span class="spacer"></span><button class="btn btn-gold">Update password</button></div></form>`;
  $('#pf', box).addEventListener('submit', async (e) => {
    e.preventDefault();
    try { await api('/api/me/password', { method: 'POST', body: formData(e.target) }); e.target.reset(); toast('Password updated', 'ok'); } catch (err) { $('#pf-err', box).textContent = err.message; }
  });
}

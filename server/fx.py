"""Month-end revaluation of foreign-currency monetary accounts (PSAK 221 /
IAS 21).

An account with a currency other than IDR is posted only in journals of its
own currency, so its foreign-currency balance is the sum of the FC amounts of
those lines plus its FC opening balance. Revaluation brings the IDR balance to
FC balance x closing rate. The entry is computed against the full IDR balance
(earlier revaluations included), so it never needs reversing: running it
again at the next month-end books only the new difference.

Every foreign-currency account is treated as monetary (cash, receivables,
payables, loans). Non-monetary items (prepayments, inventory, fixed assets)
must not be given a foreign currency."""
from db import rows
from ledger import AccountingError, Book, create_journal, submit_journal, audit, parse_date


def closing_rate(conn, currency, as_of):
    r = conn.execute("SELECT rate FROM fx_rates WHERE currency=? AND date<=? ORDER BY date DESC LIMIT 1",
                     (currency, as_of)).fetchone()
    if r:
        return r[0]
    r = conn.execute("SELECT rate FROM currencies WHERE code=?", (currency,)).fetchone()
    return r[0] if r else None


def fc_balances(conn, company_id, as_of):
    """{account_id: debit-positive FC balance in minor units} for FC accounts."""
    out = {}
    for a in conn.execute("SELECT id, opening_balance_fc, normal_balance FROM accounts WHERE company_id=? AND currency<>'IDR' "
                          "AND is_header=0", (company_id,)):
        out[a['id']] = a['opening_balance_fc'] if a['normal_balance'] == 'D' else -a['opening_balance_fc']
    for r in conn.execute(
            "SELECT l.account_id, SUM(l.debit_fc)-SUM(l.credit_fc) v FROM journal_lines l JOIN journals j ON j.id=l.journal_id "
            "JOIN accounts a ON a.id=l.account_id WHERE j.company_id=? AND j.status='POSTED' AND j.scope='ENTITY' "
            "AND j.date<=? AND a.currency<>'IDR' AND j.currency=a.currency GROUP BY l.account_id", (company_id, as_of)):
        out[r['account_id']] = out.get(r['account_id'], 0) + r['v']
    return out


def _gain_loss_accounts(conn, company_id):
    g = conn.execute("SELECT id, code FROM accounts WHERE company_id=? AND account_type='FX_GAIN' AND is_header=0 "
                     "AND is_active=1 ORDER BY code LIMIT 1", (company_id,)).fetchone()
    l = conn.execute("SELECT id, code FROM accounts WHERE company_id=? AND account_type='FX_LOSS' AND is_header=0 "
                     "AND is_active=1 ORDER BY code LIMIT 1", (company_id,)).fetchone()
    return g, l


def preview(conn, company_id, as_of, rates=None):
    as_of = parse_date(as_of).isoformat()
    rates = {k.upper(): float(v) for k, v in (rates or {}).items() if v not in (None, '')}
    accts = rows(conn.execute("SELECT id, code, name, currency, category FROM accounts WHERE company_id=? AND currency<>'IDR' "
                              "AND is_header=0 ORDER BY code", (company_id,)))
    book = Book(conn, [company_id])
    cum = book.cumulative(as_of)
    fc = fc_balances(conn, company_id, as_of)
    lines, used = [], {}
    for a in accts:
        rate = rates.get(a['currency']) or closing_rate(conn, a['currency'], as_of)
        if not rate or rate <= 0:
            raise AccountingError(f"No closing rate for {a['currency']}.")
        used[a['currency']] = rate
        fcb = fc.get(a['id'], 0)
        idr = cum.get(a['code'], 0)
        target = round(fcb * rate)
        lines.append({'account_id': a['id'], 'code': a['code'], 'name': a['name'], 'currency': a['currency'],
                      'fc_balance': fcb, 'idr_balance': idr, 'rate': rate, 'revalued': target, 'difference': target - idr,
                      'implied_rate': round(idr / fcb, 4) if fcb else None})
    pending = rows(conn.execute("SELECT id, number, date, status FROM journals WHERE company_id=? AND journal_type='RV' "
                                "AND status IN ('DRAFT','SUBMITTED')", (company_id,)))
    history = rows(conn.execute("SELECT id, number, date, status, total, description FROM journals WHERE company_id=? "
                                "AND journal_type='RV' AND status<>'VOID' ORDER BY date DESC, id DESC LIMIT 24", (company_id,)))
    g, l = _gain_loss_accounts(conn, company_id)
    return {'as_of': as_of, 'lines': lines, 'rates': used, 'net': sum(x['difference'] for x in lines),
            'pending': pending, 'history': history,
            'gain_account': g[1] if g else None, 'loss_account': l[1] if l else None,
            'rate_history': rows(conn.execute("SELECT currency, date, rate, source FROM fx_rates ORDER BY date DESC LIMIT 60"))}


def run(conn, company_id, user, as_of, rates=None, submit=True, ip=None):
    pv = preview(conn, company_id, as_of, rates)
    if pv['pending']:
        raise AccountingError(f"Revaluation {pv['pending'][0]['number']} is still {pv['pending'][0]['status']}; approve or "
                              "void it first.", status=409)
    diffs = [x for x in pv['lines'] if x['difference']]
    if not diffs:
        raise AccountingError("No revaluation difference at this rate.", status=409)
    g, l = _gain_loss_accounts(conn, company_id)
    if not g or not l:
        raise AccountingError("The chart of accounts needs an FX_GAIN and an FX_LOSS account.")
    # a debit to the account (asset up / liability down) is a gain, a credit a loss
    lines = []
    for x in diffs:
        d = x['difference']
        lines.append({'account_id': x['account_id'], 'debit': d / 100 if d > 0 else 0, 'credit': -d / 100 if d < 0 else 0,
                      'description': f"Revaluasi {x['currency']} {x['fc_balance']/100:,.2f} @ {x['rate']:,.4f}"})
    net = sum(x['difference'] for x in diffs)
    gain = sum(x['difference'] for x in diffs if x['difference'] > 0)
    loss = -sum(x['difference'] for x in diffs if x['difference'] < 0)
    # gains and losses are presented gross, one line each
    if gain:
        lines.append({'account_id': g[0], 'credit': gain / 100, 'description': 'Laba selisih kurs belum terealisasi'})
    if loss:
        lines.append({'account_id': l[0], 'debit': loss / 100, 'description': 'Rugi selisih kurs belum terealisasi'})
    rates_txt = ', '.join(f"{c} {r:,.2f}" for c, r in pv['rates'].items())
    jid = create_journal(conn, company_id, user, {
        'date': pv['as_of'], 'journal_type': 'RV', 'reference': f"FXREV-{pv['as_of']}",
        'description': f"Revaluasi akun valas per {pv['as_of']} (kurs penutup: {rates_txt})", 'lines': lines}, ip, system=True)
    for cur, rate in pv['rates'].items():
        conn.execute("INSERT INTO fx_rates(currency,date,rate,source) VALUES (?,?,?,'REVALUATION') "
                     "ON CONFLICT(currency,date) DO UPDATE SET rate=excluded.rate, source=excluded.source", (cur, pv['as_of'], rate))
    audit(conn, user['id'], company_id, 'FX_REVALUATION', 'journal', jid,
          {'as_of': pv['as_of'], 'rates': pv['rates'], 'net': net}, ip)
    if submit:
        submit_journal(conn, company_id, user, jid, ip)
    return {'journal_id': jid, 'net': net}


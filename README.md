# catatan.id — Enterprise Ledger

A working double-entry accounting and financial reporting system for Indonesian companies (SAK/PSAK, PPN, PPh). Every report, from the trial balance to the statements, notes (CaLK), dashboard, ratios, tax and consolidation, is computed live from **one source of truth**: posted journal lines plus the opening balances in the COA. No report keeps its own copy of the numbers.

## Running it

Requirements: **Python 3.9+** only. There are no third-party packages, no Node and no build step.

```bash
python3 server/app.py                # http://127.0.0.1:8080
python3 server/app.py --port 9000    # different port
python3 server/app.py --dev          # development mode: login skipped (runs as admin); on Windows: double-click dev.cmd
python3 server/seed.py --reset       # rebuild the demo database
python3 -m unittest discover -s tests -v   # API test suite (uses a temporary DB)
```

Development mode (`--dev` or `CATATAN_DEV=1`) skips the login screen: a request without a session runs as `admin` (or the user named in `CATATAN_DEV_USER`). Signing in still works, so you can switch roles; any active user signs in with the username alone (the password is ignored). The server refuses to start in this mode on a non-loopback host, and each such sign-in is recorded in the audit trail as `LOGIN_DEV`. Do not use it in production.

On first start, the server creates `data/catatan.db` (SQLite) with demo data.

### Demo users (password `Demo#2026`)

| User | Role | Can do |
|---|---|---|
| `admin` | Administrator | Everything: master data, users, reopen periods, settings |
| `akuntan` | Accountant | Create and edit journals, COA, budgets, CaLK narratives, import |
| `approver` | Approver | Approve or reject journals, close periods |
| `auditor` | Viewer | Read-only access to every report |

### Demo data

- **PT Arunika Niaga Nusantara** (ANN): the parent company, a trading business under SAK Indonesia with the normal PPh Badan rate.
- **PT Arunika Logistik Indonesia** (ALI): a subsidiary owned 100%, a services business under SAK EP. It gets the Article 31E facility and uses PPN Besaran Tertentu.
- There are 1,641 journals from January 2025 to 18 December 2026, covering sales, purchases, payroll, withholding taxes, loans, a USD export, intercompany services and a dividend. They also include monthly depreciation runs from the asset register and month-end USD revaluation. Every sale and purchase of goods is booked per item with quantities, and issues are valued at moving-average cost.
- Subledgers: ANN has 8 customers and 3 suppliers, and ALI has 4 customers and 1 supplier. Credit terms and limits are set, and collection speeds vary, so the aging shows real overdue balances. The fixed-asset register holds 10 assets at ANN and 3 at ALI, including migrated assets, fiscal groups 1–4, a building and a renovation.
- Inventory: ANN has 10 trading items (laptops, servers, network equipment), a discontinued laptop sold off below cost, and 3 spare parts, in two warehouses (Jakarta, Surabaya). Stock moves to Surabaya by a monthly transfer, and Surabaya-branch sales ship from there. ALI has 3 fleet spare parts. Some items are out of stock or below their reorder level at 18 December 2026.
- Purchasing: every ANN purchase of goods runs PO → goods receipt → supplier invoice, a few with a small price difference. At 18 December 2026 one order is partly received and not yet billed (in GRNI) and another is approved and awaiting delivery. NRV reviews were booked at 31 December 2025 and 30 June 2026.
- PT Delta Infra Mandiri disputes one invoice from April 2026. Its later payments are matched to its other invoices, so the disputed invoice stays open and is more than 200 days overdue.
- FY2025 is closed, and the closing journal is in place. January to October 2026 are closed. December 2026 contains draft journals and journals waiting for approval.

## Modules (sidebar)

| Menu | What it does |
|---|---|
| Dashboard | 9 KPIs with YoY change and a sparkline, 10 charts, filters (year, month range, branch, presets). Every KPI and chart point drills down to statements, ledger or journals. It also has MoM and YoY tables, the top cost drivers, and export to Excel or PDF. |
| Master Data Perusahaan | Company profile: one **Edit** button opens every field, then Save / Cancel. **Status perusahaan**: Induk Perusahaan, Entitas Anak Langsung, Entitas Anak Tidak Langsung (held through a direct subsidiary) or Entitas Asosiasi (with its investor); subsidiaries are consolidated, associates are not. Required fields cannot be emptied; the functional currency and go-live date change only before the first journal. **Delete Profil Perusahaan** archives the company (books and audit trail kept; refused while it owns other companies, has pending journals, or is the last one). Add / Edit / Delete for branches, cost centers and currencies; records in use cannot be deleted. All admin-only and audited. |
| Chart of Accounts | Account hierarchy, category, type, normal balance, FS and cash-flow mapping, fiscal treatment, related-party flag. Opening balances are entered on the Trial Balance page (From = go-live date). Category and normal balance lock once an account is used. |
| Transactions | GJ, CR, CD, SJ, PJ, BK, AR, AP, FA, IV, PY, TX and AJ, with quick templates that apply the configured tax rates. The sales, purchase and stock templates take item lines (item, quantity, price), and cost of sales comes from the server at moving-average cost. Each line has a subledger cell: customer or supplier plus the invoice it settles, or item and quantity. The flow is Draft → Submitted → Posted or Rejected, with void and reversal. It covers attachments, Excel/CSV import and voucher printing. |
| General Ledger and Trial Balance | Running balances, account range, branch and cost-center filters, drill-down to the journal, a balance check |
| Receivables & Payables | Customer and supplier master (terms, credit limit, NPWP, related-party link). AR and AP aging (current, 1–30, 31–60, 61–90, >90 days), DSO and DPO, and partner statements with open items. A receipt or payment can be matched to a specific invoice. Each subledger is reconciled to its GL control account. |
| Purchasing | Purchase orders with approval by someone other than the creator, goods receipt into a warehouse (Dr inventory at PO price / Cr GRNI), supplier invoice with a **three-way match** (quantity ≤ received and not yet invoiced, price within a tolerance, default ±2%, duplicate supplier invoice numbers refused) and the difference to purchase price variance. The GRNI register is reconciled to its account. |
| Inventory | Item master (unit, category, accounts, list price, reorder level, go-live opening, e-Faktur codes). Shows quantity, average cost and value on hand, days of cover, year-to-date sales and margin by item, and a stock card per item with the running average. The stock ledger is reconciled to the inventory accounts. Warehouses: quantities per warehouse, transfers (IV quick entry). **NRV review** (PSAK 202): cost vs estimated selling price less costs to sell, slow-movers flagged, and the allowance adjusted by one journal. |
| Fixed Assets | Asset register with commercial depreciation (straight-line or declining balance) and fiscal depreciation (PMK 72/2023 groups 1–4, permanent and non-permanent buildings). It covers the monthly depreciation run, disposal with gain or loss, a per-asset schedule and a commercial vs fiscal comparison. The register is reconciled to the GL. |
| Financial Statements | Balance sheet, income statement (actual, prior year, budget, % of revenue, monthly trend), indirect cash flow and statement of changes in equity. Each line expands to its accounts and then to the GL. |
| Notes to FS (CaLK) | 15 notes generated from the ledger with comparatives and editable narratives. Each note checks itself against the balance sheet and income statement. Export to Word and PDF. |
| Financial Analysis | 12 configurable ratios with green, yellow and red status and a trend, plus custom formulas (run in a sandbox) |
| Budget & Forecast | Budget vs actual, achievement and a run-rate forecast. Budgets can be generated from prior-year actuals × growth. |
| Tax Management | PPN monthly recap, withholding tax recap, **e-Faktur XML** of output tax invoices for Coretax import and the **bukti potong register** (PPh 23 / 4(2)) per masa pajak, each flagged where data is missing, fiscal reconciliation for PPh Badan (Normal, Article 31E, PP 55), configurable tax codes and rates |
| Consolidation | Worksheet with the entity columns, eliminations (intercompany balances, revenue and expense, investment vs share capital) and the consolidated result |
| Reports | Full statements pack (Excel with 5 sheets) and CaLK (Word) |
| Settings | Internal-control checks, period close with a **month-end checklist** (depreciation, FX revaluation, pending journals, validation), reopen and annual closing, workflow options, users, audit trail, password |

## Architecture

```
server/
  app.py        HTTP server and JSON API (stdlib http.server), auth, RBAC, static files
  db.py         SQLite schema and transactions (WAL, foreign keys)
  ledger.py     Posting engine: validation, workflow, periods, closing, audit
  reports.py    TB, BS, IS, CF, SCE, ratios, dashboard, tax, consolidation, validation
  calk.py       Notes to the financial statements
  subledger.py  AR/AP partners, FIFO aging, statements, control-account reconciliation
  inventory.py  Items, warehouses, moving-average costing, stock availability, stock card, NRV review
  procurement.py Purchase orders, goods receipts, three-way match, GRNI register
  taxdocs.py    e-Faktur (Coretax XML) and withholding-slip register from posted journals
  assets.py     Fixed-asset register, commercial and fiscal schedules, depreciation run, disposal
  fx.py         Month-end revaluation of foreign-currency monetary balances
  exporters.py  Native .xlsx and .docx writers, .xlsx/.csv reader
  seed.py       Demo companies, COA template, generated transactions
web/            Vanilla ES-module SPA, hand-built SVG charts, dark theme
tests/          API tests (workflow, controls, subledgers, invoice matching, inventory, warehouses, purchasing, NRV, depreciation, FX, e-Faktur, reconciliation)
```

- **Amounts** are stored as integers in sen (×100), so no floating-point rounding is involved.
- **Cash flow (indirect method)** comes from balance-sheet movements grouped by each account's cash-flow mapping. Ending cash is reconciled to the balance sheet on every run.
- **Retained earnings** are built from cumulative profit and loss. The annual-closing journal (type `CL`) is excluded from P&L, cash flow and SCE, so restating a closed year cannot double-count.
- **Subledgers are not a second ledger.** Customer and supplier balances come from the same journal lines through a partner on each line. A line on an AR or AP control account cannot be saved without a partner, so the subledger always ties to the GL. Aging applies settlements FIFO to the earliest due invoice. The due date is the invoice's due date, or the invoice date plus the partner's terms.
- **Invoice matching**: a settlement line can name the invoice it pays (`applies_to`). Aging applies those matches first. The remaining payments go, in date order, to the invoices already open at the time, earliest due first; anything left over is an advance for later invoices. A reversal points at the journal it reverses, so a reversed invoice closes itself and a reversed receipt reopens what it paid. On save, a match must name a posted invoice of the same partner and account, go in the opposite direction, and not exceed what is still unpaid.
- **Inventory has no separate stock table.** A movement is a journal line on an inventory account that carries `item_id` and a signed `qty`, and its IDR amount is the movement's value. Lines on inventory accounts need an item. Revenue and cost-of-sales lines may carry one too, for margin by item. An issue must equal the moving-average cost, value on hand × qty ÷ qty on hand (the last unit takes the remaining value). The quantity must be available, meaning posted stock less issues already waiting in drafts or for approval. A reversal keeps the original cost.
- **Warehouses**: an inventory line also carries a warehouse (the default one when not given). Availability is checked per warehouse; cost stays one moving average per item across the company, so a transfer (credit one warehouse, debit another at the same cost) changes no balance.
- **Purchasing** keeps commitments out of the ledger: a purchase order makes no journal. The goods receipt (type `GR`, only created from a PO) books Dr inventory / Cr GRNI at PO price; the supplier invoice books Dr GRNI at PO price, the difference to purchase price variance, Dr PPN Masukan / Cr AP. Each journal is linked to the PO lines it fulfils, and a PO-generated journal cannot be edited (void it and record it again), so the order, the stock and the GRNI register stay matched. A voided or reversed journal drops out of the match.
- **NRV**: the estimated selling price is the reviewer's estimate, else the average selling price over the last 90 days, else the list price. The write-down per item is cost − NRV when positive; the allowance (contra-inventory) is adjusted to the total by one AJ journal; the next review releases it once the goods are sold. The loss is a temporary fiscal difference.
- **e-Faktur**: each posted journal that credits PPN Keluaran becomes one faktur. Its revenue lines are the goods and services, with item, quantity and unit when tagged. The transaction code and DPP nilai lain follow the effective rate (04 = 12% × 11/12). Returns and reversed invoices are listed for a Nota Retur or cancellation instead.
- **Depreciation** uses cumulative catch-up: each run books the scheduled cumulative amount up to the month, less what earlier valid runs already booked. A missed month, a rejected run or a voided run therefore corrects itself. Once depreciation is booked, an asset's financial fields are locked. Fiscal depreciation starts in the acquisition month and uses calendar tax years. The commercial − fiscal difference flows into the fiscal reconciliation as a temporary difference.
- **FX revaluation** (journal type `RV`, generated by the system) restates every foreign-currency account to the closing rate. It is computed against the full IDR carrying amount, so no auto-reversal is needed. Revaluation of cash is shown separately in the cash flow as *effect of exchange-rate changes on cash*.
- **Consolidation** is computed live from the entity ledgers. Elimination entries are generated from account types (`IC_*`, `INVESTMENT_SUBSIDIARY`).

## Controls and security

- Every journal is checked to be balanced, postable and free of two-sided lines. Header and inactive accounts are blocked. Closed periods are locked.
- A posted journal cannot be edited. It can only be corrected by reversal, and each journal can be reversed once.
- Segregation of duties (on by default): nobody can approve their own journal.
- A period closes only when no drafts or submitted journals are pending in it. Reopening is admin-only, works on the latest closed period first, and requires a reason that is audited.
- Every create, change, submit, approve, reject, void, reverse, attach, import, close and reopen is written to the audit trail with the user, the time and the details.
- Passwords are hashed with PBKDF2-SHA256 (200k iterations). Sessions use an HttpOnly, SameSite=Strict cookie, the server stores only a hash of the token, and sessions last 10 hours. Login locks after 5 failures in 5 minutes.
- Every change request must carry a CSRF header. The Content-Security-Policy is `script-src 'self'`. Attachments are checked against a type allow-list and limited to 5 MB.
- The server binds to `127.0.0.1` by default.

## Known limitations

- **PDF** export uses the browser's print dialog (print stylesheet → "Save as PDF"). There is no server-side PDF engine, so the project stays free of dependencies.
- **FX revaluation** treats every foreign-currency account as a monetary item. Non-monetary items, such as foreign-currency prepayments, should not be marked with a foreign currency.
- **Invoice matching** is one invoice per settlement line. To settle several invoices, split the receipt into several lines. Go-live open items cannot be named and are settled FIFO.
- **Fixed assets**: a change in estimate (useful life or residual value) after depreciation has started is locked rather than applied prospectively. A disposal does not create the PPN output on the sale, which needs its own SJ. Impairment and revaluation models (PSAK 16 revaluation, PSAK 48) are not implemented.
- **Inventory** has no batches, serial numbers or bins, and costs are not kept per warehouse. A transfer is immediate (no goods-in-transit). Landed costs must be added to the purchase line by hand. The moving-average and stock checks run when a journal is saved, so back-dating a receipt does not revalue issues that were already booked; the stock card flags any issue that is no longer at average cost. The NRV allowance is one amount per company: it is not allocated to items on the stock card.
- **Purchasing**: a supplier invoice is matched to one PO (an invoice spanning several orders must be split), no purchase returns against a receipt (reverse the receipt and record it again), and no automatic accrual of open receipts in a foreign currency. Services and non-stock items are not ordered through POs.
- **e-Faktur / e-Bupot**: the XML follows the layout of Coretax's bulk import (TaxInvoiceBulk). DJP revises that schema and its reference codes (goods, service and unit codes, transaction codes), so check the file with the current converter before uploading. PPN besaran tertentu (code 05) is always flagged for review. The bukti potong list is a register to key into Coretax, not an import file. Nothing is sent to DJP from the application.
- **Tax**: the fiscal reconciliation uses each account's fiscal-treatment setting. Users must review it, and it does not replace an e-Faktur, e-Bupot or SPT filing.
- **Deployment**: the server is a single process on SQLite, suited to one company or a small team. Running it for more users needs a reverse proxy with TLS, and the database should move to PostgreSQL.

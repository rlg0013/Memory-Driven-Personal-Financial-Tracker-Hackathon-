# CatMoney

CatMoney is a local finance dashboard for exploring synthetic bank SMS, spending
patterns, transaction relationships and savings goals. FastAPI serves both the
dashboard and the API. Data lives in `backend/local_graph.sqlite3` on this machine.

## Start on Windows

Use Python 3.14 and PowerShell from the repository root. First-time setup takes
two commands. Skip the first if you already have a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
```

Double-click `Start-CatMoney.cmd` and open the dashboard address it prints.
Keep that window open. If the browser reports a refused connection after a
restart, run the launcher again before refreshing. Alternatively run

```powershell
.\.venv\Scripts\python.exe -X utf8 backend/main.py
```

Open the [dashboard](http://127.0.0.1:8080/dashboard/) or
[API docs](http://127.0.0.1:8080/docs). Stop the server with Ctrl+C.
On macOS or Linux, use `python3` to create the environment and
`.venv/bin/python` for the remaining Python commands.

No API key, Node installation or .env file is required. The browser downloads
Chart.js, D3, icons and fonts from public CDNs, so full rendering needs internet
access. Open the dashboard URL through the server instead of opening index.html
directly.

## Check system status

The dashboard refreshes status every 30 seconds, on focus and after assistant
requests. The CatMoney API now reports `storage` and `ai` at `GET /health`
instead of the old Mem-Brain connection flag. Empty storage is normal on a
first run. Unreadable storage returns HTTP 503. Back up the file before repair.
The check reads the local ledger without contacting OpenRouter. First access
can migrate an older JSON file as described below.
AI status describes configuration or the last request in this server process.
It cannot guarantee the next request will succeed.

## Preview and load the demo

In an empty dashboard, choose **Preview sample transactions**. The preview
shows 48 synthetic messages and ₹67,957 in spending. Cancel to leave the
ledger empty or choose **Load sample data** to save locally. The demo button
only works on an empty ledger. This is still a single-profile prototype.

### API alternative

In a second PowerShell window at the repository root, run the following against
a new empty database. Repeating the same import skips existing IDs. Use
synthetic data only. This prototype has no user isolation.

```powershell
$base = 'http://127.0.0.1:8080'
Invoke-RestMethod "$base/health"
Invoke-RestMethod "$base/sms/ingest" -Method Post -ContentType 'application/json' -InFile .\data\mock_sms.json | Select-Object parsed, stored
Invoke-RestMethod "$base/summary/2026-01"
```

Refresh the dashboard. Expect 48 records across two months, with January spending
of ₹31,363 and February spending of ₹36,594. Data persists after a restart.
See the [release plan](RELEASE_PLAN.md) for Android testing plans and regression checks.

## Understand the monthly totals

- **Money in** and **money out** include every recorded credit and debit. Their
  difference is net cash flow, which does not include an opening balance.
- **Income** counts identified earnings. Refunds, cashback, transfers and other
  unrecognized credits are shown separately. **Spent** counts gross purchases
  and other non-transfer debits. Refunds are recorded when received and are
  not matched back to the original purchase.
- In **Import SMS → Edit → Cash flow**, check the rule and correct the result
  before saving. UPI alone does not imply a transfer. Existing records use
  merchant and category hints when no explicit classification is stored.
  These are estimates from message wording. They cannot verify account ownership.
- **What changed** ranks category changes by absolute amount against the previous
  calendar month. Both months must have recorded spending. Missing periods are
  not treated as zero.
- Explicit monthly totals such as “How much did I spend in January 2026?” use
  the local ledger. Other chat answers can use a different time range. For
  the sample, January credits of ₹60,300 include ₹58,500 of income and a ₹1,800
  refund. February credits of ₹62,450 include ₹61,200 of income and ₹1,250 cashback.
  API clients that previously used `total_income` for all credits should use
  `total_credits` instead.

## Import SMS from the dashboard

1. Choose **Import SMS** on Overview or Transactions. Use synthetic data only.
2. Paste one alert per line, try the example, or choose a UTF-8 TXT or JSON
   file up to 2 MB. JSON accepts an array or the bundled `{"messages":[...]}`
   format. Each object needs `text`. Optional fields are `id`, `date` and
   `category`. Keep IDs stable across imports.
3. Choose **Review messages**. Uncheck unwanted rows. To correct a row, choose
   **Edit**, correct the amount or merchant in the message, supply a missing
   date or pick a category. **Recheck changes** runs a fresh preview.
4. Confirm the selected count and totals before choosing **Save**. Closing
   before saving discards the draft. The receipt separates saved, skipped and
   rejected messages. Skipped includes duplicates, conflicts, unchecked rows
   and unresolved review items. Open the details for individual reasons.
5. Choose **View transactions** to check the ledger. Overview includes the
   imported months. Insights compares the two most recent recorded months.

Example TXT input

```text
₹450.75 debited at ZOMATO on 2026-03-14
INR 2500 credited to SALARY on 2026-03-15
Rs 120 paid at UBER
```

The third message needs a date. Preview and confirmation are separate requests.
Confirmation rechecks duplicates inside the database transaction, so another
import can reduce the number saved. If a save times out, preview again with
the same inputs before retrying.

## Import rules

Use `POST /sms/ingest?preview=true` with the same JSON shape as the sample to
see per-message decisions without saving them. Omit the query parameter to
commit eligible rows together. Send at most 1,000 messages per batch with
stable IDs and up to 4,096 characters each. The receipt lists outcomes in
input order. Rejected and review rows are returned to the caller, not saved.
Failed payments and unrelated texts are rejected. Pending payments, reversals,
missing merchants, and missing or inconsistent dates require review. Dates can
be supplied separately or embedded as ISO or day-first dates.

Source IDs are unique within the local profile. Changed text or dates under an
existing ID trigger a conflict. Different IDs can represent identical purchases.
For single or batch messages without IDs, CatMoney uses a fingerprint of normalized
text and booking date. Reuse the same ID strategy across imports to avoid
double counting. No raw SMS body is saved by the importer.

## SQLite migration and rollback

Back up `backend/local_graph.json` before upgrading. On first access CatMoney
imports existing transactions, goals and events in one SQLite transaction.
The JSON file stays unchanged. Migration cannot recover previously rounded
paise or missing SMS IDs. New imports matching legacy date, direction, amount
and merchant are flagged as `legacy_match` for review. Existing duplicates
are preserved. Invalid legacy transactions block migration so you can correct
a copy and retry without silently losing rows.

To restore the pre-migration snapshot, stop the server and archive the SQLite
file and any journal files together outside the project. Keep the archive to
preserve changes made since migration. Restore the backed-up JSON and restart.
The restored ledger will only include records present in that snapshot.

## Optional configuration

Copy `.env.example` to `.env` at the repository root if you need overrides.
Shell variables take precedence. Restart after changes.

- Set `CATMONEY_PORT` to an available port and use it in the browser and
  PowerShell URLs. The dashboard automatically uses its server's address.
- Leave `CATMONEY_EXTERNAL_AI=false` for local processing. Enabling it allows
  OpenRouter to receive transaction summaries and chat context. The SMS
  parser runs locally. Leave keys out of Git.
- For frontend development only, start FastAPI first, then run
  `npm.cmd --prefix frontend ci` and `npm.cmd --prefix frontend run dev`
  with Node 24. Open the URL Vite prints. Its development proxy reads the
  same port setting. Restart Vite after changing it.

## Continuous integration

GitHub Actions checks pushes and pull requests with Python 3.14 and Node 24.
Run `python -m pytest -q -rx` after installing `requirements-dev.txt` in your
active virtual environment. From the repository root run
`npm.cmd --prefix frontend ci`, `npm.cmd --prefix frontend test` and
`npm.cmd --prefix frontend run build`.
The build verifies that the generated dashboard references a real JavaScript bundle.

# CatMoney

CatMoney is a local finance dashboard for exploring synthetic bank SMS, spending
patterns, transaction relationships and savings goals. FastAPI serves both the
dashboard and the API. Data lives in `backend/local_graph.json` on this machine.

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
The check reads local JSON without testing writes or contacting OpenRouter.
AI status describes configuration or the last request in this server process.
It cannot guarantee the next request will succeed.

## Load the demo once

In a second PowerShell window at the repository root, run the following against
a new empty database. **Repeating the import duplicates transactions.** Use
synthetic data only. This prototype has no user isolation.

```powershell
$base = 'http://127.0.0.1:8080'
Invoke-RestMethod "$base/health"
Invoke-RestMethod "$base/sms/ingest" -Method Post -ContentType 'application/json' -InFile .\data\mock_sms.json | Select-Object parsed, stored
Invoke-RestMethod "$base/summary/2026-01"
```

Refresh the dashboard. Expect 48 records across two months, with January spending
of ₹31,363 and February spending of ₹36,594. Data persists after a restart.
The local chat fallback can disagree with the dashboard. See the
[release plan](RELEASE_PLAN.md) for known defects and test instructions.

## Optional configuration

Copy `.env.example` to `.env` at the repository root if you need overrides.
Shell variables take precedence. Restart after changes.

- Set `CATMONEY_PORT` to an available port and use it in the browser and
  PowerShell URLs. The dashboard automatically uses its server's address.
- Leave `CATMONEY_EXTERNAL_AI=false` for local processing. Enabling it allows
  configured providers to receive financial context and potentially raw SMS.
  The legacy provider models are unverified or retired. Leave keys out of Git.
- For frontend development only, start FastAPI first, then run
  `npm.cmd --prefix frontend ci` and `npm.cmd --prefix frontend run dev`
  with Node 24. Open the URL Vite prints. Its development proxy reads the
  same port setting. Restart Vite after changing it.

## Continuous integration

GitHub Actions checks pushes and pull requests with Python 3.14 and Node 24.
Run `python -m pytest -q -rx` after installing `requirements-dev.txt` in your
active virtual environment. From the repository root run
`npm.cmd --prefix frontend ci` followed by `npm.cmd --prefix frontend run build`.
The build verifies that the generated dashboard references a real JavaScript bundle.

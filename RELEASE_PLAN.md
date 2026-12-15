# CatMoney release plan

December 15, 2026 through January 12, 2027. Each day ends when its check passes.
The initial release targets a web app with user-initiated SMS import. Automatic
inbox access and external memory integration are outside this release.

| Day | Date | Work and completion check |
| --- | --- | --- |
| 1 | Dec 15 | Establish the Git baseline and reproduce financial regressions in isolation. |
| 2 | Dec 16 | Align frontend and API configuration. One documented startup procedure works without keys. |
| 3 | Dec 17 | Add CI that runs the backend suite and frontend build on a clean checkout. |
| 4 | Dec 18 | Unify branding and health reporting. Local mode and unavailable providers display accurately. |
| 5 | Dec 19 | Store structured transactions in SQLite with integer paise. Verify migration and rollback on a copy. |
| 6 | Dec 20 | Deduplicate imports by owner and source ID. Ten imports still yield 48 rows. |
| 7 | Dec 21 | Parse embedded dates and reject unrelated or failed messages. Cover reversals and uncertain cases. |
| 8 | Dec 22 | Add paste and file import previews. Users can correct or cancel before saving. |
| 9 | Dec 23 | Confirm imports with counts for accepted, skipped and rejected rows. Reconcile after restart. |
| 10 | Dec 24 | Distinguish income, refunds and transfers. Reconcile monthly cash flow against source records. |
| 11 | Dec 25 | Replace text parsing with a paginated transaction API. Search beyond 50 rows. |
| 12 | Dec 26 | Generate month filters from available records. Charts and totals follow the selected period. |
| 13 | Dec 27 | Link graph and spending insights to the underlying filtered transactions. |
| 14 | Dec 28 | Make AI opt-in and configurable. Remove retired parser calls and test missing credentials. |
| 15 | Dec 29 | Answer date-specific spending questions from ledger totals. January returns ₹31,363 offline. |
| 16 | Dec 30 | Handle provider timeouts, quota limits and malformed replies with accurate fallback messages. |
| 17 | Dec 31 | Rehearse the complete synthetic-data demo and record remaining blockers. |
| 18 | Jan 1 | Save and reload goals. Reject nonpositive amounts and past deadlines. |
| 19 | Jan 2 | Persist checkpoints and verify missed payments and final rounding. |
| 20 | Jan 3 | Improve onboarding, sample reset and empty states. Keep sample and personal records separate. |
| 21 | Jan 4 | Test mobile layouts, keyboard navigation and accessible chart alternatives. |
| 22 | Jan 5 | Enforce ownership for every record and chat. Verify two users cannot see each other's data. |
| 23 | Jan 6 | Render user and AI text safely, restrict origins and remove sensitive logs. |
| 24 | Jan 7 | Verify export, deletion, backup restoration and consent before external processing. |
| 25 | Jan 8 | Run end-to-end tests covering import, dashboard, graph, chat and goals with AI disabled. |
| 26 | Jan 9 | Package the production build and validate configuration against a clean environment. |
| 27 | Jan 10 | Rehearse staging startup, persistence and rollback using synthetic data. |
| 28 | Jan 11 | Finish setup instructions, architecture diagram, screenshots and a two-minute walkthrough. |
| 29 | Jan 12 | Run release checks. Block real-data release on unresolved privacy, isolation or ledger defects. |

## Day 1 verification

From the repository root in PowerShell with Python 3.14 installed, run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q -rx --tb=line
```

Tests use temporary storage and synthetic messages. No running server or API key is required.
Day 1 established three passing cases and five strict expected failures.
Day 2 adds five dashboard and port checks. Run with
`--runxfail` to expose the five defects as failures. Remove each marker when
its fix lands. An unexpected pass fails the normal suite to prompt review.

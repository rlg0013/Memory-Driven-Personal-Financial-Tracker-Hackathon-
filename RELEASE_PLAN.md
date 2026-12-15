# CatMoney release plan

December 15, 2026 through January 12, 2027. Each day ends when its check passes.
The January release is a web checkpoint. Android is the next product target.
Phone compatibility and Play distribution require separate verification.

## Android delivery checklist

The first physical target is **CMF Phone 1 running Android 15**.
The app must work with the desktop turned off. Keep the web build as a reference
and use the same synthetic transaction fixtures to verify both implementations.

- [ ] Build a Kotlin/Compose prototype with a local Room ledger. Run the importer,
  cash-flow rules, monthly charts and goals in airplane mode without desktop URLs,
  a cloud account or AI credentials. Use integer paise and stable source IDs.
- [ ] Register a [text share target](https://developer.android.com/develop/ui/compose/sharing/receive)
  for supported messaging apps. Share an alert to CatMoney, preview the parsed
  transaction and confirm once. Support a system file picker for batch history
  and paste when the source app has no Share action.
- [ ] Test opt-in automatic capture separately. Android restricts
  [READ_SMS](https://developer.android.com/reference/android/Manifest.permission#READ_SMS)
  even for directly distributed APKs. Verify installer eligibility and device
  consent on each test target. Keep restricted permissions out of the base build.
  Filter locally, discard OTPs
  and unrelated content, deduplicate retries and route uncertain records to review.
  Verify denied and revoked access leave sharing and file import usable.
- [ ] Test on the CMF Phone 1, a Samsung and a second non-CMF vendor. Run the
  proposed Android 10+ range on emulators including API 29, 33, 35 and the newest
  stable API at release. Test small screens, large fonts, TalkBack, dark mode,
  rotation, process death, battery restrictions, dual SIM, reboot and offline use.
- [ ] Verify a signed upgrade preserves the ledger. Check local deletion, backup
  policy, export and isolation across installs. Confirm raw messages never reach
  analytics, crash logs or external AI. Record build, model, OS and results for
  each device before publishing a supported-device list.
- [ ] Deliver a [directly distributed](https://developer.android.com/distribute/marketing-tools/alternative-distribution)
  signed APK to the owner for private testing, with version, SHA-256 checksum,
  changelog and installation notes. Keep signing credentials out of Git.
  Check regional verification requirements before broader distribution.
  Google Play publication and its [SMS declaration](https://support.google.com/googleplay/android-developer/answer/10208820?hl=en)
  are deferred. Require the 48-message fixture to
  reconcile to ₹67,957 spending, zero extra rows on replay, and identical
  balances after restart. Block rollout on crashes, unexplained differences or
  lost records. Only list automatic access for verified configurations.

## Web milestones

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

## Regression checks

From the repository root in PowerShell with Python 3.14 installed, run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q -rx --tb=line
```

Tests use temporary storage and synthetic messages. No running server or API key is required.
Day 1 established three passing cases and five strict expected failures.
All five original defects have regression coverage and now pass, including
the explicit January 2026 spending question. Day 15 still covers broader
date ranges and conversational questions.

# End-to-end verification scripts

Real-execution checks. They use fictional policies and synthetic comments only, run the real cached models with
`HF_HUB_OFFLINE=1`, and write every database into the `<work_dir>` you pass (never `backend/*.db`). Each prints
`PASS`/`FAIL` lines and aggregate counts only, and **exits with status 1 if any check fails**. They are not part of
`pytest` (they start servers and load models).

## The application (`scripts/run_app.py`) — `reports/COMPLETE_APPLICATION_VERIFICATION.md`

```bash
W=<an empty scratch folder>
python scripts/verification/app_acceptance.py     $W/acc 8140 8640           # the 28-step product scenario
python scripts/verification/app_browser_check.py  $W/br $W/acc/app.db 8150 8650  # every page in headless Chrome
```

`app_acceptance.py` starts the application with `run_app.py` on a new empty database and performs every step through
the real web pages (Streamlit's AppTest: typing, uploading, clicking), using the synthetic fixtures of
`tests/fixtures/app/`: first-administrator setup and sign-in, two consultations, a text PDF, publishing, citizen
feedback (valid, invalid, with and without consent), a CSV import with mapping, invalid rows and a re-import, analysis
runs from the button with live progress, real-model checks, dashboard/explorer/report consistency, the six downloads,
incremental re-analysis, independence of the two consultations, restart and persistence, unauthorised access,
closing, and a Ctrl+Break shutdown. Since the functional-hardening pass
(`reports/FINAL_FUNCTIONAL_HARDENING_REPORT.md`) it also checks: empty states of a new consultation, malformed
updates and invalid pagination answering 422, contact details masked (and unsearchable) before the first analysis,
identical text submitted through the portal against two sections and without one, 6 identical and 3 same-token
submissions sent at the same moment to the live server, and a restart while an analysis is running (the job is
marked interrupted, the results are reported out of date with reasons, and a new run completes them).
`app_browser_check.py` also revisits five pages at phone width (390 px) and checks that no page scrolls sideways.
Evidence: `$W/acc/evidence.json` and `$W/acc/downloads/`.

`app_browser_check.py` copies a database (read-only source), starts the application on the copy and drives headless
Chrome over the DevTools protocol: portal, sign-in through the real form, every staff page and dashboard tab through
the sidebar; no page may show an exception and the console must stay free of JavaScript errors. Screenshots:
`$W/br/screens/`. Chrome's profile and temp files stay in `$W/br`.

## The pipeline and the demo (`scripts/run_demo.py`) — `reports/END_TO_END_VERIFICATION_REPORT.md`

`launcher_check.py` works on a *copy* of `backend/policylens_demo.db`. `e2e_acceptance.py` runs its API in the
documented dev access mode (no sign-in), as the demo does.

```bash
W=<an empty scratch folder>
python scripts/verification/e2e_acceptance.py  $W/e2e 8010            # API over HTTP: steps 1-20 of the acceptance scenario
python scripts/verification/ml_edge_cases.py   $W/ml                  # missing models, empty/tiny sets, zero-shot, multilingual
python scripts/verification/launcher_check.py  $W/launcher            # run_demo.py: ports, migration, restart, crash shutdown

# dashboard (Streamlit AppTest) against a running API on the e2e database:
DATABASE_URL=sqlite:///$W/e2e/e2e.db POLICYLENS_AUTH_MODE=dev uvicorn backend.app.main:app --port 8010 &
python scripts/verification/dashboard_apptest.py analysed http://127.0.0.1:8010 1
python scripts/verification/dashboard_apptest.py api_down http://127.0.0.1:8099
```

`dashboard_apptest.py` also has `empty` (an API on an empty database) and `unanalysed <policy_id>` scenarios.
Ports 8010/8020/8520 must be free.

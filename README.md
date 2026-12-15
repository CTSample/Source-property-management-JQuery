# PropIns - Property Insurance Administration (jQuery / jQuery UI edition)

A complete, locally runnable, synthetic-data property insurance system written in the AJAX era style
(jQuery 1.7.2, jQuery UI 1.8.24, Ajax JSON calls, jqXHR/Deferred, ES3/ES5 module pattern) with a
Python standard-library back end and SQLite. Modelled on the VB.NET thick client in `dotnetthickclient_code`.

Non-production: all data is fictional, the server binds to 127.0.0.1 only, and no secrets are committed.

## Run

    set PI_DEMO_PASSWORD=choose-a-12+char-password   (Windows)   /  export PI_DEMO_PASSWORD=...  (Linux/macOS)
    python server/seed.py --reset     # create and seed data/propins.db
    python server/app.py              # http://127.0.0.1:8085/

Sign in as `admin`, `manager1`, `uw1`, `agent1`, `adjuster1`, `billing1` (and four more; see Users screen) with the demo password.
Scripts: `scripts/setup`, `start`, `stop`, `test` (.sh and .bat). `scripts/test.sh --ui` adds the browser test.

## Layout

    server/   app.py (HTTP + dispatch = trusted boundary), core.py, svc_*.py (domain services), schema.sql, seed.py
    www/      index.html, css/, js/ (screens-*.js), lib/ (jQuery, jQuery UI, MIT)
    tests/    unittest suites (118) and ui/run_ui.py (Playwright + headless Chromium, 44 checks)
    scripts/  start/stop/setup/test, loc.py (reproducible line counts)
    config/   app.ini           docs/  architecture, stack, operations, reports (HTML)

## Environment overrides
`PI_CONFIG`, `PI_DB`, `PI_PORT`, `PI_DOCS`, `PI_DEMO_PASSWORD`, `PI_NOW` (fixed clock for tests).

## Security model
Every API is registered with a permission (`@api(name, perm)`); `dispatch()` resolves the session, forces a password change
when flagged, and calls `ctx.require(perm)` before any service code runs. The menu hiding in the browser is cosmetic only.
Passwords: PBKDF2-SHA256, per-user salt, 120000 iterations; lockout after repeated failures; sliding session timeout.
Money is stored as integer cents and parsed with a strict decimal regex. Multi-table writes run in `BEGIN IMMEDIATE` transactions with rollback.
CSV exports neutralise formula injection. Errors return a correlation reference, never a stack trace.

## Tests
`python -m unittest discover -s tests -p "test_*.py"` runs 118 tests; `python tests/ui/run_ui.py` runs the browser acceptance test.
`python scripts/loc.py` prints the line counts quoted in the reports.

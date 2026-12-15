# Stack inventory
| Component | Version | Source | SHA-256 |
|---|---|---|---|
| jQuery | 1.7.2 (min) | jquery.com, MIT | 47b68dce8cb6805ad5b3ea4d27af92a241f4e29a5c12a274c852e4346a0500b4 |
| jQuery UI | 1.8.24 (min, 2012-09-28) | jqueryui.com, MIT | 50ea31c0452a869e41485170ab3ca8d90a7824b99860f4c707c97ed728598a3f |
| jQuery UI smoothness CSS | 1.8.24 | jqueryui.com, MIT | 308b1eee7a3334b8b7b0278128609357f58ee3e5ffe668e5c37b201815547ca6 |
| Python | 3.10+ stdlib only | python.org | |
| SQLite | bundled with Python | | |
Test-only: Playwright for Python with headless Chromium.

# Research notes
Web search was unavailable in this session (tool error), so facts come from direct page fetches: the jQuery UI changelog
(https://jqueryui.com/changelog/) and https://en.wikipedia.org/wiki/JQuery. The jQuery blog page returned 404.
Versions were not independently confirmed beyond those pages and the bundled file headers.

# Operations
Backup: stop the server (or rely on WAL), copy `data/propins.db*` and `data/documents/`. Restore: stop, replace, start.
Reset demo data: `python server/seed.py --reset`. Logs: `data/logs/server.log`; unexpected errors also land in `error_log` (Audit screen).
Troubleshooting: "refuses to start" means host is not loopback; "disk I/O error" on seed means a stale journal in data/ - stop all servers and delete data/*.
Acceptance: run `scripts/test` then `scripts/test --ui`, then sign in and restart the server to confirm data persists.

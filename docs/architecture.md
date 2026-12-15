# Architecture

    Browser (jQuery 1.7.2 + jQuery UI 1.8.24)          screens-*.js, one module per business area
        |  $.ajax POST JSON, X-Session header          www/js/api.js
    http.server ThreadingHTTPServer (127.0.0.1:8085)   server/app.py: static files, security headers, dispatch()
        |  registry lookup, session, must_change, ctx.require(perm), ApiError -> HTTP status
    Domain services (svc_policy, svc_claims, svc_billing, svc_docs, svc_reports, svc_batch, svc_admin)
        |  Tx(): BEGIN IMMEDIATE ... COMMIT / ROLLBACK, audit log in the same transaction
    SQLite (WAL), integer-cent money, data/propins.db       documents on disk under data/documents

Batch jobs (renewal, expiration, fraud scoring, payment, reserve review) run from the Batch screen or the in-process scheduler and are recorded in `job_runs`.
Network matrix: browser -> 127.0.0.1:8085 only. No outbound connections. No other listeners.

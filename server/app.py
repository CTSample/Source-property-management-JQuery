"""HTTP entry point: serves the static jQuery front end and the JSON API.  Loopback only, standard library only.

    POST /api/<name>   JSON body, X-Session header carries the session token.
    GET  /             static files from www/
"""
import json
import logging
import mimetypes
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import core
from core import ApiError, Ctx, REGISTRY, connect, log_error, ini, abspath, LOG
import svc_admin
import svc_policy       # noqa: F401  (registers handlers)
import svc_claims       # noqa: F401
import svc_billing      # noqa: F401
import svc_docs         # noqa: F401
import svc_reports      # noqa: F401
import svc_batch

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'",
    "Cache-Control": "no-store",
}


def dispatch(name, payload, token, ip="127.0.0.1", cid=None):
    """Run one API call through the trusted boundary and return (http_status, body_dict).

    Authentication, permission checks, error mapping and logging all happen here, so no handler can be reached without them."""
    cid = cid or uuid.uuid4().hex[:12]
    db = connect()
    try:
        entry = REGISTRY.get(name)
        if not entry:
            return 404, {"ok": False, "error": {"code": "NOT_FOUND", "message": "Unknown API " + name}, "cid": cid}
        perm, fn = entry
        ctx = Ctx(db, cid=cid, ip=ip)
        if perm is not False:
            user, perms = svc_admin.resolve_session(db, token)
            ctx.user, ctx.perms = user, perms
            if user["must_change"] and name not in ("auth.changePassword", "auth.logout", "auth.me"):
                raise ApiError("PASSWORD_CHANGE_REQUIRED", "You must change your password before continuing", 403)
            if perm:
                ctx.require(perm)
        payload = dict(payload)
        payload["_token"] = token
        return 200, {"ok": True, "data": fn(ctx, payload), "cid": cid}
    except ApiError as e:
        return e.status, {"ok": False, "error": {"code": e.code, "message": e.message}, "cid": cid}
    except Exception as e:   # unexpected: log, but never leak internals to the browser
        LOG.exception("unhandled error in %s [%s]", name, cid)
        try:
            log_error(db, name, "%s: %s" % (type(e).__name__, e), cid)
        except Exception:
            pass
        return 500, {"ok": False, "error": {"code": "SERVER_ERROR", "message": "Unexpected server error. Reference " + cid}, "cid": cid}
    finally:
        db.close()


class Handler(BaseHTTPRequestHandler):
    server_version = "PropIns/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        LOG.info("%s %s", self.address_string(), fmt % args)

    def _send(self, status, body, ctype, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

    def do_POST(self):
        if not self.path.startswith("/api/"):
            return self._json(404, {"ok": False, "error": {"code": "NOT_FOUND", "message": "Not found"}})
        name = self.path[5:].split("?")[0]
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > int(ini("server", "max_body_kb")) * 1024:
            return self._json(413, {"ok": False, "error": {"code": "TOO_LARGE", "message": "Request is too large"}})
        raw = self.rfile.read(n) if n else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError("body must be an object")
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"ok": False, "error": {"code": "BAD_REQUEST", "message": "Request body is not valid JSON"}})
        status, body = dispatch(name, payload, self.headers.get("X-Session"), self.client_address[0], self.headers.get("X-Correlation"))
        self._json(status, body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self._json(200, {"ok": True, "status": "up"})
        if path in ("", "/"):
            path = "/index.html"
        root = os.path.realpath(abspath(ini("server", "static_dir")))
        full = os.path.realpath(os.path.join(root, path.lstrip("/").replace("/", os.sep)))
        if not (full == root or full.startswith(root + os.sep)) or not os.path.isfile(full):
            return self._send(404, b"Not found", "text/plain; charset=utf-8")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as fh:
            data = fh.read()
        self._send(200, data, ctype, {"Cache-Control": "no-cache"})

    def do_PUT(self):
        self._json(405, {"ok": False, "error": {"code": "METHOD", "message": "Method not allowed"}})

    do_DELETE = do_PUT


def make_server(host=None, port=None):
    host = host or ini("server", "host")
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Refusing to bind to %s: this non-production application is loopback-only." % host)
    return ThreadingHTTPServer((host, int(port or ini("server", "port"))), Handler)


def setup_logging():
    path = abspath(ini("logging", "file"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    logging.basicConfig(filename=path, level=getattr(logging, ini("logging", "level")), format="%(asctime)s %(levelname)s %(name)s %(message)s")


def main():
    core.load_ini()
    setup_logging()
    if not os.path.exists(core.db_path()):
        sys.exit("Database not found. Run: python server/seed.py")
    srv = make_server()
    sched = None
    if ini("scheduler", "enabled").lower() == "true":
        sched = svc_batch.Scheduler()
        sched.start()
    print("Property Insurance (jQuery) listening on http://%s:%s/  (Ctrl+C to stop)" % srv.server_address[:2])
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if sched:
            sched.stop_event.set()
        srv.server_close()


if __name__ == "__main__":
    main()

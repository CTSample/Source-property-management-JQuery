"""Core services: configuration, database access, errors, money, audit, security, API registry.

Python standard library only.  This module is the trusted boundary used by every API handler.
"""
import os
import re
import json
import uuid
import sqlite3
import hashlib
import hmac
import secrets
import datetime
import threading
import logging
import configparser
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = logging.getLogger("propins")

# --------------------------------------------------------------------------- errors


class ApiError(Exception):
    def __init__(self, code, message, status=400):
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.status = status


# --------------------------------------------------------------------------- configuration

_DEFAULT_INI = {
    "server": {"host": "127.0.0.1", "port": "8085", "static_dir": "www", "max_body_kb": "2048"},
    "database": {"path": "data/propins.db", "backup_dir": "data/backup"},
    "storage": {"documents_dir": "data/documents"},
    "security": {"pbkdf2_iterations": "120000"},
    "scheduler": {"enabled": "true", "poll_seconds": "30"},
    "logging": {"file": "data/logs/server.log", "level": "INFO"},
}

# business parameters editable at run time through the Admin > System Configuration screen
DEFAULT_CONFIG = [
    ("session.minutes", "20", "Idle session timeout in minutes"),
    ("lockout.max_attempts", "5", "Failed logins before the account is locked"),
    ("lockout.minutes", "15", "Lockout duration in minutes"),
    ("search.max_rows", "200", "Maximum rows returned by any search"),
    ("policy.fee", "25.00", "Policy fee added to every premium"),
    ("uw.referral_tiv", "750000", "Dwelling limit above which a quote is referred to underwriting"),
    ("uw.referral_year_built", "1950", "Homes built before this year are referred"),
    ("uw.referral_prior_claims", "3", "Prior claim count that triggers referral"),
    ("uw.referral_protection_class", "9", "Protection class at or above which a quote is referred"),
    ("claim.approval_threshold", "25000", "Claim payments above this amount need claim.approve_large"),
    ("refund.approval_threshold", "5000", "Refunds above this amount need billing.refund_approve"),
    ("policy.reinstate_days", "30", "Days after cancellation in which a policy may be reinstated"),
    ("policy.renewal_window_days", "60", "Renewal batch looks this many days ahead"),
    ("billing.late_fee", "15.00", "Late fee added to an overdue premium invoice"),
    ("billing.grace_days", "10", "Days past due before an invoice is overdue"),
    ("doc.max_kb", "1024", "Maximum upload size in KB"),
    ("doc.allowed_ext", "txt,pdf,png,jpg,csv,md", "Allowed document extensions"),
    ("fraud.siu_score", "60", "Fraud score at or above which SIU review is required"),
    ("locale.currency", "USD", "Display currency"),
]

_cfg_lock = threading.Lock()
_ini = None


def load_ini(path=None):
    global _ini
    with _cfg_lock:
        cp = configparser.ConfigParser()
        for sec, kv in _DEFAULT_INI.items():
            cp[sec] = kv
        path = path or os.environ.get("PI_CONFIG") or os.path.join(ROOT, "config", "app.ini")
        if os.path.exists(path):
            cp.read(path)
        if os.environ.get("PI_DB"):
            cp["database"]["path"] = os.environ["PI_DB"]
        if os.environ.get("PI_DOCS"):
            cp["storage"]["documents_dir"] = os.environ["PI_DOCS"]
        if os.environ.get("PI_PORT"):
            cp["server"]["port"] = os.environ["PI_PORT"]
        _ini = cp
        return cp


def ini(section, key):
    if _ini is None:
        load_ini()
    return _ini[section][key]


def abspath(rel):
    return rel if os.path.isabs(rel) else os.path.join(ROOT, rel)


def db_path():
    return abspath(ini("database", "path"))


def cfg(db, key):
    row = db.execute("SELECT cfg_value FROM system_config WHERE cfg_key=?", (key,)).fetchone()
    if row:
        return row[0]
    for k, v, _d in DEFAULT_CONFIG:
        if k == key:
            return v
    raise KeyError(key)


def cfg_int(db, key):
    return int(cfg(db, key))


def cfg_cents(db, key):
    return to_cents(cfg(db, key))


# --------------------------------------------------------------------------- database


def connect(path=None):
    path = path or db_path()
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    conn = sqlite3.connect(path, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


class Tx(object):
    """Explicit transaction: commit on success, rollback on any exception."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, et, ev, tb):
        if et is None:
            self.db.execute("COMMIT")
        else:
            self.db.execute("ROLLBACK")
        return False


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def one(db, sql, args=()):
    r = db.execute(sql, args).fetchone()
    return dict(r) if r else None


# --------------------------------------------------------------------------- time / money


def now_ts():
    if os.environ.get("PI_NOW"):
        return os.environ["PI_NOW"]
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    if os.environ.get("PI_TODAY"):
        return datetime.date.fromisoformat(os.environ["PI_TODAY"])
    return datetime.date.today()


def parse_date(value, field="date", required=True):
    if value in (None, ""):
        if required:
            raise ApiError("VALIDATION", field + " is required")
        return None
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ApiError("VALIDATION", field + " must be a valid date (YYYY-MM-DD)")


def add_months(d, months):
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    day = min(d.day, [31, 29 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 28,
                      31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
    return datetime.date(y, m, day)


def to_cents(value, field="amount", allow_zero=True, allow_negative=False):
    """Parse a dollar amount into integer cents.  More than two decimals, NaN/Infinity and exponents are rejected."""
    text = str(value).replace(",", "").strip()
    if not re.match(r"^-?\d+(\.\d{1,2})?$", text):
        raise ApiError("VALIDATION", field + " must be an amount such as 1250.00 (at most two decimals)")
    c = int((Decimal(text) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    if c < 0 and not allow_negative:
        raise ApiError("VALIDATION", field + " must not be negative")
    if c == 0 and not allow_zero:
        raise ApiError("VALIDATION", field + " must be greater than zero")
    return c


def money(cents_value):
    """cents -> float dollars for JSON output (display only; arithmetic stays in integer cents)."""
    if cents_value is None:
        return None
    return round(int(cents_value) / 100.0, 2)


def dec_round(d):
    """Round a DOLLAR-valued Decimal to integer cents."""
    return int((Decimal(d) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def round_c(d):
    """Round a CENT-valued Decimal to integer cents (half-up)."""
    return int(Decimal(d).to_integral_value(rounding=ROUND_HALF_UP))


# --------------------------------------------------------------------------- input validation


def req(p, name, label=None, maxlen=200):
    v = p.get(name)
    if v is None or (isinstance(v, str) and v.strip() == ""):
        raise ApiError("VALIDATION", (label or name) + " is required")
    if isinstance(v, str):
        v = v.strip()
        if len(v) > maxlen:
            raise ApiError("VALIDATION", (label or name) + " is too long")
    return v


def opt(p, name, maxlen=500, default=None):
    v = p.get(name)
    if v is None or (isinstance(v, str) and v.strip() == ""):
        return default
    v = str(v).strip()
    if len(v) > maxlen:
        raise ApiError("VALIDATION", name + " is too long")
    return v


def intval(p, name, label=None, required=True, lo=None, hi=None, default=None):
    v = p.get(name)
    if v in (None, ""):
        if required:
            raise ApiError("VALIDATION", (label or name) + " is required")
        return default
    try:
        n = int(str(v).strip())
    except ValueError:
        raise ApiError("VALIDATION", (label or name) + " must be a whole number")
    if lo is not None and n < lo:
        raise ApiError("VALIDATION", "%s must be at least %s" % (label or name, lo))
    if hi is not None and n > hi:
        raise ApiError("VALIDATION", "%s must be at most %s" % (label or name, hi))
    return n


def oneof(value, allowed, label):
    if value not in allowed:
        raise ApiError("VALIDATION", "%s must be one of: %s" % (label, ", ".join(allowed)))
    return value


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[0-9+()\-. ]{7,20}$")
ZIP_RE = re.compile(r"^\d{5}(-\d{4})?$")
STATE_RE = re.compile(r"^[A-Z]{2}$")


def check_email(v):
    if v and not EMAIL_RE.match(v):
        raise ApiError("VALIDATION", "Email address is not valid")
    return v


def like_arg(text):
    text = (text or "").strip()
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# --------------------------------------------------------------------------- passwords


def hash_password(password, salt=None, iterations=None):
    iterations = iterations or int(ini("security", "pbkdf2_iterations"))
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations)
    return salt, dk.hex(), iterations


def verify_password(password, salt, stored_hash, iterations):
    _s, h, _i = hash_password(password, salt, iterations)
    return hmac.compare_digest(h, stored_hash)


def check_password_policy(password):
    if len(password) < 10:
        raise ApiError("VALIDATION", "Password must be at least 10 characters")
    kinds = sum(1 for rx in ("[a-z]", "[A-Z]", "[0-9]", "[^A-Za-z0-9]") if re.search(rx, password))
    if kinds < 3:
        raise ApiError("VALIDATION", "Password needs at least three of: lower case, upper case, digit, symbol")


# --------------------------------------------------------------------------- context / audit


class Ctx(object):
    def __init__(self, db, user=None, perms=None, cid=None, ip="", system=False):
        self.db = db
        self.user = user or {"user_id": None, "username": "system", "role_code": "SYSTEM", "full_name": "System"}
        self.perms = perms or set()
        self.cid = cid or uuid.uuid4().hex[:12]
        self.ip = ip
        self.system = system

    @property
    def uid(self):
        return self.user.get("user_id")

    @property
    def uname(self):
        return self.user.get("username")

    def has(self, perm):
        return self.system or perm in self.perms

    def require(self, perm):
        if not self.has(perm):
            audit(self, "AUTHZ", "permission", perm, "DENIED", "")
            raise ApiError("FORBIDDEN", "You do not have permission to perform this action", 403)


def audit(ctx, action, entity, entity_id, outcome="OK", detail=""):
    ctx.db.execute(
        "INSERT INTO audit_log(ts,user_id,username,action,entity,entity_id,outcome,detail,correlation) VALUES(?,?,?,?,?,?,?,?,?)",
        (now_ts(), ctx.uid, ctx.uname, action, entity, str(entity_id), outcome, str(detail)[:1000], ctx.cid))


def log_error(db, source, message, cid="", user=""):
    try:
        db.execute("INSERT INTO error_log(ts,source,message,correlation,user_name) VALUES(?,?,?,?,?)",
                   (now_ts(), source, str(message)[:2000], cid, user))
    except sqlite3.Error:
        LOG.exception("could not write error_log")


def next_number(db, prefix, table, column):
    year = today().year
    like = "%s-%d-%%" % (prefix, year)
    row = db.execute("SELECT MAX(%s) FROM %s WHERE %s LIKE ?" % (column, table, column), (like,)).fetchone()
    last = int(row[0].split("-")[-1]) if row and row[0] else 0
    return "%s-%d-%06d" % (prefix, year, last + 1)


# --------------------------------------------------------------------------- API registry

REGISTRY = {}


def api(name, perm=None):
    """Register an API handler.  perm=None: any signed-in user.  perm=False: public.  perm='x': needs x."""
    def deco(fn):
        REGISTRY[name] = (perm, fn)
        return fn
    return deco


def search_limit(db, p):
    cap = cfg_int(db, "search.max_rows")
    lim = intval(p, "limit", required=False, lo=1, default=cap)
    return min(lim, cap)

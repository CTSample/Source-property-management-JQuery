"""Authentication, sessions, users, roles, configuration, lookups, audit and error log services."""
import datetime
import secrets
from core import (api, ApiError, Tx, audit, cfg, cfg_int, req, opt, intval, oneof, check_email, rows, one,
                  now_ts, hash_password, verify_password, check_password_policy, like_arg, search_limit,
                  log_error, DEFAULT_CONFIG, Ctx)

TS_FMT = "%Y-%m-%d %H:%M:%S"


def _ts(s):
    return datetime.datetime.strptime(s, TS_FMT)


def load_permissions(db, role_code):
    return set(r[0] for r in db.execute("SELECT perm FROM role_permissions WHERE role_code=?", (role_code,)))


def resolve_session(db, token):
    """Return (user_row, perms) for a live session, sliding the expiry; raise 401 otherwise."""
    if not token:
        raise ApiError("AUTH_REQUIRED", "Please sign in", 401)
    s = one(db, "SELECT * FROM sessions WHERE token=?", (token,))
    if not s:
        raise ApiError("AUTH_REQUIRED", "Your session is not valid. Please sign in again", 401)
    idle = datetime.datetime.now() - _ts(s["last_seen"]) if not _frozen() else datetime.timedelta(0)
    if idle > datetime.timedelta(minutes=cfg_int(db, "session.minutes")):
        db.execute("DELETE FROM sessions WHERE token=?", (token,))
        raise ApiError("SESSION_EXPIRED", "Your session expired. Please sign in again", 401)
    u = one(db, "SELECT * FROM users WHERE user_id=? AND active=1", (s["user_id"],))
    if not u:
        raise ApiError("AUTH_REQUIRED", "Account is disabled", 401)
    db.execute("UPDATE sessions SET last_seen=? WHERE token=?", (now_ts(), token))
    return u, load_permissions(db, u["role_code"])


def _frozen():
    import os
    return bool(os.environ.get("PI_NOW"))


def public_user(u, perms):
    return {"user_id": u["user_id"], "username": u["username"], "full_name": u["full_name"],
            "role": u["role_code"], "must_change": bool(u["must_change"]), "perms": sorted(perms)}


@api("auth.login", perm=False)
def login(ctx, p):
    db = ctx.db
    username = req(p, "username", "Username", 60)
    password = req(p, "password", "Password", 200)
    u = one(db, "SELECT * FROM users WHERE username=?", (username,))
    if not u or not u["active"]:
        audit(ctx, "LOGIN", "user", username, "FAILED", "unknown or inactive user")
        raise ApiError("LOGIN_FAILED", "Invalid user name or password", 401)
    if u["locked_until"] and u["locked_until"] > now_ts():
        audit(ctx, "LOGIN", "user", username, "LOCKED", "account locked until " + u["locked_until"])
        raise ApiError("ACCOUNT_LOCKED", "Account is locked. Try again after %s" % u["locked_until"], 423)
    if not verify_password(password, u["salt"], u["pw_hash"], u["iterations"]):
        fails = u["failed_count"] + 1
        locked = None
        if fails >= cfg_int(db, "lockout.max_attempts"):
            locked = (datetime.datetime.strptime(now_ts(), TS_FMT) +
                      datetime.timedelta(minutes=cfg_int(db, "lockout.minutes"))).strftime(TS_FMT)
            fails = 0
        db.execute("UPDATE users SET failed_count=?, locked_until=? WHERE user_id=?", (fails, locked, u["user_id"]))
        audit(ctx, "LOGIN", "user", username, "LOCKED" if locked else "FAILED", "bad password")
        raise ApiError("LOGIN_FAILED", "Invalid user name or password", 401)
    token = secrets.token_hex(24)
    with Tx(db):
        db.execute("UPDATE users SET failed_count=0, locked_until=NULL, last_login=? WHERE user_id=?", (now_ts(), u["user_id"]))
        db.execute("INSERT INTO sessions(token,user_id,created,last_seen,ip) VALUES(?,?,?,?,?)",
                   (token, u["user_id"], now_ts(), now_ts(), ctx.ip))
    ctx.user = u
    audit(ctx, "LOGIN", "user", username, "OK", "")
    perms = load_permissions(db, u["role_code"])
    return {"token": token, "user": public_user(u, perms), "session_minutes": cfg_int(db, "session.minutes")}


@api("auth.logout")
def logout(ctx, p):
    db = ctx.db
    db.execute("DELETE FROM sessions WHERE token=?", (p.get("_token"),))
    audit(ctx, "LOGOUT", "user", ctx.uname)
    return {"loggedOut": True}


@api("auth.me")
def me(ctx, p):
    return public_user(ctx.user, ctx.perms)


@api("auth.changePassword")
def change_password(ctx, p):
    db = ctx.db
    old = req(p, "oldPassword", "Current password")
    new = req(p, "newPassword", "New password")
    if not verify_password(old, ctx.user["salt"], ctx.user["pw_hash"], ctx.user["iterations"]):
        audit(ctx, "PASSWORD_CHANGE", "user", ctx.uname, "FAILED", "wrong current password")
        raise ApiError("VALIDATION", "Current password is incorrect")
    if old == new:
        raise ApiError("VALIDATION", "New password must differ from the current password")
    check_password_policy(new)
    salt, h, it = hash_password(new)
    with Tx(db):
        db.execute("UPDATE users SET salt=?,pw_hash=?,iterations=?,must_change=0 WHERE user_id=?", (salt, h, it, ctx.uid))
        audit(ctx, "PASSWORD_CHANGE", "user", ctx.uname)
    return {"changed": True}


# ------------------------------------------------------------------ users


@api("admin.users.list", "admin.users")
def users_list(ctx, p):
    q = opt(p, "q")
    sql = ("SELECT user_id,username,full_name,email,role_code,active,failed_count,locked_until,last_login,must_change "
           "FROM users WHERE 1=1")
    args = []
    if q:
        sql += " AND (username LIKE ? ESCAPE '\\' OR full_name LIKE ? ESCAPE '\\')"
        args += [like_arg(q), like_arg(q)]
    sql += " ORDER BY username LIMIT ?"
    args.append(search_limit(ctx.db, p))
    return rows(ctx.db.execute(sql, args))


@api("admin.users.save", "admin.users")
def users_save(ctx, p):
    db = ctx.db
    uid = intval(p, "user_id", required=False)
    username = req(p, "username", "User name", 40)
    if not username.replace("_", "").replace(".", "").isalnum():
        raise ApiError("VALIDATION", "User name may contain letters, digits, dot and underscore only")
    full = req(p, "full_name", "Full name", 80)
    email = check_email(opt(p, "email", 120))
    role = req(p, "role_code", "Role")
    if not one(db, "SELECT 1 AS x FROM roles WHERE role_code=?", (role,)):
        raise ApiError("VALIDATION", "Unknown role")
    active = 1 if p.get("active", True) in (True, 1, "1", "true", "on") else 0
    with Tx(db):
        dup = one(db, "SELECT user_id FROM users WHERE username=? AND user_id IS NOT ?", (username, uid))
        if dup:
            raise ApiError("DUPLICATE", "That user name already exists")
        if uid:
            if uid == ctx.uid and (not active or role != ctx.user["role_code"]):
                raise ApiError("VALIDATION", "You cannot disable or change the role of your own account")
            db.execute("UPDATE users SET username=?,full_name=?,email=?,role_code=?,active=? WHERE user_id=?",
                       (username, full, email, role, active, uid))
            audit(ctx, "USER_UPDATE", "user", uid, "OK", "role=%s active=%s" % (role, active))
        else:
            pw = req(p, "password", "Initial password")
            check_password_policy(pw)
            salt, h, it = hash_password(pw)
            cur = db.execute("INSERT INTO users(username,full_name,email,role_code,salt,pw_hash,iterations,active,must_change,created) "
                             "VALUES(?,?,?,?,?,?,?,?,1,?)", (username, full, email, role, salt, h, it, active, now_ts()))
            uid = cur.lastrowid
            audit(ctx, "USER_CREATE", "user", uid, "OK", "role=" + role)
    return {"user_id": uid}


@api("admin.users.resetPassword", "admin.users")
def users_reset(ctx, p):
    db = ctx.db
    uid = intval(p, "user_id", "User")
    pw = req(p, "password", "New password")
    check_password_policy(pw)
    if not one(db, "SELECT 1 AS x FROM users WHERE user_id=?", (uid,)):
        raise ApiError("NOT_FOUND", "User not found", 404)
    salt, h, it = hash_password(pw)
    with Tx(db):
        db.execute("UPDATE users SET salt=?,pw_hash=?,iterations=?,must_change=1,failed_count=0,locked_until=NULL WHERE user_id=?",
                   (salt, h, it, uid))
        db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        audit(ctx, "PASSWORD_RESET", "user", uid)
    return {"reset": True}


@api("admin.users.unlock", "admin.users")
def users_unlock(ctx, p):
    uid = intval(p, "user_id", "User")
    with Tx(ctx.db):
        ctx.db.execute("UPDATE users SET failed_count=0, locked_until=NULL WHERE user_id=?", (uid,))
        audit(ctx, "USER_UNLOCK", "user", uid)
    return {"unlocked": True}


# ------------------------------------------------------------------ roles


@api("admin.roles.list", "admin.roles")
def roles_list(ctx, p):
    db = ctx.db
    out = []
    for r in db.execute("SELECT role_code,name FROM roles ORDER BY role_code"):
        out.append({"role_code": r[0], "name": r[1], "perms": sorted(load_permissions(db, r[0]))})
    return {"roles": out, "all_perms": rows(db.execute("SELECT perm,description FROM permissions ORDER BY perm"))}


@api("admin.roles.setPermissions", "admin.roles")
def roles_set(ctx, p):
    db = ctx.db
    role = req(p, "role_code", "Role")
    perms = p.get("perms") or []
    if not isinstance(perms, list):
        raise ApiError("VALIDATION", "perms must be a list")
    if role == "ADMIN":
        raise ApiError("VALIDATION", "The ADMIN role always holds every permission and cannot be edited")
    known = set(r[0] for r in db.execute("SELECT perm FROM permissions"))
    bad = [x for x in perms if x not in known]
    if bad:
        raise ApiError("VALIDATION", "Unknown permission: " + ", ".join(bad))
    with Tx(db):
        db.execute("DELETE FROM role_permissions WHERE role_code=?", (role,))
        for x in perms:
            db.execute("INSERT INTO role_permissions(role_code,perm) VALUES(?,?)", (role, x))
        audit(ctx, "ROLE_PERMS", "role", role, "OK", "%d permissions" % len(perms))
    return {"count": len(perms)}


# ------------------------------------------------------------------ configuration and lookups


@api("admin.config.list", "admin.config")
def config_list(ctx, p):
    return rows(ctx.db.execute("SELECT cfg_key,cfg_value,description FROM system_config ORDER BY cfg_key"))


@api("admin.config.set", "admin.config")
def config_set(ctx, p):
    db = ctx.db
    key = req(p, "cfg_key", "Key")
    val = req(p, "cfg_value", "Value", 300)
    row = one(db, "SELECT cfg_value FROM system_config WHERE cfg_key=?", (key,))
    if not row:
        raise ApiError("NOT_FOUND", "Unknown configuration key", 404)
    numeric = key.split(".")[0] in ("session", "lockout", "search", "policy", "uw", "claim", "refund", "billing", "doc", "fraud") \
        and key not in ("doc.allowed_ext", "locale.currency")
    if numeric:
        try:
            if float(val) < 0:
                raise ValueError
        except ValueError:
            raise ApiError("VALIDATION", "Value must be a non-negative number")
    if key == "search.max_rows" and not (1 <= int(float(val)) <= 5000):
        raise ApiError("VALIDATION", "search.max_rows must be between 1 and 5000")
    with Tx(db):
        db.execute("UPDATE system_config SET cfg_value=? WHERE cfg_key=?", (val, key))
        audit(ctx, "CONFIG_SET", "config", key, "OK", "%s -> %s" % (row[0], val))
    return {"saved": True}


@api("lookups.list")
def lookups_list(ctx, p):
    cat = opt(p, "category")
    if cat:
        return rows(ctx.db.execute("SELECT category,code,label,active FROM lookups WHERE category=? AND active=1 ORDER BY label", (cat,)))
    out = {}
    for r in ctx.db.execute("SELECT category,code,label FROM lookups WHERE active=1 ORDER BY category,label"):
        out.setdefault(r[0], []).append({"code": r[1], "label": r[2]})
    return out


@api("admin.lookups.list", "admin.lookups")
def lookups_admin_list(ctx, p):
    cat = opt(p, "category")
    if cat:
        return rows(ctx.db.execute("SELECT category,code,label,active FROM lookups WHERE category=? ORDER BY code", (cat,)))
    return rows(ctx.db.execute("SELECT category,code,label,active FROM lookups ORDER BY category,code"))


@api("admin.lookups.save", "admin.lookups")
def lookups_save(ctx, p):
    db = ctx.db
    cat = req(p, "category", "Category", 40)
    code = req(p, "code", "Code", 40)
    label = req(p, "label", "Label", 100)
    active = 1 if p.get("active", True) in (True, 1, "1", "true", "on") else 0
    with Tx(db):
        db.execute("INSERT INTO lookups(category,code,label,active) VALUES(?,?,?,?) "
                   "ON CONFLICT(category,code) DO UPDATE SET label=excluded.label, active=excluded.active",
                   (cat, code, label, active))
        audit(ctx, "LOOKUP_SAVE", "lookup", cat + "/" + code)
    return {"saved": True}


# ------------------------------------------------------------------ audit / error log


@api("admin.audit.search", "admin.audit")
def audit_search(ctx, p):
    sql = "SELECT id,ts,username,action,entity,entity_id,outcome,detail,correlation FROM audit_log WHERE 1=1"
    args = []
    for f, col in (("username", "username"), ("action", "action"), ("entity", "entity"), ("outcome", "outcome")):
        v = opt(p, f)
        if v:
            sql += " AND %s=?" % col
            args.append(v)
    v = opt(p, "entity_id")
    if v:
        sql += " AND entity_id=?"
        args.append(v)
    if opt(p, "from"):
        sql += " AND ts>=?"
        args.append(p["from"] + " 00:00:00")
    if opt(p, "to"):
        sql += " AND ts<=?"
        args.append(p["to"] + " 23:59:59")
    if opt(p, "q"):
        sql += " AND detail LIKE ? ESCAPE '\\'"
        args.append(like_arg(p["q"]))
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(search_limit(ctx.db, p))
    return rows(ctx.db.execute(sql, args))


@api("admin.errors.search", "admin.audit")
def errors_search(ctx, p):
    return rows(ctx.db.execute("SELECT id,ts,source,message,correlation,user_name FROM error_log ORDER BY id DESC LIMIT ?",
                               (search_limit(ctx.db, p),)))

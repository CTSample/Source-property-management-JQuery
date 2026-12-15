"""Documents, correspondence templates, tasks / diary, notifications."""
import base64
import os
import re
import uuid
from core import (api, ApiError, Tx, audit, cfg, cfg_int, req, opt, intval, oneof, rows, one, now_ts, today,
                  parse_date, money, like_arg, search_limit, abspath, ini)

ENTITIES = {"CUSTOMER": ("customers", "customer_id"), "POLICY": ("policies", "policy_id"), "CLAIM": ("claims", "claim_id")}


def doc_dir():
    d = abspath(ini("storage", "documents_dir"))
    os.makedirs(d, exist_ok=True)
    return d


def _entity_exists(db, entity, eid):
    t, k = ENTITIES[entity]
    if not one(db, "SELECT 1 AS x FROM %s WHERE %s=?" % (t, k), (eid,)):
        raise ApiError("NOT_FOUND", "%s %s not found" % (entity.title(), eid), 404)


@api("docs.list", "doc.view")
def docs_list(ctx, p):
    entity = oneof(req(p, "entity", "Entity"), list(ENTITIES), "Entity")
    eid = intval(p, "entity_id", "Entity id")
    return rows(ctx.db.execute("SELECT doc_id,title,filename,size,ts,username FROM documents WHERE entity=? AND entity_id=? ORDER BY doc_id DESC", (entity, eid)))


@api("docs.upload", "doc.upload")
def docs_upload(ctx, p):
    db = ctx.db
    entity = oneof(req(p, "entity", "Entity"), list(ENTITIES), "Entity")
    eid = intval(p, "entity_id", "Entity id")
    title = req(p, "title", "Title", 120)
    fname = os.path.basename(req(p, "filename", "File name", 120).replace("\\", "/"))
    ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
    allowed = [e.strip() for e in cfg(db, "doc.allowed_ext").split(",")]
    if ext not in allowed:
        raise ApiError("VALIDATION", "File type .%s is not allowed (allowed: %s)" % (ext, ", ".join(allowed)))
    try:
        raw = base64.b64decode(req(p, "content_b64", "File content", 4000000), validate=True)
    except (ValueError, TypeError):
        raise ApiError("VALIDATION", "File content is not valid base64")
    if len(raw) > cfg_int(db, "doc.max_kb") * 1024:
        raise ApiError("VALIDATION", "File is larger than %s KB" % cfg(db, "doc.max_kb"))
    if not raw:
        raise ApiError("VALIDATION", "File is empty")
    _entity_exists(db, entity, eid)
    stored = uuid.uuid4().hex + "." + ext
    with Tx(db):
        with open(os.path.join(doc_dir(), stored), "wb") as fh:
            fh.write(raw)
        did = db.execute("INSERT INTO documents(entity,entity_id,title,filename,stored,size,ts,username) VALUES(?,?,?,?,?,?,?,?)",
                         (entity, eid, title, fname, stored, len(raw), now_ts(), ctx.uname)).lastrowid
        audit(ctx, "DOC_UPLOAD", entity.lower(), eid, "OK", "%s (%d bytes)" % (fname, len(raw)))
    return {"doc_id": did}


@api("docs.download", "doc.view")
def docs_download(ctx, p):
    d = one(ctx.db, "SELECT * FROM documents WHERE doc_id=?", (intval(p, "doc_id", "Document"),))
    if not d:
        raise ApiError("NOT_FOUND", "Document not found", 404)
    path = os.path.join(doc_dir(), os.path.basename(d["stored"]))
    if not os.path.isfile(path):
        raise ApiError("NOT_FOUND", "Stored file is missing", 404)
    with open(path, "rb") as fh:
        data = fh.read()
    audit(ctx, "DOC_DOWNLOAD", "document", d["doc_id"], "OK", d["filename"])
    return {"filename": d["filename"], "content_b64": base64.b64encode(data).decode("ascii")}


@api("docs.delete", "doc.delete")
def docs_delete(ctx, p):
    db = ctx.db
    with Tx(db):
        d = one(db, "SELECT * FROM documents WHERE doc_id=?", (intval(p, "doc_id", "Document"),))
        if not d:
            raise ApiError("NOT_FOUND", "Document not found", 404)
        db.execute("DELETE FROM documents WHERE doc_id=?", (d["doc_id"],))
        audit(ctx, "DOC_DELETE", "document", d["doc_id"], "OK", d["filename"])
    try:
        os.remove(os.path.join(doc_dir(), os.path.basename(d["stored"])))
    except OSError:
        pass
    return {"deleted": True}


# ---------------------------------------------------------------- templates / correspondence


MERGE_RE = re.compile(r"\{\{(\w+)\}\}")


def merge(body, values):
    return MERGE_RE.sub(lambda m: str(values.get(m.group(1), "")), body)


@api("templates.list", "doc.view")
def templates_list(ctx, p):
    return rows(ctx.db.execute("SELECT template_id,code,name,body,active FROM templates ORDER BY code"))


@api("templates.save", "doc.template")
def templates_save(ctx, p):
    db = ctx.db
    code = req(p, "code", "Code", 30).upper()
    if not re.match(r"^[A-Z0-9_]+$", code):
        raise ApiError("VALIDATION", "Code may only contain letters, digits and underscores")
    name, body = req(p, "name", "Name", 100), req(p, "body", "Body", 5000)
    active = 1 if p.get("active", True) in (True, 1, "1", "true", "on") else 0
    with Tx(db):
        if one(db, "SELECT 1 AS x FROM templates WHERE code=?", (code,)):
            db.execute("UPDATE templates SET name=?,body=?,active=? WHERE code=?", (name, body, active, code))
        else:
            db.execute("INSERT INTO templates(code,name,body,active) VALUES(?,?,?,?)", (code, name, body, active))
        audit(ctx, "TEMPLATE_SAVE", "template", code)
    return {"code": code}


@api("correspondence.generate", "doc.generate")
def correspondence_generate(ctx, p):
    db = ctx.db
    code = req(p, "template", "Template")
    tpl = one(db, "SELECT * FROM templates WHERE code=? AND active=1", (code,))
    if not tpl:
        raise ApiError("NOT_FOUND", "Template not found or inactive", 404)
    cid = intval(p, "customer_id", "Customer")
    cust = one(db, "SELECT * FROM customers WHERE customer_id=?", (cid,))
    if not cust:
        raise ApiError("NOT_FOUND", "Customer not found", 404)
    vals = {"first_name": cust["first_name"], "last_name": cust["last_name"], "customer_no": cust["customer_no"], "today": today().isoformat()}
    pid = intval(p, "policy_id", required=False)
    if pid:
        pol = one(db, "SELECT * FROM policies WHERE policy_id=? AND customer_id=?", (pid, cid))
        if not pol:
            raise ApiError("VALIDATION", "That policy does not belong to this customer")
        vals.update(policy_no=pol["policy_no"], effective=pol["effective"], expiration=pol["expiration"], premium="%.2f" % money(pol["premium"]))
    subject = merge(tpl["name"], vals)
    body = merge(tpl["body"], vals)
    with Tx(db):
        cur = db.execute("INSERT INTO correspondence(customer_id,policy_id,template_code,subject,body,ts,username) VALUES(?,?,?,?,?,?,?)",
                         (cid, pid, code, subject, body, now_ts(), ctx.uname))
        audit(ctx, "CORRESPONDENCE", "customer", cid, "OK", code)
    return {"id": cur.lastrowid, "subject": subject, "body": body}


@api("correspondence.list", "doc.view")
def correspondence_list(ctx, p):
    cid = intval(p, "customer_id", "Customer")
    return rows(ctx.db.execute("SELECT id,policy_id,template_code,subject,body,ts,username FROM correspondence WHERE customer_id=? ORDER BY id DESC LIMIT 100", (cid,)))


# ---------------------------------------------------------------- tasks / diary


@api("tasks.list", "task.view")
def tasks_list(ctx, p):
    scope = opt(p, "scope", default="mine")
    sql = ("SELECT t.task_id,t.kind,t.title,t.notes,t.due_date,t.status,t.entity,t.entity_id,u.full_name AS assignee "
           "FROM tasks t LEFT JOIN users u ON u.user_id=t.assigned_to WHERE 1=1")
    args = []
    if scope == "mine" or not ctx.has("task.all"):
        sql += " AND t.assigned_to=?"
        args.append(ctx.uid)
    if opt(p, "status"):
        sql += " AND t.status=?"
        args.append(p["status"])
    if opt(p, "kind"):
        sql += " AND t.kind=?"
        args.append(p["kind"])
    sql += " ORDER BY t.due_date,t.task_id LIMIT ?"
    args.append(search_limit(ctx.db, p))
    out = rows(ctx.db.execute(sql, args))
    t = today().isoformat()
    for r in out:
        r["overdue"] = bool(r["status"] == "OPEN" and r["due_date"] < t)
    return out


@api("tasks.save", "task.edit")
def tasks_save(ctx, p):
    db = ctx.db
    kind = oneof(opt(p, "kind", default="TASK"), ["TASK", "DIARY"], "Kind")
    title = req(p, "title", "Title", 150)
    due = parse_date(p.get("due_date"), "Due date")
    assignee = intval(p, "assigned_to", required=False, default=ctx.uid)
    if assignee != ctx.uid:
        ctx.require("task.all")
    entity = opt(p, "entity")
    eid = intval(p, "entity_id", required=False)
    if entity:
        oneof(entity, list(ENTITIES), "Entity")
        if eid:
            _entity_exists(db, entity, eid)
    with Tx(db):
        if not one(db, "SELECT 1 AS x FROM users WHERE user_id=? AND active=1", (assignee,)):
            raise ApiError("VALIDATION", "Assignee not found or inactive")
        tid = db.execute("INSERT INTO tasks(kind,title,notes,assigned_to,due_date,status,entity,entity_id,created,created_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (kind, title, opt(p, "notes", 1000), assignee, due.isoformat(), "OPEN", entity, eid, now_ts(), ctx.uname)).lastrowid
        audit(ctx, "TASK_CREATE", "task", tid)
    return {"task_id": tid}


@api("tasks.complete", "task.edit")
def tasks_complete(ctx, p):
    db = ctx.db
    status = oneof(opt(p, "status", default="DONE"), ["DONE", "CANCELLED"], "Status")
    with Tx(db):
        t = one(db, "SELECT * FROM tasks WHERE task_id=?", (intval(p, "task_id", "Task"),))
        if not t:
            raise ApiError("NOT_FOUND", "Task not found", 404)
        if t["assigned_to"] != ctx.uid and not ctx.has("task.all"):
            ctx.require("task.all")
        if t["status"] != "OPEN":
            raise ApiError("INVALID_STATE", "Task is already " + t["status"], 409)
        db.execute("UPDATE tasks SET status=?,completed=? WHERE task_id=?", (status, now_ts(), t["task_id"]))
        audit(ctx, "TASK_" + status, "task", t["task_id"])
    return {"status": status}


@api("notifications.list")
def notifications_list(ctx, p):
    return rows(ctx.db.execute("SELECT id,ts,subject,body,read,entity,entity_id FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 50", (ctx.uid,)))


@api("notifications.read")
def notifications_read(ctx, p):
    nid = intval(p, "id", required=False)
    with Tx(ctx.db):
        if nid:
            ctx.db.execute("UPDATE notifications SET read=1 WHERE id=? AND user_id=?", (nid, ctx.uid))
        else:
            ctx.db.execute("UPDATE notifications SET read=1 WHERE user_id=?", (ctx.uid,))
    return {"ok": True}


def notify(db, user_id, subject, body="", entity=None, eid=None):
    db.execute("INSERT INTO notifications(user_id,ts,subject,body,entity,entity_id) VALUES(?,?,?,?,?,?)",
               (user_id, now_ts(), subject, body, entity, eid))

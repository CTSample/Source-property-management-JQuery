"""Batch jobs (renewal, expiration, fraud, payment, reserve), run history, and the in-process scheduler."""
import datetime
import threading
import time
from decimal import Decimal
from core import (api, ApiError, Tx, audit, cfg_int, cfg_cents, req, opt, intval, oneof, rows, one, now_ts, today,
                  parse_date, money, log_error, Ctx, connect, ini, LOG)
import svc_policy
import svc_claims
import svc_docs

JOBS = {}


def job(name, title):
    def deco(fn):
        JOBS[name] = (title, fn)
        return fn
    return deco


def _task_once(db, title, entity, eid, user_id, due):
    """Create a task unless an open one with the same title and target already exists (keeps jobs idempotent)."""
    if one(db, "SELECT 1 AS x FROM tasks WHERE title=? AND entity=? AND entity_id=? AND status='OPEN'", (title, entity, eid)):
        return 0
    db.execute("INSERT INTO tasks(kind,title,notes,assigned_to,due_date,status,entity,entity_id,created,created_by) VALUES('TASK',?,?,?,?,'OPEN',?,?,?,'batch')",
               (title, "Created by batch job", user_id, due.isoformat(), entity, eid, now_ts()))
    return 1


def _first_user(db, role):
    r = one(db, "SELECT user_id FROM users WHERE role_code=? AND active=1 ORDER BY user_id", (role,))
    return r["user_id"] if r else None


@job("RENEWAL", "Renewal processor")
def renewal(ctx, run_date):
    db = ctx.db
    horizon = run_date + datetime.timedelta(days=cfg_int(db, "policy.renewal_window_days"))
    n = 0
    for pol in db.execute("SELECT * FROM policies po WHERE status='ACTIVE' AND expiration<=? AND expiration>=? AND NOT EXISTS "
                          "(SELECT 1 FROM policies r WHERE r.renewal_of=po.policy_id)", (horizon.isoformat(), run_date.isoformat())).fetchall():
        svc_policy.create_renewal(ctx, pol)
        n += 1
    return n, "%d renewal quotes created" % n


@job("EXPIRATION", "Expiration processor")
def expiration(ctx, run_date):
    db = ctx.db
    n = 0
    for pol in db.execute("SELECT * FROM policies WHERE status='ACTIVE' AND expiration<?", (run_date.isoformat(),)).fetchall():
        renewed = one(db, "SELECT 1 AS x FROM policies WHERE renewal_of=? AND status='ACTIVE'", (pol["policy_id"],))
        svc_policy.set_status(ctx, pol, "EXPIRED" if renewed else "NONRENEWED", "EXPIRE", "Expired by batch on %s" % run_date)
        n += 1
    stale = db.execute("UPDATE policies SET status='DECLINED' WHERE status IN ('QUOTE') AND effective<?", ((run_date - datetime.timedelta(days=90)).isoformat(),)).rowcount
    return n + stale, "%d policies expired, %d stale quotes declined" % (n, stale)


@job("FRAUD", "Fraud scoring")
def fraud(ctx, run_date):
    db = ctx.db
    n = flagged = 0
    for c in db.execute("SELECT * FROM claims WHERE status NOT IN ('CLOSED','DENIED')").fetchall():
        before = c["siu"]
        _s, siu = svc_claims.apply_fraud(ctx, c)
        n += 1
        if siu and not before:
            flagged += 1
            mgr = _first_user(db, "CLAIMS_MGR")
            if mgr:
                svc_docs.notify(db, mgr, "SIU referral: " + c["claim_no"], "Claim scored above SIU threshold", "CLAIM", c["claim_id"])
    return n, "%d claims scored, %d newly referred to SIU" % (n, flagged)


@job("PAYMENT", "Payment batch (late fees and cancellation notices)")
def payment(ctx, run_date):
    db = ctx.db
    grace = cfg_int(db, "billing.grace_days")
    fee = cfg_cents(db, "billing.late_fee")
    n = 0
    cutoff = (run_date - datetime.timedelta(days=grace)).isoformat()
    for inv in db.execute("SELECT i.*,po.status AS pstatus FROM invoices i JOIN policies po ON po.policy_id=i.policy_id "
                          "WHERE i.status='OPEN' AND i.kind IN ('PREMIUM','INSTALLMENT','ENDORSEMENT') AND i.due_date<? AND po.status='ACTIVE'", (cutoff,)).fetchall():
        has = one(db, "SELECT 1 AS x FROM invoices WHERE policy_id=? AND kind='LATE_FEE' AND created>=?", (inv["policy_id"], inv["due_date"]))
        if has or fee <= 0:
            continue
        no = svc_policy.next_number(db, "INV", "invoices", "invoice_no")
        db.execute("INSERT INTO invoices(invoice_no,policy_id,kind,amount,due_date,status,created) VALUES(?,?,?,?,?,'OPEN',?)",
                   (no, inv["policy_id"], "LATE_FEE", fee, run_date.isoformat(), now_ts()))
        svc_policy.history(ctx, inv["policy_id"], "LATE_FEE", "Late fee for %s" % inv["invoice_no"])
        n += 1
    notices = 0
    old = (run_date - datetime.timedelta(days=30)).isoformat()
    for inv in db.execute("SELECT DISTINCT i.policy_id FROM invoices i JOIN policies po ON po.policy_id=i.policy_id "
                          "WHERE i.status='OPEN' AND i.due_date<? AND po.status='ACTIVE' AND i.kind<>'LATE_FEE'", (old,)).fetchall():
        uid = _first_user(db, "BILLING") or _first_user(db, "ADMIN")
        notices += _task_once(db, "Cancellation notice - non-payment", "POLICY", inv["policy_id"], uid, run_date + datetime.timedelta(days=7))
    return n + notices, "%d late fees charged, %d cancellation-notice tasks" % (n, notices)


@job("RESERVE", "Reserve recalculation and claims aging")
def reserve(ctx, run_date):
    db = ctx.db
    n = 0
    for c in db.execute("SELECT c.*,po.dwelling_limit FROM claims c JOIN policies po ON po.policy_id=c.policy_id "
                        "WHERE c.status IN ('OPEN','INVESTIGATING','REOPENED') AND c.reserve < c.paid + 1").fetchall():
        target = max(c["paid"], c["dwelling_limit"] * 100 // 100)   # 1% of dwelling limit, in cents
        db.execute("UPDATE claims SET reserve=? WHERE claim_id=?", (target, c["claim_id"]))
        db.execute("INSERT INTO claim_reserves(claim_id,ts,username,change,new_total,reason) VALUES(?,?,?,?,?,?)",
                   (c["claim_id"], now_ts(), "batch", target - c["reserve"], target, "Automatic minimum reserve"))
        n += 1
    aged = 0
    limit = (run_date - datetime.timedelta(days=30)).isoformat()
    for c in db.execute("SELECT c.claim_id,c.claim_no,c.adjuster_id FROM claims c WHERE c.status IN ('OPEN','INVESTIGATING') AND c.reported<? AND NOT EXISTS "
                        "(SELECT 1 FROM claim_activities a WHERE a.claim_id=c.claim_id AND a.ts>=?)", (limit, limit)).fetchall():
        uid = c["adjuster_id"] or _first_user(db, "CLAIMS_MGR")
        aged += _task_once(db, "Aged claim follow-up", "CLAIM", c["claim_id"], uid, run_date)
    return n + aged, "%d reserves set, %d aged-claim tasks" % (n, aged)


# ----------------------------------------------------------------- runner


def run_job(db, name, run_date=None, user=None):
    if name not in JOBS:
        raise ApiError("NOT_FOUND", "Unknown job " + name, 404)
    run_date = run_date or today()
    title, fn = JOBS[name]
    ctx = Ctx(db, user=user, system=True)
    rid = db.execute("INSERT INTO job_runs(job,started,status,run_date) VALUES(?,?,?,?)", (name, now_ts(), "RUNNING", run_date.isoformat())).lastrowid
    try:
        with Tx(db):
            affected, msg = fn(ctx, run_date)
            audit(ctx, "BATCH_JOB", "job", name, "OK", msg)
        db.execute("UPDATE job_runs SET status='OK',finished=?,affected=?,message=? WHERE run_id=?", (now_ts(), affected, msg, rid))
        return {"run_id": rid, "job": name, "status": "OK", "affected": affected, "message": msg}
    except Exception as e:   # the job's transaction has rolled back; record the failure
        LOG.exception("job %s failed", name)
        log_error(db, "batch:" + name, e)
        db.execute("UPDATE job_runs SET status='FAILED',finished=?,message=? WHERE run_id=?", (now_ts(), str(e)[:500], rid))
        return {"run_id": rid, "job": name, "status": "FAILED", "affected": 0, "message": str(e)}


@api("batch.list", "batch.view")
def batch_list(ctx, p):
    out = []
    for name, (title, _fn) in JOBS.items():
        last = one(ctx.db, "SELECT started,finished,status,affected,message FROM job_runs WHERE job=? ORDER BY run_id DESC", (name,))
        out.append({"job": name, "title": title, "last": last})
    return out


@api("batch.history", "batch.view")
def batch_history(ctx, p):
    sql, args = "SELECT run_id,job,started,finished,status,affected,message,run_date FROM job_runs WHERE 1=1", []
    if opt(p, "job"):
        sql += " AND job=?"
        args.append(p["job"])
    return rows(ctx.db.execute(sql + " ORDER BY run_id DESC LIMIT 100", args))


@api("batch.run", "batch.run")
def batch_run(ctx, p):
    name = oneof(req(p, "job", "Job"), list(JOBS), "Job")
    audit(ctx, "BATCH_START", "job", name)
    return run_job(ctx.db, name, user=ctx.user)


# ----------------------------------------------------------------- scheduler


class Scheduler(threading.Thread):
    """Runs each job at most once per calendar day; the job_runs table makes this safe across restarts."""

    def __init__(self):
        threading.Thread.__init__(self, name="scheduler")
        self.daemon = True
        self.stop_event = threading.Event()

    def run(self):
        poll = int(ini("scheduler", "poll_seconds"))
        while not self.stop_event.wait(poll):
            try:
                self.tick()
            except Exception:
                LOG.exception("scheduler tick failed")

    def tick(self):
        db = connect()
        try:
            t = today().isoformat()
            for name in JOBS:
                if not one(db, "SELECT 1 AS x FROM job_runs WHERE job=? AND run_date=? AND status='OK'", (name, t)):
                    run_job(db, name)
        finally:
            db.close()

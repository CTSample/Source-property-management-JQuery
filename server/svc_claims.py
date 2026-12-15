"""Claims: FNOL, status workflow, reserves, payments, activities, subrogation, fraud scoring."""
import datetime
from core import (api, ApiError, Tx, audit, cfg_int, cfg_cents, req, opt, intval, oneof, rows, one, now_ts, today,
                  parse_date, to_cents, money, like_arg, search_limit, next_number)

CAUSES = ["FIRE", "WIND", "HAIL", "WATER", "THEFT", "VANDALISM", "LIGHTNING", "LIABILITY", "OTHER"]

CLAIM_TRANSITIONS = {
    "OPEN": {"INVESTIGATING", "APPROVED", "DENIED"},
    "INVESTIGATING": {"APPROVED", "DENIED"},
    "APPROVED": {"SETTLED", "DENIED"},
    "SETTLED": {"CLOSED", "REOPENED"},
    "DENIED": {"CLOSED", "REOPENED"},
    "CLOSED": {"REOPENED"},
    "REOPENED": {"INVESTIGATING", "APPROVED", "DENIED"},
}


def get_claim(db, claim_id):
    c = one(db, "SELECT * FROM claims WHERE claim_id=?", (claim_id,))
    if not c:
        raise ApiError("NOT_FOUND", "Claim not found", 404)
    return c


def activity(ctx, claim_id, kind, note):
    ctx.db.execute("INSERT INTO claim_activities(claim_id,ts,username,kind,note) VALUES(?,?,?,?,?)",
                   (claim_id, now_ts(), ctx.uname, kind, note))


def policy_covers(pol, loss):
    """A loss is covered when it falls inside the term and before any cancellation date."""
    if not (pol["effective"] <= loss.isoformat() <= pol["expiration"]):
        return False
    if pol["cancel_date"] and loss.isoformat() > pol["cancel_date"]:
        return False
    return pol["status"] in ("ACTIVE", "CANCELLED", "EXPIRED")


def fraud_score(db, claim, pol):
    """Rule-based score 0..100 with a list of the rules that fired."""
    score, hits = 0, []
    loss = parse_date(claim["loss_date"])
    eff = parse_date(pol["effective"])
    if (loss - eff).days < 30:
        score += 30
        hits.append("Loss within 30 days of policy inception")
    if pol["bound_ts"] and (loss - parse_date(pol["bound_ts"][:10])).days < 0:
        score += 20
        hits.append("Loss predates binding")
    n = one(db, "SELECT COUNT(*) AS n FROM claims c JOIN policies p ON p.policy_id=c.policy_id WHERE p.customer_id=? AND c.claim_id<>?",
            (pol["customer_id"], claim["claim_id"]))["n"]
    if n >= 2:
        score += 25
        hits.append("%d other claims for this customer" % n)
    if (parse_date(claim["reported"]) - loss).days > 60:
        score += 15
        hits.append("Reported more than 60 days after the loss")
    if pol["cancel_date"] and (parse_date(pol["cancel_date"]) - loss).days <= 14:
        score += 20
        hits.append("Loss shortly before cancellation")
    if claim["reserve"] >= 5000000:
        score += 10
        hits.append("Large reserve")
    return min(score, 100), hits


def apply_fraud(ctx, claim):
    pol = one(ctx.db, "SELECT * FROM policies WHERE policy_id=?", (claim["policy_id"],))
    score, hits = fraud_score(ctx.db, claim, pol)
    siu = 1 if score >= cfg_int(ctx.db, "fraud.siu_score") else 0
    ctx.db.execute("UPDATE claims SET fraud_score=?,siu=?,fraud_note=? WHERE claim_id=?", (score, siu, "; ".join(hits), claim["claim_id"]))
    if siu and not claim["siu"]:
        activity(ctx, claim["claim_id"], "SIU", "Referred to SIU, score %d: %s" % (score, "; ".join(hits)))
        audit(ctx, "SIU_REFERRAL", "claim", claim["claim_id"], "OK", "score %d" % score)
    return score, siu


@api("claims.search", "claim.view")
def claims_search(ctx, p):
    sql = ("SELECT cl.claim_id,cl.claim_no,cl.status,cl.loss_date,cl.cause,cl.reserve,cl.paid,cl.fraud_score,cl.siu,po.policy_no,"
           "c.first_name||' '||c.last_name AS customer FROM claims cl JOIN policies po ON po.policy_id=cl.policy_id "
           "JOIN customers c ON c.customer_id=po.customer_id WHERE 1=1")
    args = []
    if opt(p, "claim_no"):
        sql += " AND cl.claim_no LIKE ? ESCAPE '\\'"
        args.append(like_arg(p["claim_no"]))
    if opt(p, "policy_no"):
        sql += " AND po.policy_no LIKE ? ESCAPE '\\'"
        args.append(like_arg(p["policy_no"]))
    if opt(p, "status"):
        sql += " AND cl.status=?"
        args.append(p["status"])
    if opt(p, "cause"):
        sql += " AND cl.cause=?"
        args.append(p["cause"])
    if opt(p, "customer"):
        sql += " AND (c.last_name LIKE ? ESCAPE '\\' OR c.first_name LIKE ? ESCAPE '\\')"
        args += [like_arg(p["customer"])] * 2
    if opt(p, "siu") in ("1", 1, True):
        sql += " AND cl.siu=1"
    sql += " ORDER BY cl.claim_id DESC LIMIT ?"
    args.append(search_limit(ctx.db, p))
    out = rows(ctx.db.execute(sql, args))
    for r in out:
        r["reserve"], r["paid"] = money(r["reserve"]), money(r["paid"])
    return out


@api("claims.get", "claim.view")
def claims_get(ctx, p):
    db = ctx.db
    c = get_claim(db, intval(p, "claim_id", "Claim"))
    c["policy"] = one(db, "SELECT policy_id,policy_no,status,effective,expiration,dwelling_limit,deductible,customer_id FROM policies WHERE policy_id=?", (c["policy_id"],))
    c["customer"] = one(db, "SELECT customer_id,customer_no,first_name,last_name,phone FROM customers WHERE customer_id=?", (c["policy"]["customer_id"],))
    c["adjuster"] = one(db, "SELECT user_id,full_name FROM users WHERE user_id=?", (c["adjuster_id"],)) if c["adjuster_id"] else None
    c["payments"] = rows(db.execute("SELECT ts,username,payee,pay_type,amount,note FROM claim_payments WHERE claim_id=? ORDER BY id", (c["claim_id"],)))
    for x in c["payments"]:
        x["amount"] = money(x["amount"])
    c["reserves"] = rows(db.execute("SELECT ts,username,change,new_total,reason FROM claim_reserves WHERE claim_id=? ORDER BY id", (c["claim_id"],)))
    for x in c["reserves"]:
        x["change"], x["new_total"] = money(x["change"]), money(x["new_total"])
    c["activities"] = rows(db.execute("SELECT ts,username,kind,note FROM claim_activities WHERE claim_id=? ORDER BY id DESC", (c["claim_id"],)))
    c["subrogations"] = rows(db.execute("SELECT id,target,sought,recovered,status FROM subrogations WHERE claim_id=?", (c["claim_id"],)))
    for x in c["subrogations"]:
        x["sought"], x["recovered"] = money(x["sought"]), money(x["recovered"])
    for k in ("reserve", "paid", "recovered"):
        c[k] = money(c[k])
    c["transitions"] = sorted(CLAIM_TRANSITIONS.get(c["status"], ()))
    return c


@api("claims.create", "claim.create")
def claims_create(ctx, p):
    db = ctx.db
    pid = intval(p, "policy_id", "Policy")
    loss = parse_date(p.get("loss_date"), "Date of loss")
    if loss > today():
        raise ApiError("VALIDATION", "Date of loss cannot be in the future")
    cause = oneof(req(p, "cause", "Cause of loss"), CAUSES, "Cause of loss")
    desc = req(p, "description", "Description", 2000)
    with Tx(db):
        pol = one(db, "SELECT * FROM policies WHERE policy_id=?", (pid,))
        if not pol:
            raise ApiError("NOT_FOUND", "Policy not found", 404)
        if not policy_covers(pol, loss):
            audit(ctx, "CLAIM_CREATE", "policy", pid, "BLOCKED", "loss %s outside coverage" % loss)
            raise ApiError("NOT_COVERED", "The date of loss is outside the period of coverage of policy " + pol["policy_no"], 409)
        dup = one(db, "SELECT claim_no FROM claims WHERE policy_id=? AND loss_date=? AND cause=?", (pid, loss.isoformat(), cause))
        if dup:
            raise ApiError("DUPLICATE", "Claim %s already reports this loss" % dup["claim_no"], 409)
        no = next_number(db, "CLM", "claims", "claim_no")
        reserve = to_cents(p.get("initial_reserve") or 0, "Initial reserve")
        cur = db.execute("INSERT INTO claims(claim_no,policy_id,loss_date,reported,cause,description,status,reserve,created_by) VALUES(?,?,?,?,?,?,?,?,?)",
                         (no, pid, loss.isoformat(), today().isoformat(), cause, desc, "OPEN", reserve, ctx.uname))
        cid = cur.lastrowid
        if reserve:
            db.execute("INSERT INTO claim_reserves(claim_id,ts,username,change,new_total,reason) VALUES(?,?,?,?,?,?)",
                       (cid, now_ts(), ctx.uname, reserve, reserve, "Initial reserve"))
        activity(ctx, cid, "FNOL", "First notice of loss recorded")
        claim = get_claim(db, cid)
        score, siu = apply_fraud(ctx, claim)
        audit(ctx, "CLAIM_CREATE", "claim", cid, "OK", no)
    return {"claim_id": cid, "claim_no": no, "fraud_score": score, "siu": bool(siu)}


@api("claims.setStatus", "claim.edit")
def claims_set_status(ctx, p):
    db = ctx.db
    cid = intval(p, "claim_id", "Claim")
    new = oneof(req(p, "status", "Status"), list(CLAIM_TRANSITIONS), "Status")
    note = opt(p, "note", 500, "")
    with Tx(db):
        c = get_claim(db, cid)
        if new not in CLAIM_TRANSITIONS.get(c["status"], ()):
            raise ApiError("INVALID_STATE", "A claim cannot change from %s to %s" % (c["status"], new), 409)
        if new in ("DENIED", "APPROVED", "REOPENED") and not note:
            raise ApiError("VALIDATION", "A note is required when setting the status to " + new)
        if new == "APPROVED" and c["reserve"] > cfg_cents(db, "claim.approval_threshold"):
            ctx.require("claim.approve")
        if new == "APPROVED" and c["siu"]:
            ctx.require("claim.approve")
        if new == "CLOSED":
            if c["paid"] > c["reserve"]:
                raise ApiError("INVALID_STATE", "Paid exceeds reserve; correct the reserve before closing", 409)
        extra = ""
        if new == "CLOSED":
            extra = ",closed_ts='%s'" % now_ts()
            if c["reserve"] != c["paid"]:
                delta = c["paid"] - c["reserve"]
                db.execute("INSERT INTO claim_reserves(claim_id,ts,username,change,new_total,reason) VALUES(?,?,?,?,?,?)",
                           (cid, now_ts(), ctx.uname, delta, c["paid"], "Reserve released on closing"))
                db.execute("UPDATE claims SET reserve=? WHERE claim_id=?", (c["paid"], cid))
        if new == "REOPENED":
            extra = ",closed_ts=NULL"
        db.execute("UPDATE claims SET status=?%s WHERE claim_id=?" % extra, (new, cid))
        activity(ctx, cid, "STATUS", "%s -> %s %s" % (c["status"], new, note))
        audit(ctx, "CLAIM_STATUS", "claim", cid, "OK", "%s -> %s" % (c["status"], new))
    return {"status": new}


@api("claims.assign", "claim.edit")
def claims_assign(ctx, p):
    db = ctx.db
    cid = intval(p, "claim_id", "Claim")
    uid = intval(p, "user_id", "Adjuster")
    with Tx(db):
        get_claim(db, cid)
        u = one(db, "SELECT user_id,full_name,role_code,active FROM users WHERE user_id=?", (uid,))
        if not u or not u["active"]:
            raise ApiError("VALIDATION", "Adjuster not found or inactive")
        if u["role_code"] not in ("ADJUSTER", "CLAIMS_MGR"):
            raise ApiError("VALIDATION", "Only adjusters or claims managers can be assigned to claims")
        db.execute("UPDATE claims SET adjuster_id=? WHERE claim_id=?", (uid, cid))
        activity(ctx, cid, "ASSIGN", "Assigned to " + u["full_name"])
        audit(ctx, "CLAIM_ASSIGN", "claim", cid, "OK", u["full_name"])
    return {"adjuster": u["full_name"]}


@api("claims.reserve", "claim.reserve")
def claims_reserve(ctx, p):
    db = ctx.db
    cid = intval(p, "claim_id", "Claim")
    new_total = to_cents(req(p, "new_total", "New reserve"), "New reserve")
    reason = req(p, "reason", "Reason", 300)
    with Tx(db):
        c = get_claim(db, cid)
        if c["status"] in ("CLOSED",):
            raise ApiError("INVALID_STATE", "Closed claims cannot be reserved; reopen first", 409)
        pol = one(db, "SELECT dwelling_limit,contents_limit,liability_limit FROM policies WHERE policy_id=?", (c["policy_id"],))
        cap = (pol["dwelling_limit"] + pol["contents_limit"] + pol["liability_limit"]) * 100
        if new_total < c["paid"]:
            raise ApiError("VALIDATION", "Reserve cannot be lower than the amount already paid (%.2f)" % money(c["paid"]))
        if new_total > cap:
            raise ApiError("VALIDATION", "Reserve cannot exceed the total policy limits")
        change = new_total - c["reserve"]
        if change == 0:
            raise ApiError("VALIDATION", "The reserve is unchanged")
        db.execute("UPDATE claims SET reserve=? WHERE claim_id=?", (new_total, cid))
        db.execute("INSERT INTO claim_reserves(claim_id,ts,username,change,new_total,reason) VALUES(?,?,?,?,?,?)",
                   (cid, now_ts(), ctx.uname, change, new_total, reason))
        activity(ctx, cid, "RESERVE", "Reserve %+.2f to %.2f: %s" % (money(change), money(new_total), reason))
        audit(ctx, "RESERVE", "claim", cid, "OK", "%+d cents" % change)
        score, _siu = apply_fraud(ctx, get_claim(db, cid))
    return {"reserve": money(new_total), "fraud_score": score}


@api("claims.pay", "claim.pay")
def claims_pay(ctx, p):
    db = ctx.db
    cid = intval(p, "claim_id", "Claim")
    amount = to_cents(req(p, "amount", "Amount"), "Amount", allow_zero=False)
    ptype = oneof(req(p, "pay_type", "Payment type"), ["INDEMNITY", "EXPENSE", "ALE"], "Payment type")
    payee = req(p, "payee", "Payee", 120)
    note = opt(p, "note", 300, "")
    with Tx(db):
        c = get_claim(db, cid)
        if c["status"] not in ("APPROVED", "SETTLED"):
            raise ApiError("INVALID_STATE", "Payments require an approved claim (status is %s)" % c["status"], 409)
        if c["siu"] and not ctx.has("claim.approve"):
            raise ApiError("INVALID_STATE", "Claim is under SIU review; a claims manager must release payment", 409)
        if c["paid"] + amount > c["reserve"]:
            raise ApiError("VALIDATION", "Payment would exceed the reserve; remaining reserve is %.2f" % money(c["reserve"] - c["paid"]))
        if amount > cfg_cents(db, "claim.approval_threshold"):
            ctx.require("claim.approve")
        db.execute("INSERT INTO claim_payments(claim_id,ts,username,payee,pay_type,amount,note) VALUES(?,?,?,?,?,?,?)",
                   (cid, now_ts(), ctx.uname, payee, ptype, amount, note))
        db.execute("UPDATE claims SET paid=paid+? WHERE claim_id=?", (amount, cid))
        activity(ctx, cid, "PAYMENT", "%s payment %.2f to %s" % (ptype, money(amount), payee))
        audit(ctx, "CLAIM_PAYMENT", "claim", cid, "OK", "%s %d cents" % (ptype, amount))
    return {"paid": money(c["paid"] + amount), "remaining_reserve": money(c["reserve"] - c["paid"] - amount)}


@api("claims.addActivity", "claim.edit")
def claims_add_activity(ctx, p):
    db = ctx.db
    cid = intval(p, "claim_id", "Claim")
    kind = oneof(opt(p, "kind", default="NOTE"), ["NOTE", "CALL", "INSPECTION", "EMAIL"], "Kind")
    note = req(p, "note", "Note", 1000)
    with Tx(db):
        get_claim(db, cid)
        activity(ctx, cid, kind, note)
    return {"ok": True}


@api("claims.subrogate", "claim.subro")
def claims_subrogate(ctx, p):
    db = ctx.db
    cid = intval(p, "claim_id", "Claim")
    sid = intval(p, "id", required=False)
    with Tx(db):
        c = get_claim(db, cid)
        if sid:
            rec = to_cents(req(p, "recovered", "Recovered amount"), "Recovered amount", allow_zero=False)
            s = one(db, "SELECT * FROM subrogations WHERE id=? AND claim_id=?", (sid, cid))
            if not s:
                raise ApiError("NOT_FOUND", "Subrogation not found", 404)
            if s["recovered"] + rec > s["sought"]:
                raise ApiError("VALIDATION", "Recovery exceeds the amount sought")
            tot = s["recovered"] + rec
            status = "RECOVERED" if tot == s["sought"] else "PARTIAL"
            db.execute("UPDATE subrogations SET recovered=?,status=? WHERE id=?", (tot, status, sid))
            db.execute("UPDATE claims SET recovered=recovered+? WHERE claim_id=?", (rec, cid))
            activity(ctx, cid, "SUBRO", "Recovered %.2f from %s" % (money(rec), s["target"]))
        else:
            target = req(p, "target", "Responsible party", 120)
            sought = to_cents(req(p, "sought", "Amount sought"), "Amount sought", allow_zero=False)
            if sought > c["paid"]:
                raise ApiError("VALIDATION", "Amount sought cannot exceed the amount paid (%.2f)" % money(c["paid"]))
            sid = db.execute("INSERT INTO subrogations(claim_id,target,sought,status,created) VALUES(?,?,?,?,?)",
                             (cid, target, sought, "OPEN", now_ts())).lastrowid
            activity(ctx, cid, "SUBRO", "Subrogation opened against %s for %.2f" % (target, money(sought)))
        audit(ctx, "SUBROGATION", "claim", cid, "OK", "id %s" % sid)
    return {"id": sid}


@api("claims.myQueue", "claim.view")
def claims_queue(ctx, p):
    out = rows(ctx.db.execute(
        "SELECT claim_id,claim_no,status,loss_date,cause,reserve FROM claims WHERE adjuster_id=? AND status IN ('OPEN','INVESTIGATING','REOPENED','APPROVED') ORDER BY loss_date LIMIT 100",
        (ctx.uid,)))
    for r in out:
        r["reserve"] = money(r["reserve"])
    return out

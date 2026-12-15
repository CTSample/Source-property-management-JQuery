"""Billing: invoices, payments, refunds, payment plans, commissions."""
import datetime
from decimal import Decimal
from core import (api, ApiError, Tx, audit, cfg_int, cfg_cents, req, opt, intval, oneof, rows, one, now_ts, today,
                  parse_date, to_cents, money, dec_round, round_c, like_arg, search_limit, next_number)


def invoice_row(r):
    r["amount"], r["paid"] = money(r["amount"]), money(r["paid"])
    r["balance"] = round(r["amount"] - r["paid"], 2)
    return r


@api("billing.invoices", "billing.view")
def billing_invoices(ctx, p):
    sql = ("SELECT i.invoice_id,i.invoice_no,i.kind,i.amount,i.paid,i.due_date,i.status,po.policy_id,po.policy_no,"
           "c.first_name||' '||c.last_name AS customer FROM invoices i JOIN policies po ON po.policy_id=i.policy_id "
           "JOIN customers c ON c.customer_id=po.customer_id WHERE 1=1")
    args = []
    if opt(p, "status"):
        sql += " AND i.status=?"
        args.append(p["status"])
    if opt(p, "policy_no"):
        sql += " AND po.policy_no LIKE ? ESCAPE '\\'"
        args.append(like_arg(p["policy_no"]))
    if opt(p, "policy_id"):
        sql += " AND i.policy_id=?"
        args.append(intval(p, "policy_id"))
    if opt(p, "overdue") in ("1", 1, True):
        sql += " AND i.status='OPEN' AND i.due_date<?"
        args.append(today().isoformat())
    sql += " ORDER BY i.due_date DESC, i.invoice_id DESC LIMIT ?"
    args.append(search_limit(ctx.db, p))
    return [invoice_row(r) for r in rows(ctx.db.execute(sql, args))]


@api("billing.pay", "billing.pay")
def billing_pay(ctx, p):
    db = ctx.db
    iid = intval(p, "invoice_id", "Invoice")
    amount = to_cents(req(p, "amount", "Amount"), "Amount", allow_zero=False)
    method = oneof(req(p, "method", "Method"), ["CHECK", "EFT", "CARD", "CASH"], "Method")
    ref = opt(p, "reference", 60, "")
    if method == "CASH" and amount > 1000000:
        raise ApiError("VALIDATION", "Cash payments are limited to 10,000.00")
    with Tx(db):
        inv = one(db, "SELECT * FROM invoices WHERE invoice_id=?", (iid,))
        if not inv:
            raise ApiError("NOT_FOUND", "Invoice not found", 404)
        if inv["status"] != "OPEN":
            raise ApiError("INVALID_STATE", "Invoice %s is %s and cannot take payments" % (inv["invoice_no"], inv["status"]), 409)
        bal = inv["amount"] - inv["paid"]
        if amount > bal:
            raise ApiError("VALIDATION", "Payment exceeds the balance of %.2f" % money(bal))
        if method in ("CHECK", "EFT") and not ref:
            raise ApiError("VALIDATION", "A reference number is required for %s payments" % method)
        db.execute("INSERT INTO payments(invoice_id,policy_id,ts,username,amount,method,reference) VALUES(?,?,?,?,?,?,?)",
                   (iid, inv["policy_id"], now_ts(), ctx.uname, amount, method, ref))
        newpaid = inv["paid"] + amount
        db.execute("UPDATE invoices SET paid=?, status=? WHERE invoice_id=?", (newpaid, "PAID" if newpaid == inv["amount"] else "OPEN", iid))
        db.execute("INSERT INTO policy_history(policy_id,ts,username,action,detail,premium_delta) VALUES(?,?,?,?,?,0)",
                   (inv["policy_id"], now_ts(), ctx.uname, "PAYMENT", "%s %.2f on %s" % (method, money(amount), inv["invoice_no"])))
        audit(ctx, "PAYMENT", "invoice", iid, "OK", "%s %d cents" % (method, amount))
    return {"paid": money(newpaid), "balance": money(inv["amount"] - newpaid), "status": "PAID" if newpaid == inv["amount"] else "OPEN"}


@api("billing.payments", "billing.view")
def billing_payments(ctx, p):
    sql = ("SELECT pm.payment_id,pm.ts,pm.username,pm.amount,pm.method,pm.reference,i.invoice_no,po.policy_no FROM payments pm "
           "JOIN invoices i ON i.invoice_id=pm.invoice_id JOIN policies po ON po.policy_id=pm.policy_id WHERE 1=1")
    args = []
    if opt(p, "policy_id"):
        sql += " AND pm.policy_id=?"
        args.append(intval(p, "policy_id"))
    sql += " ORDER BY pm.payment_id DESC LIMIT ?"
    args.append(search_limit(ctx.db, p))
    out = rows(ctx.db.execute(sql, args))
    for r in out:
        r["amount"] = money(r["amount"])
    return out


@api("billing.refunds", "billing.view")
def billing_refunds(ctx, p):
    sql = ("SELECT r.refund_id,r.policy_id,po.policy_no,r.amount,r.reason,r.status,r.requested_by,r.decided_by,r.created FROM refunds r "
           "JOIN policies po ON po.policy_id=r.policy_id WHERE 1=1")
    args = []
    if opt(p, "status"):
        sql += " AND r.status=?"
        args.append(p["status"])
    sql += " ORDER BY r.refund_id DESC LIMIT ?"
    args.append(search_limit(ctx.db, p))
    out = rows(ctx.db.execute(sql, args))
    for r in out:
        r["amount"] = money(r["amount"])
    return out


@api("billing.refundDecide", "billing.refund")
def billing_refund_decide(ctx, p):
    db = ctx.db
    rid = intval(p, "refund_id", "Refund")
    decision = oneof(req(p, "decision", "Decision"), ["APPROVED", "REJECTED", "PAID"], "Decision")
    with Tx(db):
        r = one(db, "SELECT * FROM refunds WHERE refund_id=?", (rid,))
        if not r:
            raise ApiError("NOT_FOUND", "Refund not found", 404)
        allowed = {"PENDING": {"APPROVED", "REJECTED"}, "APPROVED": {"PAID"}}
        if decision not in allowed.get(r["status"], ()):
            raise ApiError("INVALID_STATE", "A refund cannot change from %s to %s" % (r["status"], decision), 409)
        if decision in ("APPROVED", "REJECTED"):
            if r["requested_by"] == ctx.uname and not ctx.system:
                raise ApiError("FORBIDDEN", "A refund cannot be decided by the person who requested it", 403)
            if decision == "APPROVED" and r["amount"] > cfg_cents(db, "refund.approval_threshold"):
                ctx.require("billing.refund.large")
        db.execute("UPDATE refunds SET status=?,decided_by=?,decided=? WHERE refund_id=?", (decision, ctx.uname, now_ts(), rid))
        audit(ctx, "REFUND", "refund", rid, decision, "%d cents" % r["amount"])
    return {"status": decision}


@api("billing.plan.get", "billing.view")
def billing_plan_get(ctx, p):
    pid = intval(p, "policy_id", "Policy")
    plan = one(ctx.db, "SELECT * FROM payment_plans WHERE policy_id=?", (pid,))
    return plan or {}


@api("billing.plan.create", "billing.plan")
def billing_plan_create(ctx, p):
    db = ctx.db
    pid = intval(p, "policy_id", "Policy")
    n = intval(p, "installments", "Installments", lo=2, hi=12)
    down = intval(p, "down_pct", "Down payment %", lo=10, hi=100)
    autopay = 1 if p.get("autopay") in (True, 1, "1", "true", "on") else 0
    with Tx(db):
        pol = one(db, "SELECT * FROM policies WHERE policy_id=?", (pid,))
        if not pol:
            raise ApiError("NOT_FOUND", "Policy not found", 404)
        if pol["status"] != "ACTIVE":
            raise ApiError("INVALID_STATE", "Payment plans apply to active policies only", 409)
        if one(db, "SELECT 1 AS x FROM payment_plans WHERE policy_id=?", (pid,)):
            raise ApiError("DUPLICATE", "This policy already has a payment plan", 409)
        inv = one(db, "SELECT * FROM invoices WHERE policy_id=? AND kind='PREMIUM' AND status='OPEN' AND paid=0", (pid,))
        if not inv:
            raise ApiError("INVALID_STATE", "There is no unpaid premium invoice to spread", 409)
        total = inv["amount"]
        downpay = round_c(Decimal(total) * down / 100)
        rest = total - downpay
        per = rest // (n - 1) if n > 1 else 0
        parts = [per] * (n - 1)
        parts[-1] += rest - per * (n - 1)   # remainder goes to the last installment so the sum is exact
        db.execute("UPDATE invoices SET amount=? WHERE invoice_id=?", (downpay, inv["invoice_id"]))
        due = parse_date(pol["effective"])
        for i, amt in enumerate(parts, 1):
            if amt <= 0:
                continue
            d = due + datetime.timedelta(days=30 * i)
            no = next_number(db, "INV", "invoices", "invoice_no")
            db.execute("INSERT INTO invoices(invoice_no,policy_id,kind,amount,due_date,status,created) VALUES(?,?,?,?,?,?,?)",
                       (no, pid, "INSTALLMENT", amt, d.isoformat(), "OPEN", now_ts()))
        db.execute("INSERT INTO payment_plans(policy_id,installments,down_pct,autopay,created) VALUES(?,?,?,?,?)", (pid, n, down, autopay, now_ts()))
        db.execute("INSERT INTO policy_history(policy_id,ts,username,action,detail,premium_delta) VALUES(?,?,?,?,?,0)",
                   (pid, now_ts(), ctx.uname, "PLAN", "%d installments, %d%% down" % (n, down)))
        audit(ctx, "PAYMENT_PLAN", "policy", pid, "OK", "%d installments" % n)
    return {"down_payment": money(downpay), "installment": money(per)}


@api("billing.commissions", "billing.view")
def billing_commissions(ctx, p):
    sql = ("SELECT a.agent_id,a.agent_code,a.name,cm.period,COUNT(*) AS policies,SUM(cm.premium_base) AS base,SUM(cm.amount) AS amount,"
           "MIN(cm.status) AS status FROM commissions cm JOIN agents a ON a.agent_id=cm.agent_id WHERE 1=1")
    args = []
    if opt(p, "period"):
        sql += " AND cm.period=?"
        args.append(p["period"])
    sql += " GROUP BY a.agent_id,cm.period ORDER BY cm.period DESC,a.name LIMIT ?"
    args.append(search_limit(ctx.db, p))
    out = rows(ctx.db.execute(sql, args))
    for r in out:
        r["base"], r["amount"] = money(r["base"]), money(r["amount"])
    return out


@api("billing.aging", "billing.view")
def billing_aging(ctx, p):
    """Receivables aging buckets, in cents then dollars."""
    t = today()
    buckets = {"current": 0, "1-30": 0, "31-60": 0, "61-90": 0, "90+": 0}
    for r in ctx.db.execute("SELECT amount-paid AS bal, due_date FROM invoices WHERE status='OPEN'"):
        days = (t - parse_date(r["due_date"])).days
        k = "current" if days <= 0 else "1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
        buckets[k] += r["bal"]
    return [{"bucket": k, "balance": money(v)} for k, v in buckets.items()]

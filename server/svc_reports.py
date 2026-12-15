"""Reports with CSV export, dashboard, and the CSV escaping rules."""
import csv
import io
from core import api, ApiError, audit, intval, opt, rows, one, today, money, parse_date

MAX_EXPORT = 5000


def csv_cell(v):
    """Escape a value for CSV.  Strings beginning with = + - @ or a tab/CR are prefixed with an apostrophe
    so spreadsheet applications do not evaluate them as formulas (CSV/formula injection)."""
    if v is None:
        return ""
    if isinstance(v, float):
        return "%.2f" % v
    s = str(v)
    if s[:1] in ("=", "+", "-", "@", "\t", "\r"):
        s = "'" + s
    return s


def to_csv(columns, data):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow(columns)
    for r in data:
        w.writerow([csv_cell(r.get(c)) for c in columns])
    return buf.getvalue()


REPORTS = {
    "policies_in_force": {
        "perm": "report.view",
        "title": "Policies in force",
        "sql": "SELECT po.policy_no,c.last_name||', '||c.first_name AS insured,pr.city,pr.state,po.effective,po.expiration,po.dwelling_limit,po.premium "
               "FROM policies po JOIN customers c ON c.customer_id=po.customer_id JOIN properties pr ON pr.property_id=po.property_id "
               "WHERE po.status='ACTIVE' ORDER BY po.policy_no",
        "cols": ["policy_no", "insured", "city", "state", "effective", "expiration", "dwelling_limit", "premium"],
        "money": ["premium"],
    },
    "claims_register": {
        "perm": "report.view",
        "title": "Claims register",
        "sql": "SELECT cl.claim_no,po.policy_no,cl.loss_date,cl.cause,cl.status,cl.reserve,cl.paid,cl.fraud_score,cl.siu "
               "FROM claims cl JOIN policies po ON po.policy_id=cl.policy_id ORDER BY cl.claim_no",
        "cols": ["claim_no", "policy_no", "loss_date", "cause", "status", "reserve", "paid", "fraud_score", "siu"],
        "money": ["reserve", "paid"],
    },
    "premium_register": {
        "perm": "report.view",
        "title": "Premium register (invoices)",
        "sql": "SELECT i.invoice_no,po.policy_no,i.kind,i.due_date,i.amount,i.paid,i.status FROM invoices i "
               "JOIN policies po ON po.policy_id=i.policy_id ORDER BY i.invoice_no",
        "cols": ["invoice_no", "policy_no", "kind", "due_date", "amount", "paid", "status"],
        "money": ["amount", "paid"],
    },
    "reinsurance_cessions": {
        "perm": "report.view",
        "title": "Reinsurance cessions",
        "sql": "SELECT t.name AS treaty,t.reinsurer,po.policy_no,c.premium_ceded FROM cessions c JOIN treaties t ON t.treaty_id=c.treaty_id "
               "JOIN policies po ON po.policy_id=c.policy_id ORDER BY t.name,po.policy_no",
        "cols": ["treaty", "reinsurer", "policy_no", "premium_ceded"],
        "money": ["premium_ceded"],
    },
    "agent_commissions": {
        "perm": "report.view",
        "title": "Agent commissions",
        "sql": "SELECT a.agent_code,a.name,cm.period,COUNT(*) AS policies,SUM(cm.premium_base) AS base,SUM(cm.amount) AS amount "
               "FROM commissions cm JOIN agents a ON a.agent_id=cm.agent_id GROUP BY a.agent_id,cm.period ORDER BY cm.period,a.name",
        "cols": ["agent_code", "name", "period", "policies", "base", "amount"],
        "money": ["base", "amount"],
    },
    "audit_extract": {
        "perm": "admin.audit",
        "title": "Audit log extract",
        "sql": "SELECT ts,username,action,entity,entity_id,outcome,detail FROM audit_log ORDER BY id DESC",
        "cols": ["ts", "username", "action", "entity", "entity_id", "outcome", "detail"],
        "money": [],
    },
}


def _run(db, key, p):
    spec = REPORTS[key]
    sql = spec["sql"]
    args = []
    if key == "policies_in_force" and opt(p, "state"):
        sql = sql.replace("WHERE po.status='ACTIVE'", "WHERE po.status='ACTIVE' AND pr.state=?")
        args.append(opt(p, "state").upper())
    if key == "claims_register" and opt(p, "status"):
        sql = sql.replace("FROM claims cl JOIN", "FROM claims cl JOIN").replace("ORDER BY cl.claim_no", "WHERE cl.status=? ORDER BY cl.claim_no")
        args.append(opt(p, "status"))
    if key == "premium_register" and opt(p, "status"):
        sql = sql.replace("ORDER BY i.invoice_no", "WHERE i.status=? ORDER BY i.invoice_no")
        args.append(opt(p, "status"))
    if key == "audit_extract":
        sql += " LIMIT %d" % MAX_EXPORT
    data = rows(db.execute(sql, args))
    for r in data:
        for c in spec["money"]:
            if r.get(c) is not None:
                r[c] = money(r[c])
    return data


@api("reports.run", "report.view")
def reports_run(ctx, p):
    key = opt(p, "report")
    if key not in REPORTS:
        raise ApiError("NOT_FOUND", "Unknown report", 404)
    spec = REPORTS[key]
    ctx.require(spec["perm"])
    data = _run(ctx.db, key, p)[:MAX_EXPORT]
    return {"title": spec["title"], "columns": spec["cols"], "rows": data, "count": len(data)}


@api("reports.csv", "report.view")
def reports_csv(ctx, p):
    key = opt(p, "report")
    if key not in REPORTS:
        raise ApiError("NOT_FOUND", "Unknown report", 404)
    spec = REPORTS[key]
    ctx.require(spec["perm"])
    data = _run(ctx.db, key, p)[:MAX_EXPORT]
    audit(ctx, "REPORT_EXPORT", "report", key, "OK", "%d rows" % len(data))
    return {"filename": key + ".csv", "csv": to_csv(spec["cols"], data), "count": len(data)}


@api("reports.list", "report.view")
def reports_list(ctx, p):
    return [{"key": k, "title": v["title"]} for k, v in REPORTS.items() if ctx.has(v["perm"])]


@api("dashboard.summary", "dashboard.view")
def dashboard(ctx, p):
    db = ctx.db
    t = today().isoformat()
    kpi = {
        "active_policies": one(db, "SELECT COUNT(*) AS n FROM policies WHERE status='ACTIVE'")["n"],
        "premium_in_force": money(one(db, "SELECT COALESCE(SUM(premium),0) AS s FROM policies WHERE status='ACTIVE'")["s"]),
        "open_claims": one(db, "SELECT COUNT(*) AS n FROM claims WHERE status IN ('OPEN','INVESTIGATING','REOPENED','APPROVED')")["n"],
        "total_reserves": money(one(db, "SELECT COALESCE(SUM(reserve),0) AS s FROM claims WHERE status<>'CLOSED'")["s"]),
        "overdue_invoices": one(db, "SELECT COUNT(*) AS n FROM invoices WHERE status='OPEN' AND due_date<?", (t,))["n"],
        "pending_referrals": one(db, "SELECT COUNT(*) AS n FROM referrals WHERE status='PENDING'")["n"],
        "siu_open": one(db, "SELECT COUNT(*) AS n FROM claims WHERE siu=1 AND status NOT IN ('CLOSED','DENIED')")["n"],
        "customers": one(db, "SELECT COUNT(*) AS n FROM customers")["n"],
    }
    kpi["policies_expiring_60"] = one(db, "SELECT COUNT(*) AS n FROM policies WHERE status='ACTIVE' AND expiration BETWEEN ? AND date(?,'+60 day')", (t, t))["n"]
    jobs = rows(db.execute("SELECT job,started,status,affected,message FROM job_runs j WHERE started=(SELECT MAX(started) FROM job_runs WHERE job=j.job) ORDER BY job"))
    return {"kpi": kpi, "jobs": jobs}

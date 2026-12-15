"""Browser acceptance test (Playwright + headless Chromium).  Starts its own server on a temp database, loopback only.
Usage: python tests/ui/run_ui.py [--shots DIR]     Exits non-zero if any check fails."""
import os
import sys
import shutil
import socket
import subprocess
import tempfile
import time
import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PASSWORD = "Ui-Test-Pass-2012!x"
RESULTS = []
SHOTS = None
if "--shots" in sys.argv:
    SHOTS = sys.argv[sys.argv.index("--shots") + 1]
    os.makedirs(SHOTS, exist_ok=True)


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ((" - " + str(detail)) if (detail and not cond) else ""))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start_server(tmp, port):
    env = dict(os.environ, PI_DB=os.path.join(tmp, "ui.db"), PI_DOCS=os.path.join(tmp, "docs"), PI_PORT=str(port), PI_DEMO_PASSWORD=PASSWORD,
               PI_CONFIG=os.path.join(tmp, "none.ini"))
    subprocess.check_call([sys.executable, os.path.join(ROOT, "server", "seed.py")], env=env, stdout=subprocess.DEVNULL)
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return p, env
        except OSError:
            time.sleep(0.2)
    p.kill()
    raise SystemExit("server did not start")


def shot(page, name):
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, name + ".png"))


def login(page, base, user, pw=PASSWORD):
    page.goto(base + "/")
    page.fill("#loginUser", user)
    page.fill("#loginPass", pw)
    page.click("#loginBtn")


def open_screen(page, label):
    page.click("#menu li[data-screen]:text-is('%s')" % label)
    page.wait_for_timeout(350)


def main():
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix="propins-ui-")
    port = free_port()
    base = "http://127.0.0.1:%d" % port
    srv, env = start_server(tmp, port)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            ctx = br.new_context(viewport={"width": 1280, "height": 860}, accept_downloads=True)
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text and "403" not in m.text and "409" not in m.text and "400" not in m.text and "Failed to load resource" not in m.text else None)
            page.on("dialog", lambda d: d.accept())

            # 1. login failure then success
            login(page, base, "admin", "wrong-password-1")
            page.wait_for_timeout(500)
            check("bad password shows an error", "invalid" in page.inner_text("#loginMsg").lower() or "incorrect" in page.inner_text("#loginMsg").lower() or page.inner_text("#loginMsg").strip() != "", page.inner_text("#loginMsg"))
            shot(page, "01-login-error")
            login(page, base, "admin")
            page.wait_for_selector("#menu li", timeout=8000)
            check("admin sees the menu after sign-in", page.locator("#menu li").count() >= 15, page.locator("#menu li").count())
            page.wait_for_selector(".kpi", timeout=8000)
            check("dashboard KPIs render", page.locator(".kpi").count() >= 6)
            shot(page, "02-dashboard")

            # 2. every menu screen renders without script errors
            labels = [t.strip() for t in page.locator("#menu li").all_inner_texts()]
            for lab in [l for l in labels if page.locator("#menu li[data-screen]:text-is('%s')" % l).count()]:
                open_screen(page, lab)
                body = page.inner_text("#screen")
                check("screen '%s' renders" % lab, len(body.strip()) > 10 and "Unexpected" not in body, body[:80])
            check("no JavaScript errors across all screens", not errors, errors[:3])

            # 3. customers search + open + policy view
            open_screen(page, "Customers")
            page.fill("input[name=last_name]", "a")
            page.click(".search-form button[type=submit]")
            page.wait_for_selector("table.grid tbody tr")
            check("customer search returns rows", page.locator("table.grid tbody tr").count() > 0)
            shot(page, "03-customers")
            page.locator("table.grid tbody tr").first.click()
            page.wait_for_selector(".ui-tabs", timeout=5000)
            check("customer opens with tabs", page.locator(".ui-tabs-nav li").count() >= 3)

            # 4. policy search, open a policy
            open_screen(page, "Policies")
            page.wait_for_selector("table.grid tbody tr")
            page.locator("table.grid tbody tr").first.click()
            page.wait_for_selector("#screen .toolbar button", timeout=5000)
            check("policy view shows action buttons", page.locator("#screen .toolbar button").count() >= 1)
            shot(page, "04-policy")

            # 5. claim: create from an active policy, then pay it
            open_screen(page, "Policies")
            page.select_option("select[name=status]", "ACTIVE")
            page.click(".search-form button[type=submit]")
            page.wait_for_timeout(500)
            page.locator("table.grid tbody tr").first.click()
            page.wait_for_selector("button:has-text('Report a claim')", timeout=5000)
            page.click("button:has-text('Report a claim')")
            page.wait_for_selector(".ui-dialog")
            page.fill(".ui-dialog input[name=loss_date]", datetime.date.today().isoformat())
            page.keyboard.press("Escape")
            page.select_option(".ui-dialog select[name=cause]", "LIGHTNING")
            page.fill(".ui-dialog textarea[name=description]", "UI acceptance claim")
            page.fill(".ui-dialog input[name=initial_reserve]", "2000.00")
            page.click(".ui-dialog-buttonset button:has-text('Save')")
            page.wait_for_timeout(1200)
            body = page.inner_text("#screen")
            claim_ok = "CLM-" in body
            if not claim_ok:
                msg = page.locator(".ui-dialog .formerr").all_inner_texts()
                check("claim created from the UI", False, msg)
                if msg and ("already" in msg[0] or "outside" in msg[0]):
                    check("claim rules surface as readable messages", True)
                page.click(".ui-dialog-buttonset button:has-text('Cancel')")
            else:
                check("claim created from the UI", True)
                shot(page, "05-claim")
                page.click("button:has-text('Set APPROVED')")
                page.fill(".ui-dialog textarea[name=note]", "Covered under policy")
                page.click(".ui-dialog-buttonset button:has-text('Save')")
                page.wait_for_timeout(1000)
                check("claim approved", "APPROVED" in page.inner_text("#screen"))
                page.click("button:has-text('Make payment')")
                page.fill(".ui-dialog input[name=payee]", "Insured")
                page.select_option(".ui-dialog select[name=pay_type]", "INDEMNITY")
                page.fill(".ui-dialog input[name=amount]", "0")
                page.click(".ui-dialog-buttonset button:has-text('Issue payment')")
                page.wait_for_timeout(700)
                check("zero payment is blocked in the form", page.locator(".ui-dialog .err:not(:empty)").count() >= 1 or page.locator(".ui-dialog .formerr").count() >= 1)
                page.fill(".ui-dialog input[name=amount]", "750.00")
                page.click(".ui-dialog-buttonset button:has-text('Issue payment')")
                page.wait_for_timeout(1000)
                page.click("#screen .ui-tabs-nav a:has-text('Payments')")
                page.wait_for_timeout(400)
                check("payment appears on the claim", "750" in page.inner_text("#screen"))
                shot(page, "06-claim-paid")

            # 6. report + CSV download
            open_screen(page, "Reports")
            page.wait_for_selector("table.grid tbody tr", timeout=5000)
            check("report grid renders", page.locator("table.grid tbody tr").count() > 0)
            with page.expect_download(timeout=8000) as dl:
                page.click("#csvBtn")
            path = dl.value.path()
            text = open(path, encoding="utf-8").read()
            check("CSV downloads with a header row", text.splitlines()[0].count(",") >= 3, text[:60])
            shot(page, "07-reports")

            # 7. batch job from the UI
            open_screen(page, "Batch jobs")
            page.wait_for_selector("button.runjob", timeout=5000)
            page.locator("button.runjob").first.click()
            page.wait_for_timeout(1200)
            check("batch run reports a status", page.locator("#statusBar").inner_text().strip() != "")

            # 8. audit log shows the activity
            open_screen(page, "Audit log")
            page.wait_for_selector("table.grid tbody tr")
            check("audit log lists entries", page.locator("table.grid tbody tr").count() > 5)

            # 9. sign out, then least-privilege user
            page.click("#btnLogout")
            page.wait_for_selector("#loginView", state="visible")
            check("sign out returns to the login screen", page.is_visible("#loginForm"))
            login(page, base, "billing1")
            page.wait_for_selector("#menu li")
            labels2 = [t.strip() for t in page.locator("#menu li").all_inner_texts()]
            check("billing clerk has no Users / Audit log menu", "Users" not in labels2 and "Audit log" not in labels2, labels2)
            check("billing clerk can see Invoices", "Invoices" in labels2)
            # direct navigation to a forbidden screen is refused by the UI and by the server
            page.evaluate("PI.app.open('users')")
            page.wait_for_timeout(500)
            check("forbidden screen is not shown", "New user" not in page.inner_text("#screen"))
            status = page.evaluate("""function(){ var s=0; $.ajax({url:'api/admin.users.list',type:'POST',contentType:'application/json',data:'{}',async:false,
                beforeSend:function(x){x.setRequestHeader('X-Session',PI.state.token);},complete:function(x){s=x.status;}}); return s; }()""")
            check("server returns 403 for the same call made directly", status == 403, status)
            shot(page, "08-billing-user")
            page.click("#btnLogout")

            # 10. restart persistence: kill the server, start it again, data and login survive
            page.goto(base + "/")
            page.wait_for_selector("#loginUser")
            srv.terminate()
            srv.wait(timeout=10)
            page.fill("#loginUser", "agent1")
            page.fill("#loginPass", PASSWORD)
            page.click("#loginBtn")
            page.wait_for_timeout(1000)
            check("server-down error is readable (no stack trace)", "Traceback" not in page.inner_text("body") and page.inner_text("#loginMsg").strip() != "", page.inner_text("#loginMsg"))
            shot(page, "09-server-down")
            srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "server", "app.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(50):
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                    break
                except OSError:
                    time.sleep(0.2)
            login(page, base, "agent1")
            page.wait_for_selector("#menu li", timeout=8000)
            open_screen(page, "Claims")
            page.fill("input[name=claim_no]", "CLM-")
            page.click(".search-form button[type=submit]")
            page.wait_for_selector("table.grid tbody tr")
            check("data and password hash persist across a server restart", page.locator("table.grid tbody tr").count() > 0)
            br.close()
    finally:
        if srv.poll() is None:
            srv.terminate()
        shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in RESULTS if not r[1]]
    print("\n%d checks, %d passed, %d failed" % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

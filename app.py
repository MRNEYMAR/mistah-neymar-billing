import os
﻿import random
import string
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
import db
import mikrotik_service
import mpesa_service

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "mistah-neymar-billing-dev-secret-change-me")

db.init_db()

def generate_code(prefix="", length=6):
    chars = string.ascii_uppercase + string.digits
    body = "".join(random.choices(chars, k=length))
    return f"{prefix}{body}" if prefix else body

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "owner_id" not in session:
            return redirect(url_for("login"))
        conn = db.get_db()
        owner = conn.execute(
            "SELECT id, name, license_active FROM owners WHERE id = ?",
            (session["owner_id"],)
        ).fetchone()
        conn.close()
        if not owner:
            session.clear()
            return redirect(url_for("login"))
        if owner["license_active"] != 1:
            session.clear()
            flash("Your account license is suspended. Contact the administrator.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        conn = db.get_db()
        owner = conn.execute("SELECT * FROM owners WHERE email = ?", (email,)).fetchone()
        conn.close()
        if owner and check_password_hash(owner["password_hash"], password):
            if owner["license_active"] != 1:
                flash("Your license is inactive. Contact support.", "error")
                return redirect(url_for("login"))
            session["owner_id"] = owner["id"]
            session["owner_name"] = owner["name"]
            return redirect(url_for("index"))
        flash("Invalid email or password.", "error")
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
            return redirect(url_for("register"))
        conn = db.get_db()
        existing = conn.execute("SELECT id FROM owners WHERE email = ?", (email,)).fetchone()
        if existing:
            conn.close()
            flash("An account with that email already exists.", "error")
            return redirect(url_for("register"))
        cur = conn.execute(
            "INSERT INTO owners (name, email, password_hash, license_active) VALUES (?, ?, ?, 1)",
            (name, email, generate_password_hash(password))
        )
        conn.commit()
        session["owner_id"] = cur.lastrowid
        session["owner_name"] = name
        conn.close()
        flash("Account created! Welcome to Mistah Neymar Billing.", "success")
        return redirect(url_for("index"))
    return render_template("register.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("login"))

@app.route("/")
@login_required
def index():
    owner_id = session["owner_id"]
    conn = db.get_db()
    routers = conn.execute(
        "SELECT * FROM routers WHERE owner_id = ? ORDER BY id DESC", (owner_id,)
    ).fetchall()
    plans = conn.execute(
        "SELECT * FROM plans WHERE owner_id = ? ORDER BY id DESC", (owner_id,)
    ).fetchall()
    accounts = conn.execute("""
        SELECT a.*, r.name AS router_name, p.name AS plan_name, p.price, p.speed_limit, p.duration_label
        FROM accounts a
        JOIN routers r ON a.router_id = r.id
        JOIN plans p ON a.plan_id = p.id
        WHERE r.owner_id = ?
        ORDER BY a.id DESC LIMIT 100
    """, (owner_id,)).fetchall()
    total_revenue = conn.execute("""
        SELECT COALESCE(SUM(p.price), 0) AS total
        FROM accounts a
        JOIN routers r ON a.router_id = r.id
        JOIN plans p ON a.plan_id = p.id
        WHERE r.owner_id = ?
    """, (owner_id,)).fetchone()["total"]
    payments = conn.execute("""
        SELECT pay.*, r.name AS router_name, pl.name AS plan_name
        FROM payments pay
        JOIN routers r ON pay.router_id = r.id
        JOIN plans pl ON pay.plan_id = pl.id
        WHERE pay.owner_id = ?
        ORDER BY pay.id DESC LIMIT 30
    """, (owner_id,)).fetchall()
    conn.close()
    return render_template(
        "index.html",
        owner_name=session.get("owner_name", "Owner"),
        routers=routers,
        plans=plans,
        accounts=accounts,
        total_revenue=total_revenue,
        payments=payments
    )

@app.route("/routers/add", methods=["POST"])
@login_required
def add_router():
    owner_id = session["owner_id"]
    name = request.form["name"].strip()
    host = request.form["host"].strip()
    api_port = int(request.form.get("api_port", 8728))
    username = request.form["username"].strip()
    password = request.form["password"]

    conn = db.get_db()
    conn.execute(
        "INSERT INTO routers (owner_id, name, host, api_port, username, password) VALUES (?, ?, ?, ?, ?, ?)",
        (owner_id, name, host, api_port, username, password)
    )
    conn.commit()
    conn.close()
    flash(f"Router '{name}' added.", "success")
    return redirect(url_for("index"))

@app.route("/routers/test/<int:router_id>", methods=["POST"])
@login_required
def test_router_route(router_id):
    owner_id = session["owner_id"]
    conn = db.get_db()
    r = conn.execute(
        "SELECT * FROM routers WHERE id = ? AND owner_id = ?", (router_id, owner_id)
    ).fetchone()
    conn.close()
    if not r:
        flash("Router not found.", "error")
        return redirect(url_for("index"))
    try:
        info = mikrotik_service.test_router(r["host"], r["username"], r["password"], r["api_port"])
        flash(
            f"Connected to {info['name']} ({info['board']}, RouterOS {info['version']}) | CPU: {info['cpu_load']}% | Uptime: {info['uptime']}",
            "success"
        )
    except Exception as e:
        flash(f"Connection failed for {r['name']}: {e}", "error")
    return redirect(url_for("index"))

@app.route("/plans/add", methods=["POST"])
@login_required
def add_plan():
    owner_id = session["owner_id"]
    name = request.form["name"].strip()
    service_type = request.form["service_type"]
    speed_limit = request.form["speed_limit"].strip()
    duration_label = request.form["duration_label"].strip()
    price = float(request.form["price"])
    mikrotik_profile = request.form["mikrotik_profile"].strip() or "default"

    conn = db.get_db()
    conn.execute(
        """INSERT INTO plans (owner_id, name, service_type, speed_limit, duration_label, price, mikrotik_profile)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (owner_id, name, service_type, speed_limit, duration_label, price, mikrotik_profile)
    )
    conn.commit()
    conn.close()
    flash(f"Plan '{name}' created.", "success")
    return redirect(url_for("index"))

@app.route("/accounts/add", methods=["POST"])
@login_required
def add_account():
    owner_id = session["owner_id"]
    router_id = int(request.form["router_id"])
    plan_id = int(request.form["plan_id"])
    username = request.form["username"].strip()
    password = request.form["password"].strip()
    push_now = request.form.get("push_now") == "on"

    conn = db.get_db()
    router = conn.execute(
        "SELECT * FROM routers WHERE id = ? AND owner_id = ?", (router_id, owner_id)
    ).fetchone()
    plan = conn.execute(
        "SELECT * FROM plans WHERE id = ? AND owner_id = ?", (plan_id, owner_id)
    ).fetchone()

    if not router or not plan:
        conn.close()
        flash("Invalid router or plan selected.", "error")
        return redirect(url_for("index"))

    conn.execute(
        """INSERT INTO accounts (owner_id, router_id, plan_id, username, password, service_type)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (owner_id, router_id, plan_id, username, password, plan["service_type"])
    )
    conn.commit()
    conn.close()

    if push_now:
        try:
            if plan["service_type"] == "hotspot":
                mikrotik_service.create_hotspot_user(
                    router, username, password,
                    profile=plan["mikrotik_profile"],
                    limit_uptime=plan["duration_label"]
                )
            else:
                mikrotik_service.create_pppoe_user(
                    router, username, password,
                    profile=plan["mikrotik_profile"]
                )
            flash(f"Created & pushed {plan['service_type'].upper()} user '{username}' to {router['name']}.", "success")
        except Exception as e:
            flash(f"Saved '{username}' locally, but MikroTik push failed: {e}", "error")
    else:
        flash(f"Saved {plan['service_type'].upper()} user '{username}' locally.", "success")

    return redirect(url_for("index"))

@app.route("/vouchers/generate", methods=["POST"])
@login_required
def generate_vouchers():
    owner_id = session["owner_id"]
    router_id = int(request.form["router_id"])
    plan_id = int(request.form["plan_id"])
    quantity = max(1, min(100, int(request.form.get("quantity", 10))))
    prefix = request.form.get("prefix", "MN-").strip()
    push_now = request.form.get("push_now") == "on"

    conn = db.get_db()
    router = conn.execute(
        "SELECT * FROM routers WHERE id = ? AND owner_id = ?", (router_id, owner_id)
    ).fetchone()
    plan = conn.execute(
        "SELECT * FROM plans WHERE id = ? AND owner_id = ?", (plan_id, owner_id)
    ).fetchone()

    if not router or not plan:
        conn.close()
        flash("Select a valid router and plan.", "error")
        return redirect(url_for("index"))

    created_ids = []
    pushed = 0
    failed = 0
    for _ in range(quantity):
        code = generate_code(prefix=prefix, length=6)
        cur = conn.execute(
            """INSERT INTO accounts (owner_id, router_id, plan_id, username, password, service_type)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (owner_id, router_id, plan_id, code, code, "hotspot")
        )
        created_ids.append(cur.lastrowid)
        if push_now:
            try:
                mikrotik_service.create_hotspot_user(
                    router, code, code,
                    profile=plan["mikrotik_profile"],
                    limit_uptime=plan["duration_label"]
                )
                pushed += 1
            except Exception:
                failed += 1

    conn.commit()
    conn.close()

    if push_now:
        flash(f"Generated {quantity} vouchers ({pushed} pushed to {router['name']}, {failed} failed).", "success")
    else:
        flash(f"Generated {quantity} vouchers locally.", "success")

    return redirect(url_for("print_vouchers", ids=",".join(map(str, created_ids))))

@app.route("/vouchers/print")
@login_required
def print_vouchers():
    owner_id = session["owner_id"]
    ids_param = request.args.get("ids", "")
    id_list = [int(x) for x in ids_param.split(",") if x.strip().isdigit()]
    conn = db.get_db()
    if id_list:
        placeholders = ",".join("?" for _ in id_list)
        vouchers = conn.execute(f"""
            SELECT a.*, r.name AS router_name, p.name AS plan_name, p.price, p.speed_limit, p.duration_label
            FROM accounts a
            JOIN routers r ON a.router_id = r.id
            JOIN plans p ON a.plan_id = p.id
            WHERE r.owner_id = ? AND a.id IN ({placeholders})
            ORDER BY a.id DESC
        """, [owner_id] + id_list).fetchall()
    else:
        vouchers = conn.execute("""
            SELECT a.*, r.name AS router_name, p.name AS plan_name, p.price, p.speed_limit, p.duration_label
            FROM accounts a
            JOIN routers r ON a.router_id = r.id
            JOIN plans p ON a.plan_id = p.id
            WHERE r.owner_id = ? AND a.service_type = 'hotspot'
            ORDER BY a.id DESC LIMIT 30
        """, (owner_id,)).fetchall()
    conn.close()
    return render_template("print_vouchers.html", vouchers=vouchers)

@app.route("/accounts/disconnect/<int:account_id>", methods=["POST"])
@login_required
def disconnect_account(account_id):
    owner_id = session["owner_id"]
    conn = db.get_db()
    row = conn.execute("""
        SELECT a.*, r.host, r.username AS r_user, r.password AS r_pass, r.api_port
        FROM accounts a
        JOIN routers r ON a.router_id = r.id
        WHERE a.id = ? AND r.owner_id = ?
    """, (account_id, owner_id)).fetchone()
    conn.close()
    if not row:
        flash("Account not found.", "error")
        return redirect(url_for("index"))
    router_row = {"host": row["host"], "username": row["r_user"], "password": row["r_pass"], "api_port": row["api_port"]}
    try:
        count = mikrotik_service.disconnect_user(router_row, row["username"], row["service_type"])
        flash(f"Disconnected {count} active session(s) for '{row['username']}'.", "success")
    except Exception as e:
        flash(f"Disconnect failed: {e}", "error")
    return redirect(url_for("index"))

@app.route("/accounts/delete/<int:account_id>", methods=["POST"])
@login_required
def delete_account(account_id):
    owner_id = session["owner_id"]
    conn = db.get_db()
    row = conn.execute("""
        SELECT a.*, r.host, r.username AS r_user, r.password AS r_pass, r.api_port
        FROM accounts a
        JOIN routers r ON a.router_id = r.id
        WHERE a.id = ? AND r.owner_id = ?
    """, (account_id, owner_id)).fetchone()
    if not row:
        conn.close()
        flash("Account not found.", "error")
        return redirect(url_for("index"))

    router_row = {"host": row["host"], "username": row["r_user"], "password": row["r_pass"], "api_port": row["api_port"]}
    try:
        mikrotik_service.delete_router_user(router_row, row["username"], row["service_type"])
    except Exception:
        pass

    conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
    conn.commit()
    conn.close()
    flash(f"Deleted '{row['username']}'.", "success")
    return redirect(url_for("index"))


@app.route("/payments/stk", methods=["POST"])
@login_required
def start_stk_payment():
    owner_id = session["owner_id"]
    router_id = int(request.form["router_id"])
    plan_id = int(request.form["plan_id"])
    phone = request.form["phone"].strip()

    conn = db.get_db()
    router = conn.execute(
        "SELECT * FROM routers WHERE id = ? AND owner_id = ?", (router_id, owner_id)
    ).fetchone()
    plan = conn.execute(
        "SELECT * FROM plans WHERE id = ? AND owner_id = ?", (plan_id, owner_id)
    ).fetchone()
    if not router or not plan:
        conn.close()
        flash("Select a valid router and plan.", "error")
        return redirect(url_for("index"))

    account_ref = generate_code(prefix="MN", length=6)
    amount = int(round(float(plan["price"])))

    try:
        res = mpesa_service.initiate_stk_push(
            phone=phone,
            amount=amount,
            account_ref=account_ref,
            description=plan["name"]
        )
        resp_code = str(res.get("ResponseCode", ""))
        checkout_id = res.get("CheckoutRequestID")
        merchant_id = res.get("MerchantRequestID")
        status = "pending" if resp_code == "0" else "failed"

        conn.execute(
            """INSERT INTO payments
               (owner_id, router_id, plan_id, phone, amount, account_ref, checkout_request_id, merchant_request_id, result_code, result_desc, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (owner_id, router_id, plan_id, phone, amount, account_ref, checkout_id, merchant_id, resp_code, res.get("ResponseDescription", ""), status)
        )
        conn.commit()
        if resp_code == "0":
            flash(f"STK Push sent to {phone} for KES {amount}. Ref: {account_ref}", "success")
        else:
            flash(f"STK Push rejected: {res.get('ResponseDescription', res)}", "error")
    except Exception as e:
        flash(f"STK Push error: {e}", "error")
    finally:
        conn.close()
    return redirect(url_for("index"))

@app.route("/api/payments/callback", methods=["POST"])
def mpesa_callback():
    data = request.get_json(silent=True) or {}
    stk = data.get("Body", {}).get("stkCallback", {})
    checkout_id = stk.get("CheckoutRequestID")
    result_code = str(stk.get("ResultCode", ""))
    result_desc = stk.get("ResultDesc", "")

    if not checkout_id:
        return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"}), 200

    receipt = None
    items = stk.get("CallbackMetadata", {}).get("Item", [])
    for item in items:
        if item.get("Name") == "MpesaReceiptNumber":
            receipt = str(item.get("Value"))

    conn = db.get_db()
    new_status = "paid" if result_code == "0" else "failed"
    cur = conn.execute(
        """UPDATE payments
           SET status = ?, result_code = ?, result_desc = ?, mpesa_receipt = ?, updated_at = CURRENT_TIMESTAMP
           WHERE checkout_request_id = ? AND status = 'pending'""",
        (new_status, result_code, result_desc, receipt, checkout_id)
    )

    if new_status == "paid" and cur.rowcount == 1:
        pay = conn.execute("SELECT * FROM payments WHERE checkout_request_id = ?", (checkout_id,)).fetchone()
        router = conn.execute("SELECT * FROM routers WHERE id = ?", (pay["router_id"],)).fetchone()
        plan = conn.execute("SELECT * FROM plans WHERE id = ?", (pay["plan_id"],)).fetchone()
        if router and plan:
            username = pay["account_ref"]
            acc_cur = conn.execute(
                """INSERT INTO accounts (owner_id, router_id, plan_id, username, password, service_type)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (pay["owner_id"], pay["router_id"], pay["plan_id"], username, username, plan["service_type"])
            )
            conn.execute("UPDATE payments SET account_id = ? WHERE id = ?", (acc_cur.lastrowid, pay["id"]))
            try:
                if plan["service_type"] == "hotspot":
                    mikrotik_service.create_hotspot_user(
                        router, username, username,
                        profile=plan["mikrotik_profile"],
                        limit_uptime=plan["duration_label"]
                    )
                else:
                    mikrotik_service.create_pppoe_user(
                        router, username, username,
                        profile=plan["mikrotik_profile"]
                    )
            except Exception:
                pass

    conn.commit()
    conn.close()
    return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"}), 200


@app.route("/api/portal/stk", methods=["POST"])
def portal_stk():
    data = request.get_json(silent=True) or {}
    phone = str(data.get("phone", "")).strip()
    plan_id = int(data.get("plan_id", 0))
    router_id = int(data.get("router_id", 1))

    if not phone or not plan_id:
        return jsonify({"ok": False, "error": "Phone and plan are required."}), 400

    conn = db.get_db()
    router = conn.execute("SELECT * FROM routers WHERE id = ?", (router_id,)).fetchone()
    plan = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    if not router or not plan:
        conn.close()
        return jsonify({"ok": False, "error": "Selected package is not available."}), 404

    account_ref = generate_code(prefix="MN", length=6)
    amount = int(round(float(plan["price"])))
    try:
        res = mpesa_service.initiate_stk_push(
            phone=phone, amount=amount, account_ref=account_ref, description=plan["name"]
        )
        resp_code = str(res.get("ResponseCode", ""))
        status = "pending" if resp_code == "0" else "failed"
        conn.execute(
            """INSERT INTO payments
               (owner_id, router_id, plan_id, phone, amount, account_ref, checkout_request_id, merchant_request_id, result_code, result_desc, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (router["owner_id"], router_id, plan_id, phone, amount, account_ref,
             res.get("CheckoutRequestID"), res.get("MerchantRequestID"),
             resp_code, res.get("ResponseDescription", ""), status)
        )
        conn.commit()
        if resp_code == "0":
            return jsonify({"ok": True, "account_ref": account_ref})
        return jsonify({"ok": False, "error": res.get("ResponseDescription", "STK rejected")}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        conn.close()


SUPER_ADMIN_EMAIL = "admin@mistahneymarbilling.local"

def super_admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "owner_id" not in session:
            return redirect(url_for("login"))
        conn = db.get_db()
        owner = conn.execute(
            "SELECT email, license_active FROM owners WHERE id = ?",
            (session["owner_id"],)
        ).fetchone()
        conn.close()
        if not owner or owner["license_active"] != 1 or owner["email"] != SUPER_ADMIN_EMAIL:
            flash("Super Admin access required.", "error")
            return redirect(url_for("index"))
        return f(*args, **kwargs)
    return decorated

@app.route("/admin")
@super_admin_required
def admin_panel():
    conn = db.get_db()
    owners = conn.execute("""
        SELECT o.id, o.name, o.email, o.license_active, o.created_at,
               (SELECT COUNT(*) FROM routers r WHERE r.owner_id = o.id) AS router_count,
               (SELECT COUNT(*) FROM accounts a WHERE a.owner_id = o.id) AS account_count,
               (SELECT COALESCE(SUM(p.price), 0)
                  FROM accounts a
                  JOIN plans p ON a.plan_id = p.id
                  WHERE a.owner_id = o.id) AS sales_total
        FROM owners o
        ORDER BY o.id ASC
    """).fetchall()
    stats = {
        "total_owners": len(owners),
        "active_owners": sum(1 for o in owners if o["license_active"] == 1),
        "total_routers": sum(o["router_count"] for o in owners),
        "total_sales": sum(o["sales_total"] for o in owners),
    }
    conn.close()
    return render_template("admin.html", owners=owners, stats=stats)

@app.route("/admin/owners/<int:target_id>/toggle", methods=["POST"])
@super_admin_required
def toggle_owner_license(target_id):
    conn = db.get_db()
    owner = conn.execute("SELECT id, name, email, license_active FROM owners WHERE id = ?", (target_id,)).fetchone()
    if not owner:
        conn.close()
        flash("Tenant not found.", "error")
        return redirect(url_for("admin_panel"))
    if owner["email"] == SUPER_ADMIN_EMAIL:
        conn.close()
        flash("Cannot suspend the Super Admin account.", "error")
        return redirect(url_for("admin_panel"))

    new_state = 0 if owner["license_active"] == 1 else 1
    conn.execute("UPDATE owners SET license_active = ? WHERE id = ?", (new_state, target_id))
    conn.commit()
    conn.close()
    label = "activated" if new_state == 1 else "suspended"
    flash(f"License for '{owner['name']}' {label}.", "success")
    return redirect(url_for("admin_panel"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)

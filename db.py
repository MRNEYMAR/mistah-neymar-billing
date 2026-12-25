import sqlite3
from werkzeug.security import generate_password_hash

DB_NAME = "mikrobill.db"

def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS owners (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        license_active INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS routers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        host TEXT NOT NULL,
        api_port INTEGER DEFAULT 8728,
        username TEXT NOT NULL,
        password TEXT NOT NULL,
        router_type TEXT DEFAULT 'RouterOS',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        service_type TEXT CHECK(service_type IN ('hotspot', 'pppoe')) NOT NULL,
        speed_limit TEXT NOT NULL,
        duration_label TEXT NOT NULL,
        price REAL NOT NULL,
        mikrotik_profile TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER DEFAULT 1,
        router_id INTEGER NOT NULL,
        plan_id INTEGER NOT NULL,
        username TEXT NOT NULL,
        password TEXT NOT NULL,
        service_type TEXT NOT NULL,
        status TEXT DEFAULT 'active',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(router_id) REFERENCES routers(id),
        FOREIGN KEY(plan_id) REFERENCES plans(id)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER NOT NULL,
        router_id INTEGER NOT NULL,
        plan_id INTEGER NOT NULL,
        account_id INTEGER,
        phone TEXT NOT NULL,
        amount INTEGER NOT NULL,
        account_ref TEXT NOT NULL,
        checkout_request_id TEXT UNIQUE,
        merchant_request_id TEXT,
        mpesa_receipt TEXT,
        result_code TEXT,
        result_desc TEXT,
        status TEXT DEFAULT 'pending',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(router_id) REFERENCES routers(id),
        FOREIGN KEY(plan_id) REFERENCES plans(id)
    )
    """)

    cols = [r[1] for r in cur.execute("PRAGMA table_info(accounts)").fetchall()]
    if "owner_id" not in cols:
        cur.execute("ALTER TABLE accounts ADD COLUMN owner_id INTEGER DEFAULT 1")

    admin_row = cur.execute(
        "SELECT id, password_hash FROM owners WHERE email = ?",
        ("admin@mistahneymarbilling.local",)
    ).fetchone()

    if not admin_row:
        cur.execute(
            "INSERT INTO owners (name, email, password_hash, license_active) VALUES (?, ?, ?, 1)",
            ("Super Admin", "admin@mistahneymarbilling.local", generate_password_hash("Admin1234!"))
        )
    elif admin_row["password_hash"] == "change-me-later":
        cur.execute(
            "UPDATE owners SET password_hash = ? WHERE id = ?",
            (generate_password_hash("Admin1234!"), admin_row["id"])
        )

    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
    print("Database upgraded with payments table.")

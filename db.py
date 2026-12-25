import os
import sqlite3
from werkzeug.security import generate_password_hash

DB_NAME = "mikrobill.db"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

def is_postgres():
    return DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")

def _pg_url():
    if DATABASE_URL.startswith("postgres://"):
        return DATABASE_URL.replace("postgres://", "postgresql://", 1)
    return DATABASE_URL

class _PgCursorWrapper:
    def __init__(self, cur):
        self._cur = cur
        self.lastrowid = None

    @property
    def rowcount(self):
        return self._cur.rowcount

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

class _PgConnWrapper:
    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        import psycopg2.extras
        pg_sql = sql.replace("?", "%s")
        is_insert = pg_sql.lstrip().upper().startswith("INSERT ")
        cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        if is_insert and "RETURNING " not in pg_sql.upper():
            cur.execute(pg_sql + " RETURNING id", params)
            row = cur.fetchone()
            wrap = _PgCursorWrapper(cur)
            wrap.lastrowid = row["id"] if row else None
            return wrap
        cur.execute(pg_sql, params)
        return _PgCursorWrapper(cur)

    def cursor(self):
        import psycopg2.extras
        return self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()

def get_db():
    if is_postgres():
        import psycopg2
        conn = psycopg2.connect(_pg_url())
        return _PgConnWrapper(conn)
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    if is_postgres():
        id_col = "SERIAL PRIMARY KEY"
        price_col = "DOUBLE PRECISION"
    else:
        id_col = "INTEGER PRIMARY KEY AUTOINCREMENT"
        price_col = "REAL"

    conn.execute(f"""
    CREATE TABLE IF NOT EXISTS owners (
        id {id_col},
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        license_active INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    conn.execute(f"""
    CREATE TABLE IF NOT EXISTS routers (
        id {id_col},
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

    conn.execute(f"""
    CREATE TABLE IF NOT EXISTS plans (
        id {id_col},
        owner_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        service_type TEXT CHECK(service_type IN ('hotspot', 'pppoe')) NOT NULL,
        speed_limit TEXT NOT NULL,
        duration_label TEXT NOT NULL,
        price {price_col} NOT NULL,
        mikrotik_profile TEXT NOT NULL
    )
    """)

    conn.execute(f"""
    CREATE TABLE IF NOT EXISTS accounts (
        id {id_col},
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

    conn.execute(f"""
    CREATE TABLE IF NOT EXISTS payments (
        id {id_col},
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

    if not is_postgres():
        cols = [r[1] for r in conn.execute("PRAGMA table_info(accounts)").fetchall()]
        if "owner_id" not in cols:
            conn.execute("ALTER TABLE accounts ADD COLUMN owner_id INTEGER DEFAULT 1")

    admin_row = conn.execute(
        "SELECT id, password_hash FROM owners WHERE email = ?",
        ("admin@mistahneymarbilling.local",)
    ).fetchone()

    if not admin_row:
        conn.execute(
            "INSERT INTO owners (name, email, password_hash, license_active) VALUES (?, ?, ?, 1)",
            ("Super Admin", "admin@mistahneymarbilling.local", generate_password_hash("Admin1234!"))
        )
    elif admin_row["password_hash"] == "change-me-later":
        conn.execute(
            "UPDATE owners SET password_hash = ? WHERE id = ?",
            (generate_password_hash("Admin1234!"), admin_row["id"])
        )

    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
    print("Database initialized (" + ("PostgreSQL/Neon" if is_postgres() else "SQLite") + ").")

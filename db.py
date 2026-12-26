import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get("FIXER_DB_PATH") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixer.db")
FREE_TIER_LIMIT = 50
SHOPIFY_API_KEY = os.environ.get("SHOPIFY_API_KEY", "")
SHOPIFY_API_SECRET = os.environ.get("SHOPIFY_API_SECRET", "")
APP_URL = os.environ.get("APP_URL", "https://Orderping.pythonanywhere.com")
SHOPIFY_API_VERSION = "2026-10"


def get_current_usage_month():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def ensure_monthly_usage_reset(conn, store_id, current_month=None):
    month = current_month or get_current_usage_month()
    cur = conn.cursor()
    cur.execute(
        "SELECT orders_count, usage_month FROM stores WHERE store_id = ?",
        (store_id,)
    )
    row = cur.fetchone()
    if not row:
        return None
    orders_count, saved_month = row
    if not saved_month:
        cur.execute(
            "UPDATE stores SET usage_month = ? WHERE store_id = ?",
            (month, store_id)
        )
        conn.commit()
        return orders_count
    if saved_month != month:
        cur.execute(
            "UPDATE stores SET orders_count = 0, usage_month = ?, limit_notified_month = NULL WHERE store_id = ?",
            (month, store_id)
        )
        conn.commit()
        return 0
    return orders_count


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS stores (
                fixer_id TEXT PRIMARY KEY,
                store_id TEXT UNIQUE,
                access_token TEXT,
                refresh_token TEXT,
                plan TEXT DEFAULT 'free',
                subscription_status TEXT DEFAULT 'none',
                subscription_id TEXT,
                orders_count INTEGER DEFAULT 0,
                usage_month TEXT,
                limit_notified_month TEXT
            )
        """)
        migrations = (
            ("access_token", "TEXT"),
            ("refresh_token", "TEXT"),
            ("subscription_status", "TEXT DEFAULT 'none'"),
            ("subscription_id", "TEXT"),
            ("usage_month", "TEXT"),
            ("limit_notified_month", "TEXT"),
        )
        for col, col_type in migrations:
            try:
                conn.execute(f"ALTER TABLE stores ADD COLUMN {col} {col_type}")
            except sqlite3.OperationalError:
                pass
        conn.execute("""
            CREATE TABLE IF NOT EXISTS order_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fixer_id TEXT,
                store_id TEXT,
                order_id TEXT,
                order_name TEXT,
                raw_phone TEXT,
                clean_phone TEXT,
                status TEXT
            )
        """)
        try:
            conn.execute("ALTER TABLE order_logs ADD COLUMN order_name TEXT")
        except sqlite3.OperationalError:
            pass
        conn.execute("""
            CREATE TABLE IF NOT EXISTS oauth_states (
                state TEXT PRIMARY KEY,
                shop TEXT NOT NULL,
                created_at REAL NOT NULL
            )
        """)

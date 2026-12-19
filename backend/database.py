"""SQLite database setup. Every thread opens its OWN connection (sqlite3
connections must not be shared between threads), always with parameterized SQL
so SQL injection is impossible."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from auth import hash_pin

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = os.environ.get("BANK_DB_PATH", str(BASE_DIR / "bank.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name   TEXT NOT NULL,
    phone       TEXT,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (
    account_number INTEGER PRIMARY KEY,
    customer_id    INTEGER NOT NULL REFERENCES customers(customer_id),
    pin_hash       TEXT NOT NULL,
    balance        INTEGER NOT NULL CHECK (balance >= 0),   -- whole rupees
    created_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transactions (
    txn_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp      TEXT NOT NULL,
    atm_id         TEXT NOT NULL,
    txn_type       TEXT NOT NULL CHECK (txn_type IN ('DEPOSIT','WITHDRAW','TRANSFER')),
    source_account INTEGER,
    dest_account   INTEGER,
    amount         INTEGER NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('SUCCESS','FAILED')),
    result         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_txn_source ON transactions(source_account);
CREATE INDEX IF NOT EXISTS idx_txn_dest ON transactions(dest_account);
"""

# (name, phone, account number, PIN, opening balance)
SAMPLE_CUSTOMERS = [
    ("Demo Customer 1", None, 1001, "1234", 50000),
    ("Demo Customer 2", None, 1002, "2345", 30000),
    ("Demo Customer 3", None, 1003, "3456", 20000),
    ("Demo Customer 4", None, 1004, "4567", 10000),
]


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_connection(db_path: str = None) -> sqlite3.Connection:
    # isolation_level=None -> we control transactions manually with BEGIN/COMMIT.
    conn = sqlite3.connect(db_path or DEFAULT_DB_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(db_path: str = None, seed: bool = True, reset: bool = False) -> str:
    path = db_path or DEFAULT_DB_PATH
    if reset:
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(path + suffix):
                os.remove(path + suffix)
    conn = get_connection(path)
    try:
        conn.executescript(SCHEMA)
        if seed and conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0:
            for name, phone, acct, pin, balance in SAMPLE_CUSTOMERS:
                cur = conn.execute(
                    "INSERT INTO customers (full_name, phone, created_at) VALUES (?, ?, ?)",
                    (name, phone, now_str()))
                conn.execute(
                    "INSERT INTO accounts (account_number, customer_id, pin_hash, balance, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (acct, cur.lastrowid, hash_pin(pin), balance, now_str()))
    finally:
        conn.close()
    return path

"""Reading/writing the persistent transaction log (SQLite)."""
from database import now_str


def log_transaction(conn, atm_id, txn_type, source, dest, amount, status, result) -> int:
    """Insert one log row using the caller's connection (so it commits together
    with the balance change when inside the same DB transaction)."""
    cur = conn.execute(
        "INSERT INTO transactions (timestamp, atm_id, txn_type, source_account, dest_account, "
        "amount, status, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (now_str(), atm_id, txn_type, source, dest, amount, status, result))
    return cur.lastrowid


def fetch_recent(conn, limit=50):
    rows = conn.execute("SELECT * FROM transactions ORDER BY txn_id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def fetch_for_account(conn, account, limit=10):
    rows = conn.execute(
        "SELECT * FROM transactions WHERE source_account = ? OR dest_account = ? "
        "ORDER BY txn_id DESC LIMIT ?", (account, account, limit)).fetchall()
    return [dict(r) for r in rows]


def summary(conn):
    row = conn.execute(
        "SELECT COUNT(*) AS total, "
        "COALESCE(SUM(status='SUCCESS'),0) AS success, "
        "COALESCE(SUM(status='FAILED'),0) AS failed FROM transactions").fetchone()
    return {"total": row["total"], "success": row["success"], "failed": row["failed"]}

"""Read-only consistency check for accounts and the persisted transaction log.

Replays successful deposits, withdrawals, and transfers from the project's
sample opening balances, then compares the replayed balances with bank.db.
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from database import DEFAULT_DB_PATH, get_connection  # noqa: E402

OPENING_BALANCES = {
    1001: 50000,
    1002: 30000,
    1003: 20000,
    1004: 10000,
}


def check_consistency(db_path=DEFAULT_DB_PATH):
    conn = get_connection(db_path)
    try:
        conn.execute("BEGIN")
        accounts = {
            row["account_number"]: OPENING_BALANCES.get(row["account_number"], 0)
            for row in conn.execute("SELECT account_number FROM accounts")
        }
        txns = conn.execute(
            "SELECT txn_type, source_account, dest_account, amount, status "
            "FROM transactions ORDER BY txn_id"
        ).fetchall()
        actual = {
            row["account_number"]: row["balance"]
            for row in conn.execute("SELECT account_number, balance FROM accounts")
        }
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    for txn in txns:
        if txn["status"] != "SUCCESS":
            continue
        txn_type = txn["txn_type"]
        source = txn["source_account"]
        dest = txn["dest_account"]
        amount = txn["amount"]
        if txn_type == "DEPOSIT":
            accounts[source] = accounts.get(source, 0) + amount
        elif txn_type == "WITHDRAW":
            accounts[source] = accounts.get(source, 0) - amount
        elif txn_type == "TRANSFER":
            if source not in accounts or dest not in accounts:
                continue
            accounts[source] -= amount
            accounts[dest] += amount

    mismatches = {
        acct: {"calculated": accounts.get(acct), "database": balance}
        for acct, balance in actual.items()
        if accounts.get(acct) != balance
    }
    return {
        "ok": not mismatches,
        "checked_transactions": len(txns),
        "checked_accounts": len(actual),
        "mismatches": mismatches,
    }


if __name__ == "__main__":
    db_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB_PATH
    result = check_consistency(db_path)
    if result["ok"]:
        print(
            f"PASS - {result['checked_accounts']} accounts reconcile with "
            f"{result['checked_transactions']} logged transactions."
        )
        raise SystemExit(0)
    print("FAIL - account/log mismatch:")
    for acct, values in result["mismatches"].items():
        print(f"  {acct}: calculated Rs.{values['calculated']:,}, database Rs.{values['database']:,}")
    raise SystemExit(1)

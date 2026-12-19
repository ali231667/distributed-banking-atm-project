"""Core banking logic. The TCP server calls this; it owns all balance changes.

Every deposit / withdrawal / transfer follows the same pattern:
    1. validate input
    2. acquire the ACCOUNT LOCK(S)   (concurrency_manager, ascending order)
    3. open a DB transaction, READ balance, CHECK, WRITE new balance, LOG
    4. commit, release locks (guaranteed by `with` / `finally`)
Steps 3's read-modify-write is the "critical section": without the lock two
threads could read the same balance and one update would be lost.
"""
import re
import time
from contextlib import contextmanager

import transaction_logger as tlog
from auth import DUMMY_HASH, SessionManager, verify_pin
from concurrency_manager import AccountLockManager
from database import get_connection

MAX_TXN_AMOUNT = 1_000_000
ATM_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def ok(message, **data):
    return {"ok": True, "message": message, "data": data}


def err(message, code="ERROR"):
    return {"ok": False, "message": message, "code": code, "data": {}}


def clean_atm_id(value) -> str:
    return value if isinstance(value, str) and ATM_ID_RE.fullmatch(value) else "UNKNOWN-ATM"


def parse_account(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1000 <= value <= 9_999_999_999 else None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4,10}", value.strip()):
        account_number = int(value.strip())
        return account_number if 1000 <= account_number <= 9_999_999_999 else None
    return None


def parse_amount(value):
    """Return a positive whole-rupee int, or None if invalid."""
    n = None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        n = value
    elif isinstance(value, float) and value.is_integer():
        n = int(value)
    elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        n = int(value.strip())
    if n is None or n <= 0 or n > MAX_TXN_AMOUNT:
        return None
    return n


AMOUNT_MSG = f"Amount must be a whole number between 1 and {MAX_TXN_AMOUNT:,} rupees."
AUTH_MSG = "Session expired or invalid. Please log in again."


class BankService:
    def __init__(self, db_path=None, critical_section_delay=0.0):
        self.db_path = db_path
        self.locks = AccountLockManager()
        self.sessions = SessionManager()
        # Optional artificial delay inside the critical section. Only used by
        # tests to widen the race window; 0 in normal operation.
        self.delay = critical_section_delay

    # ---------- database helpers ----------
    @contextmanager
    def _db_txn(self):
        """One DB transaction: commit on success, rollback on any exception."""
        conn = get_connection(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")
        finally:
            conn.close()

    def _account_exists(self, number) -> bool:
        conn = get_connection(self.db_path)
        try:
            return conn.execute("SELECT 1 FROM accounts WHERE account_number = ?", (number,)).fetchone() is not None
        finally:
            conn.close()

    def _fail(self, atm_id, txn_type, src, dst, amount, message, code="VALIDATION"):
        """Record a FAILED transaction (outside any account lock) and return an error."""
        with self._db_txn() as conn:
            tlog.log_transaction(conn, atm_id, txn_type, src, dst, amount if isinstance(amount, int) else 0,
                                 "FAILED", message)
        return err(message, code)

    # ---------- authentication ----------
    def login(self, account_number, pin, atm_id):
        atm_id = clean_atm_id(atm_id)
        acct = parse_account(account_number)
        if acct is None or not isinstance(pin, str) or not re.fullmatch(r"\d{4}", pin):
            return err("Invalid account number or PIN.", "AUTH")
        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT a.pin_hash, c.full_name FROM accounts a JOIN customers c "
                "ON a.customer_id = c.customer_id WHERE a.account_number = ?", (acct,)).fetchone()
        finally:
            conn.close()
        valid = verify_pin(pin, row["pin_hash"] if row else DUMMY_HASH)
        if not row or not valid:
            return err("Invalid account number or PIN.", "AUTH")
        token = self.sessions.create(acct, atm_id)
        return ok("Login successful.", token=token, account_number=acct, name=row["full_name"])

    def logout(self, token):
        self.sessions.delete(token)
        return ok("Logged out.")

    # ---------- read-only operations ----------
    def balance(self, token, atm_id=None):
        acct = self.sessions.get_account(token)
        if acct is None:
            return err(AUTH_MSG, "AUTH")
        with self.locks.lock_accounts(acct, owner=atm_id):  # never read in the middle of a write
            conn = get_connection(self.db_path)
            try:
                row = conn.execute("SELECT balance FROM accounts WHERE account_number = ?", (acct,)).fetchone()
            finally:
                conn.close()
        return ok("Balance retrieved.", account_number=acct, balance=row["balance"])

    def statement(self, token, limit=10, atm_id=None):
        acct = self.sessions.get_account(token)
        if acct is None:
            return err(AUTH_MSG, "AUTH")
        limit = limit if isinstance(limit, int) and not isinstance(limit, bool) and 1 <= limit <= 10 else 10
        with self.locks.lock_accounts(acct, owner=atm_id):
            conn = get_connection(self.db_path)
            try:
                balance = conn.execute(
                    "SELECT balance FROM accounts WHERE account_number = ?", (acct,)
                ).fetchone()["balance"]
                rows = tlog.fetch_for_account(conn, acct, limit)
            finally:
                conn.close()
        for r in rows:
            if r["txn_type"] == "DEPOSIT":
                r["direction"], r["counterparty"] = "CREDIT", None
            elif r["txn_type"] == "WITHDRAW":
                r["direction"], r["counterparty"] = "DEBIT", None
            elif r["source_account"] == acct:
                r["direction"], r["counterparty"] = "DEBIT", r["dest_account"]
            else:
                r["direction"], r["counterparty"] = "CREDIT", r["source_account"]
        return ok("Mini statement retrieved.", account_number=acct, balance=balance, transactions=rows)

    # ---------- money operations ----------
    def deposit(self, token, atm_id, amount):
        return self._single_account("DEPOSIT", token, atm_id, amount)

    def withdraw(self, token, atm_id, amount):
        return self._single_account("WITHDRAW", token, atm_id, amount)

    def _single_account(self, txn_type, token, atm_id, amount):
        atm_id = clean_atm_id(atm_id)
        acct = self.sessions.get_account(token)
        if acct is None:
            return err(AUTH_MSG, "AUTH")
        amt = parse_amount(amount)
        if amt is None:
            return self._fail(atm_id, txn_type, acct, None, 0, AMOUNT_MSG)

        with self.locks.lock_accounts(acct, owner=atm_id):  # ---- critical section begins
            with self._db_txn() as conn:
                balance = conn.execute("SELECT balance FROM accounts WHERE account_number = ?",
                                       (acct,)).fetchone()["balance"]       # READ
                if self.delay:
                    time.sleep(self.delay)
                if txn_type == "WITHDRAW" and balance < amt:
                    tlog.log_transaction(conn, atm_id, txn_type, acct, None, amt, "FAILED",
                                         "Insufficient balance.")
                    return err("Insufficient balance.", "FUNDS")
                new_balance = balance + amt if txn_type == "DEPOSIT" else balance - amt  # MODIFY
                conn.execute("UPDATE accounts SET balance = ? WHERE account_number = ?",
                             (new_balance, acct))                                       # WRITE
                word = "deposited" if txn_type == "DEPOSIT" else "withdrawn"
                msg = f"Rs. {amt:,} {word} successfully."
                txn_id = tlog.log_transaction(conn, atm_id, txn_type, acct, None, amt, "SUCCESS", msg)
        # ---- critical section ends (locks released by the `with`)
        return ok(msg, txn_id=txn_id, balance=new_balance, amount=amt)

    def transfer(self, token, atm_id, dest_account, amount):
        atm_id = clean_atm_id(atm_id)
        src = self.sessions.get_account(token)
        if src is None:
            return err(AUTH_MSG, "AUTH")
        amt = parse_amount(amount)
        dst = parse_account(dest_account)
        if dst is None:
            return self._fail(atm_id, "TRANSFER", src, None, amt or 0, "Invalid destination account number.")
        if amt is None:
            return self._fail(atm_id, "TRANSFER", src, dst, 0, AMOUNT_MSG)
        if dst == src:
            return self._fail(atm_id, "TRANSFER", src, dst, amt, "Cannot transfer to the same account.")
        if not self._account_exists(dst):
            return self._fail(atm_id, "TRANSFER", src, dst, amt, "Destination account does not exist.", "NOTFOUND")

        # Lock BOTH accounts. lock_accounts() sorts them ascending, so A->B and
        # B->A transfers can never wait on each other in a circle (no deadlock).
        with self.locks.lock_accounts(src, dst, owner=atm_id):
            with self._db_txn() as conn:
                src_bal = conn.execute("SELECT balance FROM accounts WHERE account_number = ?",
                                       (src,)).fetchone()["balance"]
                dst_bal = conn.execute("SELECT balance FROM accounts WHERE account_number = ?",
                                       (dst,)).fetchone()["balance"]
                if self.delay:
                    time.sleep(self.delay)
                if src_bal < amt:
                    tlog.log_transaction(conn, atm_id, "TRANSFER", src, dst, amt, "FAILED", "Insufficient balance.")
                    return err("Insufficient balance.", "FUNDS")
                conn.execute("UPDATE accounts SET balance = ? WHERE account_number = ?", (src_bal - amt, src))
                conn.execute("UPDATE accounts SET balance = ? WHERE account_number = ?", (dst_bal + amt, dst))
                msg = f"Rs. {amt:,} transferred to account {dst}."
                txn_id = tlog.log_transaction(conn, atm_id, "TRANSFER", src, dst, amt, "SUCCESS", msg)
        return ok(msg, txn_id=txn_id, balance=src_bal - amt, amount=amt, destination=dst)

    # ---------- admin helpers ----------
    def admin_summary(self):
        conn = get_connection(self.db_path)
        try:
            return tlog.summary(conn)
        finally:
            conn.close()

    def admin_transactions(self, limit=50):
        conn = get_connection(self.db_path)
        try:
            return tlog.fetch_recent(conn, limit)
        finally:
            conn.close()

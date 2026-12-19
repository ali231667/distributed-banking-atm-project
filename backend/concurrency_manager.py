"""Account-level locking with deadlock prevention.

DEADLOCK PREVENTION (consistent lock ordering)
----------------------------------------------
A transfer needs TWO locks (source and destination). Imagine:
    ATM-1: transfer A -> B  (locks A, then waits for B)
    ATM-2: transfer B -> A  (locks B, then waits for A)
Each waits for the lock the other holds -> DEADLOCK (circular wait).

Fix: every transaction acquires its locks in ASCENDING account-number order,
no matter which account is the source. Then both ATMs try to lock the smaller
account first, so one of them simply waits and a circular wait is impossible.
Locks are always released in a `finally` block, even if an exception occurs.
"""
import threading
from contextlib import contextmanager


class AccountLockManager:
    def __init__(self):
        self._locks = {}                       # account number -> RLock
        self._registry_lock = threading.Lock()  # protects the dict above
        self._active = {}
        self._waiting = {}
        self._status_lock = threading.Lock()

    def _get_lock(self, account_number: int) -> threading.RLock:
        # Two threads may ask for a brand-new account's lock at the same moment;
        # the registry lock guarantees they receive the SAME lock object.
        with self._registry_lock:
            lock = self._locks.get(account_number)
            if lock is None:
                lock = self._locks[account_number] = threading.RLock()
            return lock

    @contextmanager
    def lock_accounts(self, *account_numbers, owner=None):
        """Lock one or more accounts in ascending order (deadlock-free)."""
        ordered = sorted(set(account_numbers))   # <-- the consistent global order
        acquired = []
        owner_name = f"{owner or 'thread'} / thread-{threading.get_ident()}"
        try:
            for number in ordered:
                lock = self._get_lock(number)
                with self._status_lock:
                    self._waiting.setdefault(number, set()).add(owner_name)
                try:
                    lock.acquire()
                finally:
                    with self._status_lock:
                        waiters = self._waiting.get(number)
                        if waiters is not None:
                            waiters.discard(owner_name)
                            if not waiters:
                                self._waiting.pop(number, None)
                with self._status_lock:
                    current = self._active.get(number)
                    if current and current["owner"] == owner_name:
                        current["depth"] += 1
                    else:
                        self._active[number] = {"owner": owner_name, "depth": 1}
                acquired.append((number, lock))
            yield
        finally:
            for number, lock in reversed(acquired):  # release in reverse order, always
                lock.release()
                with self._status_lock:
                    current = self._active.get(number)
                    if current and current["owner"] == owner_name:
                        current["depth"] -= 1
                        if current["depth"] == 0:
                            self._active.pop(number, None)

    def snapshot(self):
        with self._status_lock:
            active = [{"account": account, "owner": state["owner"]}
                      for account, state in sorted(self._active.items())]
            waiting = [{"account": account, "owners": sorted(owners)}
                       for account, owners in sorted(self._waiting.items())]
        return {"active": active, "waiting": waiting}

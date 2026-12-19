"""Deadlock prevention: opposite transfers A->B and B->A at the same time."""
import threading
import time

from conftest import get_balance, login

from bank_service import BankService
from concurrency_demo import run_deadlock_demo
from concurrency_manager import AccountLockManager


def test_unordered_locking_deadlocks():
    r = run_deadlock_demo(ordered=False, timeout=1.0)
    assert r["deadlocked"]                                 # proves the problem is real


def test_ordered_locking_completes_without_deadlock():
    r = run_deadlock_demo(ordered=True)
    assert not r["deadlocked"] and all(x["status"] == "COMPLETED" for x in r["results"])
    assert r["balances"] == {"1001": 9500, "1002": 10500}   # 1000 out / 500 back


def test_lock_manager_sorts_order_and_releases_on_exception():
    mgr = AccountLockManager()
    try:
        with mgr.lock_accounts(1002, 1001):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    for n in (1001, 1002):                                 # both must be free again
        lock = mgr._get_lock(n)
        assert lock.acquire(timeout=1)
        lock.release()


def test_lock_monitor_distinguishes_threads_and_keeps_reentrant_lock_visible():
    mgr = AccountLockManager()
    first_entered = threading.Event()
    release_first = threading.Event()
    second_entered = threading.Event()
    nested_snapshot = []

    def first():
        with mgr.lock_accounts(1001, owner="ATM-1"):
            first_entered.set()
            release_first.wait(2)
            with mgr.lock_accounts(1001, owner="ATM-1"):
                nested_snapshot.append(mgr.snapshot()["active"])

    def second():
        first_entered.wait(2)
        with mgr.lock_accounts(1001, owner="ATM-1"):
            second_entered.set()

    first_thread = threading.Thread(target=first)
    second_thread = threading.Thread(target=second)
    first_thread.start()
    assert first_entered.wait(2)
    second_thread.start()

    deadline = time.monotonic() + 2
    snapshot = mgr.snapshot()
    while not snapshot["waiting"] and time.monotonic() < deadline:
        time.sleep(0.001)
        snapshot = mgr.snapshot()

    try:
        assert snapshot["active"][0]["owner"].startswith("ATM-1 / thread-")
        assert snapshot["waiting"][0]["owners"][0].startswith("ATM-1 / thread-")
        assert snapshot["active"][0]["owner"] != snapshot["waiting"][0]["owners"][0]
    finally:
        release_first.set()
        first_thread.join(2)
        second_thread.join(2)

    assert not first_thread.is_alive() and not second_thread.is_alive()
    assert nested_snapshot and nested_snapshot[0][0]["owner"] == snapshot["active"][0]["owner"]
    assert second_entered.is_set()
    assert not mgr.snapshot()["active"]


def test_real_service_opposite_transfers_do_not_deadlock(db_path):
    svc = BankService(db_path, critical_section_delay=0.001)
    t1, t2 = login(svc, 1001, "1234", "ATM-1"), login(svc, 1002, "2345", "ATM-2")
    failures = []

    def run(token, atm, dest):
        for _ in range(25):
            if not svc.transfer(token, atm, dest, 100)["ok"]:
                failures.append(atm)

    a = threading.Thread(target=run, args=(t1, "ATM-1", 1002))
    b = threading.Thread(target=run, args=(t2, "ATM-2", 1001))
    a.start(); b.start()
    a.join(30); b.join(30)
    assert not a.is_alive() and not b.is_alive(), "deadlock: transfer threads never finished"
    assert not failures
    assert get_balance(svc, 1001, "1234") == 50000 and get_balance(svc, 1002, "2345") == 30000

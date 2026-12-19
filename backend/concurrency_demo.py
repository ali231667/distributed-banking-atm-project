"""Isolated concurrency demonstrations.

These run on IN-MEMORY accounts only. They NEVER touch the real bank database,
so the intentionally unsafe (no-lock) version cannot corrupt real balances.
"""
import threading
import time
from contextlib import nullcontext


def run_lost_update_demo(use_locks: bool, initial=10000, withdrawals=(("ATM-1", 2000), ("ATM-2", 3000))):
    account = {"balance": initial}
    lock = threading.Lock()
    events, results = [], []
    ev_lock = threading.Lock()
    t0 = time.perf_counter()
    barrier = threading.Barrier(len(withdrawals))     # start all ATMs at the same instant

    def log(text):
        with ev_lock:
            events.append(f"[{time.perf_counter() - t0:5.2f}s] {text}")

    def atm(name, amount):
        barrier.wait()
        # WITH locks the whole read-modify-write is one critical section.
        # WITHOUT locks nothing stops two ATMs reading the same old balance.
        with (lock if use_locks else nullcontext()):
            balance = account["balance"]                         # READ
            log(f"{name} READ balance = Rs. {balance:,}")
            time.sleep(0.3)                                      # simulated processing time (widens the race window)
            if balance < amount:
                log(f"{name} DECLINED withdrawal of Rs. {amount:,} (insufficient funds)")
                results.append({"atm": name, "amount": amount, "status": "FAILED"})
                return
            account["balance"] = balance - amount                # WRITE (may overwrite the other ATM's update!)
            log(f"{name} WROTE balance = Rs. {balance - amount:,} (withdrew Rs. {amount:,})")
            results.append({"atm": name, "amount": amount, "status": "SUCCESS"})

    threads = [threading.Thread(target=atm, args=w) for w in withdrawals]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    withdrawn = sum(r["amount"] for r in results if r["status"] == "SUCCESS")
    expected = initial - withdrawn
    return {"mode": "WITH LOCKS" if use_locks else "WITHOUT LOCKS", "use_locks": use_locks,
            "initial_balance": initial, "final_balance": account["balance"],
            "expected_balance": expected, "correct": account["balance"] == expected and account["balance"] >= 0,
            "lost_update": account["balance"] != expected, "results": sorted(results, key=lambda r: r["atm"]),
            "events": events}


def run_deadlock_demo(ordered: bool, a=1001, b=1002, timeout=2.0):
    """ATM-1 transfers a->b while ATM-2 transfers b->a at the same time.

    ordered=False : each ATM locks its SOURCE first (a classic deadlock).
                    We use acquire(timeout) so the demo itself never hangs; a
                    timeout while holding one lock proves the circular wait.
    ordered=True  : both ATMs lock the SMALLER account number first -> no deadlock.
    """
    locks = {a: threading.Lock(), b: threading.Lock()}
    balances = {a: 10000, b: 10000}
    events, results = [], []
    ev_lock = threading.Lock()
    t0 = time.perf_counter()
    barrier = threading.Barrier(2)

    def log(text):
        with ev_lock:
            events.append(f"[{time.perf_counter() - t0:5.2f}s] {text}")

    def transfer(name, src, dst, amount):
        first, second = sorted((src, dst)) if ordered else (src, dst)
        barrier.wait()
        held = []
        try:
            locks[first].acquire()
            held.append(first)
            log(f"{name} locked account {first}")
            time.sleep(0.3)           # both ATMs now hold their first lock
            log(f"{name} waiting for account {second}")
            if not locks[second].acquire(timeout=timeout):
                log(f"{name} DEADLOCK: gave up waiting for account {second} (held {first})")
                results.append({"atm": name, "transfer": f"{src} -> {dst}", "status": "DEADLOCKED"})
                return
            held.append(second)
            balances[src] -= amount
            balances[dst] += amount
            log(f"{name} transferred Rs. {amount:,} from {src} to {dst}")
            results.append({"atm": name, "transfer": f"{src} -> {dst}", "status": "COMPLETED"})
        finally:
            for acct in reversed(held):
                locks[acct].release()

    threads = [threading.Thread(target=transfer, args=("ATM-1", a, b, 1000)),
               threading.Thread(target=transfer, args=("ATM-2", b, a, 500))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return {"mode": "ORDERED LOCKS (ascending account id)" if ordered else "UNORDERED LOCKS (source first)",
            "ordered": ordered, "deadlocked": any(r["status"] == "DEADLOCKED" for r in results),
            "results": sorted(results, key=lambda r: r["atm"]), "balances": {str(k): v for k, v in balances.items()},
            "events": events}

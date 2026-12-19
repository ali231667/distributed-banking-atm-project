"""Run 3 ATM clients at the same time against the running TCP server and check
that no money is lost or created.

    ATM-1: logged in as 1001  -> 20 deposits + 20 withdrawals (Rs.100) on 1001, 10 transfers 1001 -> 1002
    ATM-2: logged in as 1002  -> 10 transfers 1002 -> 1001  (opposite direction: deadlock test!)
    ATM-3: logged in as 1001  -> 20 deposits + 20 withdrawals (Rs.100) on the SAME account 1001
Every operation nets to zero, so the final balances must equal the starting ones.

Usage:  python scripts/simulate_atms.py [--host 127.0.0.1] [--port 9000]
"""
import argparse
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from tcp_client import BankClient  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--host", default="127.0.0.1")
p.add_argument("--port", type=int, default=9000)
a = p.parse_args()
failures = []


def atm(atm_id, account, pin, job):
    try:
        with BankClient(a.host, a.port, timeout=30) as c:
            def call(action, **kw):
                return c.request({"action": action, "atm_id": atm_id, "token": token, **kw})
            token = None
            token = call("login", account_number=str(account), pin=pin)["data"]["token"]
            job(call)
            call("logout")
    except Exception as e:  # noqa: BLE001
        failures.append(f"{atm_id}: {e}")


def deposits_withdrawals(call):
    for _ in range(20):
        for action in ("deposit", "withdraw"):
            result = call(action, amount=100)
            if not result["ok"]:
                failures.append(f"{action} failed: {result['message']}")


def transfers_to(dest):
    def job(call):
        for _ in range(10):
            r = call("transfer", dest_account=str(dest), amount=50)
            if not r["ok"]:
                failures.append(r["message"])
    return job


def balance_of(account, pin):
    with BankClient(a.host, a.port) as c:
        t = c.request({"action": "login", "atm_id": "CHECK", "account_number": str(account), "pin": pin})["data"]["token"]
        return c.request({"action": "balance", "atm_id": "CHECK", "token": t})["data"]["balance"]


before = (balance_of(1001, "1234"), balance_of(1002, "2345"))
print(f"Before: 1001 = Rs. {before[0]:,}   1002 = Rs. {before[1]:,}   total = Rs. {sum(before):,}")
jobs = [("ATM-1", 1001, "1234", lambda call: (deposits_withdrawals(call), transfers_to(1002)(call))),
        ("ATM-2", 1002, "2345", transfers_to(1001)),
        ("ATM-3", 1001, "1234", deposits_withdrawals)]
threads = [threading.Thread(target=atm, args=j) for j in jobs]
for t in threads:
    t.start()
for t in threads:
    t.join(timeout=60)
after = (balance_of(1001, "1234"), balance_of(1002, "2345"))
print(f"After : 1001 = Rs. {after[0]:,}   1002 = Rs. {after[1]:,}   total = Rs. {sum(after):,}")
if any(t.is_alive() for t in threads):
    failures.append("a client thread is still running (possible deadlock!)")
if after != before:
    failures.append("final balances differ from the starting balances")
print("RESULT:", "PASS - balances correct, no deadlock" if not failures else "FAIL - " + "; ".join(failures))
sys.exit(1 if failures else 0)

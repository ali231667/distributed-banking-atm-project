"""Race conditions without locks vs correct results with locks."""
import socket
import threading
import time

from conftest import get_balance, login

from concurrency_demo import run_lost_update_demo
from tcp_client import BankClient
from bank_service import BankService


def test_lost_update_happens_without_locks():
    r = run_lost_update_demo(use_locks=False)           # 10,000 - 2,000 - 3,000 should be 5,000
    assert r["expected_balance"] == 5000
    assert r["final_balance"] in (7000, 8000)           # one withdrawal was overwritten (lost)
    assert r["lost_update"] and not r["correct"]


def test_correct_result_with_locks():
    r = run_lost_update_demo(use_locks=True)
    assert r["final_balance"] == 5000 and r["correct"] and not r["lost_update"]
    assert all(x["status"] == "SUCCESS" for x in r["results"])


def test_locks_never_allow_overdraft():
    r = run_lost_update_demo(True, initial=4000, withdrawals=(("ATM-1", 3000), ("ATM-2", 3000)))
    assert r["final_balance"] == 1000 and sorted(x["status"] for x in r["results"]) == ["FAILED", "SUCCESS"]


def test_three_threads_hammer_one_account_in_service(db_path):
    svc = BankService(db_path, critical_section_delay=0.001)     # widen the race window
    errors = []

    def atm(n):
        try:
            t = login(svc, 1001, "1234", f"ATM-{n}")
            for _ in range(15):
                assert svc.deposit(t, f"ATM-{n}", 100)["ok"]
                assert svc.withdraw(t, f"ATM-{n}", 40)["ok"]
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=atm, args=(n,)) for n in (1, 2, 3)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert not errors
    assert get_balance(svc, 1001, "1234") == 50000 + 3 * 15 * 60      # no lost updates
    from database import get_connection
    conn = get_connection(db_path)
    assert conn.execute("SELECT COUNT(*) FROM transactions WHERE status='SUCCESS'").fetchone()[0] == 90
    conn.close()


def test_simultaneous_withdrawals_never_overdraw(db_path):
    svc = BankService(db_path, critical_section_delay=0.002)
    tokens = [login(svc, 1004, "4567", f"ATM-{i}") for i in range(5)]   # balance Rs. 10,000
    results = []

    def go(tok, i):
        results.append(svc.withdraw(tok, f"ATM-{i}", 3000)["ok"])

    threads = [threading.Thread(target=go, args=(tok, i)) for i, tok in enumerate(tokens)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert results.count(True) == 3 and results.count(False) == 2        # only 3 x 3000 fit in 10000
    assert get_balance(svc, 1004, "4567") == 1000


def test_three_tcp_atm_clients_simultaneously(tcp_server):
    port, errors = tcp_server.port, []

    def atm(n):
        try:
            with BankClient("127.0.0.1", port, timeout=20) as c:
                tok = c.request({"action": "login", "atm_id": f"ATM-{n}", "account_number": "1001", "pin": "1234"})["data"]["token"]
                for _ in range(10):
                    assert c.request({"action": "deposit", "atm_id": f"ATM-{n}", "token": tok, "amount": 100})["ok"]
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=atm, args=(n,)) for n in (1, 2, 3)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert not errors
    with BankClient("127.0.0.1", port) as c:
        tok = c.request({"action": "login", "atm_id": "ATM-C", "account_number": "1001", "pin": "1234"})["data"]["token"]
        assert c.request({"action": "balance", "atm_id": "ATM-C", "token": tok})["data"]["balance"] == 53000


def test_slow_client_does_not_block_others(tcp_server):
    stalled = socket.create_connection(("127.0.0.1", tcp_server.port))
    stalled.sendall(b'{"action": "ping"')            # half a message, never finished
    try:
        start = time.time()
        with BankClient("127.0.0.1", tcp_server.port, timeout=5) as c:
            assert c.request({"action": "ping", "atm_id": "ATM-FAST"})["ok"]
        assert time.time() - start < 2
    finally:
        stalled.close()

"""Functional tests: login, balance, deposit, withdraw, transfer, logging, TCP."""
from conftest import ADMIN_KEY, login
from bank_service import BankService, clean_atm_id

from tcp_client import BankClient, request_once


def test_valid_login(service):
    r = service.login("1001", "1234", "ATM-1")
    assert r["ok"] and r["data"]["token"] and r["data"]["name"] == "Demo Customer 1"


def test_invalid_login_wrong_pin_unknown_account_bad_format(service):
    assert not service.login("1001", "9999", "ATM-1")["ok"]
    assert not service.login("5555", "1234", "ATM-1")["ok"]
    assert not service.login("abc", "12", "ATM-1")["ok"]
    assert not service.login("1001' OR '1'='1", "1234", "ATM-1")["ok"]   # SQL injection attempt


def test_pins_are_hashed_in_database(db_path):
    from database import get_connection
    conn = get_connection(db_path)
    hashes = [r["pin_hash"] for r in conn.execute("SELECT pin_hash FROM accounts")]
    conn.close()
    assert all(h.startswith("pbkdf2_sha256$") and "1234" not in h for h in hashes)


def test_requires_valid_session(service):
    assert service.balance("bad-token")["code"] == "AUTH"
    assert service.deposit(None, "ATM-1", 100)["code"] == "AUTH"
    token = login(service)
    service.logout(token)
    assert not service.balance(token)["ok"]


def test_tcp_session_is_bound_to_the_authenticated_atm(tcp_server):
    host, port = "127.0.0.1", tcp_server.port
    login = request_once(host, port, {
        "action": "login", "atm_id": "ATM-A",
        "account_number": "1001", "pin": "1234",
    })
    token = login["data"]["token"]
    assert not request_once(host, port, {
        "action": "balance", "atm_id": "ATM-B", "token": token,
    })["ok"]
    assert request_once(host, port, {
        "action": "balance", "atm_id": "ATM-A", "token": token,
    })["ok"]


def test_balance_inquiry(service):
    assert service.balance(login(service))["data"]["balance"] == 50000


def test_deposit_and_withdraw(service):
    t = login(service)
    assert service.deposit(t, "ATM-1", 2500)["data"]["balance"] == 52500
    assert service.withdraw(t, "ATM-1", 1500)["data"]["balance"] == 51000
    assert service.balance(t)["data"]["balance"] == 51000


def test_insufficient_balance_rejected_and_balance_unchanged(service):
    t = login(service, 1004, "4567")          # Rs. 10,000
    r = service.withdraw(t, "ATM-1", 10001)
    assert not r["ok"] and r["code"] == "FUNDS"
    assert service.balance(t)["data"]["balance"] == 10000
    r = service.transfer(t, "ATM-1", 1001, 20000)
    assert not r["ok"] and r["code"] == "FUNDS"


def test_invalid_amounts_rejected(service):
    t = login(service)
    for bad in (0, -5, "abc", "\u00b2", 12.5, None, True, 10**9):
        assert not service.deposit(t, "ATM-1", bad)["ok"], bad
        assert not service.withdraw(t, "ATM-1", bad)["ok"], bad
    assert service.balance(t)["data"]["balance"] == 50000


def test_transfer_between_accounts(service):
    t = login(service, 1001, "1234")
    r = service.transfer(t, "ATM-1", 1002, 5000)
    assert r["ok"] and r["data"]["balance"] == 45000
    assert service.balance(login(service, 1002, "2345"))["data"]["balance"] == 35000


def test_transfer_validation(service):
    t = login(service)
    assert not service.transfer(t, "ATM-1", 1001, 100)["ok"]       # same account
    assert service.transfer(t, "ATM-1", 7777, 100)["code"] == "NOTFOUND"
    assert not service.transfer(t, "ATM-1", "xyz", 100)["ok"]
    assert not service.transfer(t, "ATM-1", "\u00b2\u00b2\u00b2\u00b2", 100)["ok"]
    assert not service.transfer(t, "ATM-1", 1002, -1)["ok"]
    assert clean_atm_id("ATM-1\n") == "UNKNOWN-ATM"


def test_transaction_logging_fields_and_failures(service, db_path):
    t = login(service)
    service.deposit(t, "ATM-7", 100)
    service.withdraw(t, "ATM-8", 10**6 - 1)               # fails: insufficient
    service.transfer(t, "ATM-9", 1002, 300)
    from database import get_connection
    conn = get_connection(db_path)
    rows = [dict(r) for r in conn.execute("SELECT * FROM transactions ORDER BY txn_id")]
    conn.close()
    assert [r["txn_type"] for r in rows] == ["DEPOSIT", "WITHDRAW", "TRANSFER"]
    assert [r["status"] for r in rows] == ["SUCCESS", "FAILED", "SUCCESS"]
    assert [r["atm_id"] for r in rows] == ["ATM-7", "ATM-8", "ATM-9"]
    assert rows[2]["source_account"] == 1001 and rows[2]["dest_account"] == 1002 and rows[2]["amount"] == 300
    assert all(r["timestamp"] and r["result"] and r["txn_id"] for r in rows)


def test_mini_statement(service):
    t = login(service)
    for i in range(12):
        service.deposit(t, "ATM-1", 10 + i)
    service.transfer(login(service, 1002, "2345"), "ATM-2", 1001, 50)   # incoming transfer
    s = service.statement(t)["data"]["transactions"]
    assert len(s) == 10 and s[0]["txn_type"] == "TRANSFER" and s[0]["direction"] == "CREDIT"
    assert s[0]["txn_id"] > s[-1]["txn_id"]                              # newest first
    assert service.statement(t)["data"]["balance"] == service.balance(t)["data"]["balance"]


def test_statement_waits_for_in_progress_transaction_and_returns_matching_balance(db_path):
    import threading
    import time

    svc = BankService(db_path, critical_section_delay=0.05)
    token = login(svc)
    result = []
    worker = threading.Thread(target=lambda: result.append(svc.deposit(token, "ATM-A", 100)))
    worker.start()

    deadline = time.monotonic() + 2
    while not svc.locks.snapshot()["active"] and time.monotonic() < deadline:
        time.sleep(0.001)
    statement = svc.statement(token, atm_id="ATM-A")
    worker.join(2)

    assert not worker.is_alive()
    assert result[0]["ok"]
    assert statement["data"]["balance"] == 50100
    assert statement["data"]["transactions"][0]["amount"] == 100


def test_tcp_roundtrip_and_bad_requests(tcp_server):
    host, port = "127.0.0.1", tcp_server.port
    assert request_once(host, port, {"action": "ping"})["ok"]
    r = request_once(host, port, {"action": "login", "atm_id": "ATM-1", "account_number": "1001", "pin": "1234"})
    token = r["data"]["token"]
    d = request_once(host, port, {"action": "deposit", "atm_id": "ATM-1", "token": token, "amount": 500})
    assert d["ok"] and d["data"]["balance"] == 50500
    statement = request_once(host, port, {
        "action": "statement", "atm_id": "ATM-1", "token": token,
    })
    assert statement["data"]["balance"] == 50500
    assert statement["data"]["transactions"][0]["amount"] == 500
    assert request_once(host, port, {"action": "nonsense"})["code"] == "VALIDATION"
    with BankClient(host, port) as c:                                   # malformed JSON must not kill the connection
        c.file.write(b"this is not json\n")
        c.file.flush()
        assert b'"ok": false' in c.file.readline()
        assert c.request({"action": "ping"})["ok"]


def test_admin_stats_requires_key_and_lists_connected_atms(tcp_server):
    host, port = "127.0.0.1", tcp_server.port
    assert request_once(host, port, {"action": "admin_stats", "admin_key": "wrong"})["code"] == "AUTH"
    c1, c2, c3 = (BankClient(host, port) for _ in range(3))
    try:
        for i, c in enumerate((c1, c2, c3), 1):
            c.request({"action": "ping", "atm_id": f"ATM-{i}"})
        stats = request_once(host, port, {"action": "admin_stats", "admin_key": ADMIN_KEY})["data"]
        assert stats["status"] == "ONLINE" and stats["connected_atms"] == 3
        assert {a["atm_id"] for a in stats["atms"]} == {"ATM-1", "ATM-2", "ATM-3"}
    finally:
        for c in (c1, c2, c3):
            c.close()


def test_admin_rejects_unicode_key_without_crashing(tcp_server):
    r = request_once(
        "127.0.0.1",
        tcp_server.port,
        {"action": "admin_stats", "admin_key": "é-key"},
    )
    assert r["code"] == "AUTH"


def test_admin_stats_can_be_polled_while_transactions_arrive(tcp_server):
    import threading
    import time

    host, port = "127.0.0.1", tcp_server.port
    failures = []

    def deposit(atm_id):
        try:
            with BankClient(host, port) as client:
                token = client.request({
                    "action": "login", "atm_id": atm_id,
                    "account_number": "1001", "pin": "1234",
                })["data"]["token"]
                for _ in range(20):
                    response = client.request({
                        "action": "deposit", "atm_id": atm_id,
                        "token": token, "amount": 1,
                    })
                    if not response["ok"]:
                        failures.append(response)
        except Exception as exc:  # noqa: BLE001
            failures.append(exc)

    workers = [threading.Thread(target=deposit, args=(f"ATM-{index}",)) for index in range(4)]
    for worker in workers:
        worker.start()
    while any(worker.is_alive() for worker in workers):
        stats = request_once(host, port, {"action": "admin_stats", "admin_key": ADMIN_KEY})
        if not stats["ok"]:
            failures.append(stats)
        time.sleep(0.001)
    for worker in workers:
        worker.join()
    assert not failures


def test_atm_connected_since_resets_after_reconnection(tcp_server):
    host, port = "127.0.0.1", tcp_server.port
    first = BankClient(host, port)
    first.request({"action": "ping", "atm_id": "ATM-RECONNECT"})
    first_since = tcp_server._atms["ATM-RECONNECT"]["connected_since"]
    first.close()

    import time
    time.sleep(0.02)

    second = BankClient(host, port)
    second.request({"action": "ping", "atm_id": "ATM-RECONNECT"})
    second_since = tcp_server._atms["ATM-RECONNECT"]["connected_since"]

    assert tcp_server._atms["ATM-RECONNECT"]["connections"] == 1
    assert second_since > first_since
    second.close()


def test_persisted_accounts_reconcile_with_transaction_log(service, db_path):
    t = login(service)
    assert service.deposit(t, "ATM-A", 1000)["ok"]
    assert service.withdraw(t, "ATM-A", 400)["ok"]
    assert service.transfer(t, "ATM-A", 1002, 300)["ok"]

    from scripts.check_consistency import check_consistency

    result = check_consistency(db_path)
    assert result["ok"]
    assert result["checked_transactions"] == 3

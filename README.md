# Distributed Banking and ATM Transaction System
**Course:** Parallel and Distributed Computing Lab — **Project 6**
**Group:** Student project team

## 1. Overview
Several ATM clients connect to one central bank server and operate on shared customer accounts at the same time.
The project demonstrates how **threads, account-level locks and consistent lock ordering** prevent lost updates,
overdrafts and deadlocks.

Features: login (account number + PIN, hashed PINs, server-side sessions), balance, deposit, withdraw, transfer,
mini statement (last 10), transaction log in SQLite, admin dashboard, and an in-browser concurrency lab.

## 2. Technologies
Python 3.9+ · FastAPI + Uvicorn (HTTP gateway) · `socket` + `ThreadPoolExecutor` (TCP server) · `threading.RLock`
(account locks) · SQLite (`sqlite3`, parameterized SQL) · HTML/CSS/vanilla JS · pytest.
> The brief lists "MongoDB cloud" in the stack but also requires SQLite in the architecture and database sections.
> We followed the explicit requirement: **SQLite**. No cloud account or secrets are needed.

## 3. Architecture
```
Browser (HTML/CSS/JS) --HTTP/JSON--> FastAPI gateway (main.py) --JSON over TCP--> Bank TCP server (tcp_server.py)
Console ATM (tcp_client.py) ---------------------JSON over TCP--------------------->     |
                                                                         thread pool: 1 worker per ATM connection
                                                                                           |
                                                          BankService (bank_service.py) + AccountLockManager
                                                                                           |
                                                                                   SQLite (bank.db)
```
* The **gateway holds no banking logic or locks**; it only translates HTTP <-> TCP.
* **All shared state and locking live in the TCP server process.**
* Protocol: one JSON object per line, e.g. `{"action":"deposit","atm_id":"ATM-1","token":"...","amount":500}`.

| File | Purpose |
|---|---|
| `backend/tcp_server.py` | Threaded TCP server, ATM registry, admin stats, live activity feed |
| `backend/bank_service.py` | Login, balance, deposit, withdraw, transfer, statement (critical sections) |
| `backend/concurrency_manager.py` | Per-account RLocks, **ascending-order locking (deadlock prevention)** |
| `backend/transaction_logger.py` | Writes/reads the `transactions` table |
| `backend/auth.py` | PBKDF2 PIN hashing, session manager |
| `backend/database.py` | Schema, connections, sample data |
| `backend/concurrency_demo.py` | Isolated in-memory lost-update and deadlock demos |
| `backend/main.py`, `models.py` | FastAPI gateway + request models (also serves the frontend) |
| `backend/tcp_client.py` | TCP client library + standalone console ATM |
| `scripts/init_database.py` | Creates the DB and sample customers |
| `scripts/simulate_atms.py` | Runs 3 ATMs at once and verifies balances |
| `tests/` | Automated functional and concurrency tests |

## 4. Prerequisites and installation (Windows)
Install Python 3.9+ (tick *Add Python to PATH*). Then, in the project folder:
```
python -m venv venv
venv\Scripts\activate
pip install -r backend\requirements.txt
```

## 5. Database initialization
```
python scripts\init_database.py            (use --reset to start fresh)
```
(The TCP server also creates the database automatically if `bank.db` does not exist.)

## 6. Run the system (two terminals, each with the venv activated)
**Terminal 1 — TCP bank server**
```
cd backend
python tcp_server.py
```
(`--host 0.0.0.0` lets ATM clients on other computers connect.)

**Terminal 2 — FastAPI gateway**
```
cd backend
uvicorn main:app --port 8000
```
**Browser:** open http://127.0.0.1:8000 (login page). Admin: http://127.0.0.1:8000/admin.html — key `admin123`
(change with `set ADMIN_KEY=yourkey` **before starting both** the server and the gateway).
Concurrency lab: http://127.0.0.1:8000/concurrency.html

## 7. Sample credentials
| Account | PIN | Opening balance | Customer |
|---|---|---|---|
| 1001 | 1234 | Rs. 50,000 | Demo Customer 1 |
| 1002 | 2345 | Rs. 30,000 | Demo Customer 2 |
| 1003 | 3456 | Rs. 20,000 | Demo Customer 3 |
| 1004 | 4567 | Rs. 10,000 | Demo Customer |

Amounts are whole rupees (1 – 1,000,000 per transaction).

## 8. Running multiple ATM clients
* **Browser ATMs:** open 3 tabs of the login page. Each tab is assigned a `WEB-xxxx` ATM ID.
  Log all three into the same account (e.g. 1001) and watch the admin dashboard.
* **Console ATMs (direct TCP):** open 3 more terminals: `python backend\tcp_client.py --atm-id ATM-1` (then `ATM-2`, `ATM-3`).
* **Automatic 3-ATM stress test:** `python scripts\simulate_atms.py` — three simultaneous TCP ATMs (two on the same account,
  one transferring in the opposite direction). It prints PASS if balances are unchanged and nothing deadlocked.

## 9. Demonstrations
Open the **Concurrency Demo** page (or call the API):
1. **Lost update, no locks** (button 1): balance Rs. 10,000, ATM-1 withdraws 2,000 and ATM-2 withdraws 3,000. Both read 10,000
   before either writes, so the final balance is 7,000 or 8,000 instead of **5,000**.
2. **Same test with locks:** the second ATM must wait, reads the updated balance, and the final balance is exactly **5,000**.
3. **Deadlock prevention** (button 2): ATM-1 does 1001→1002 while ATM-2 does 1002→1001.
   *Unordered* locking deadlocks (the demo uses a 2 s lock timeout so it never hangs); *ordered* locking
   (ascending account number) completes both transfers.

These demos use in-memory accounts only — the unsafe version can never corrupt `bank.db`.
The real server also proves it: `tests/test_deadlock.py` fires 50 opposite transfers at the live service.

**How the real server stays correct:** `BankService` takes `lock_accounts(...)`, which sorts the account numbers and acquires
each RLock in ascending order, then performs *read balance → check → write balance → log* inside one SQLite transaction
(`BEGIN IMMEDIATE`). Locks are released in a `finally` block, so exceptions cannot leave an account locked.

## 10. Tests
```
python -m pytest tests -v
```
Covers valid/invalid login, PIN hashing, balance, deposit, withdraw, insufficient funds, invalid amounts, transfers, transaction
logging, mini statement, TCP protocol, 3 simultaneous clients, lost-update demo (with/without locks), no-overdraft under
contention, a stalled client not blocking others, lock release on exceptions and deadlock prevention.

## 11. Limitations
* Single bank-server process (locks are in-process, not distributed across machines).
* Amounts are whole rupees; no interest, daily limits or PIN-attempt lockout.
* Sessions are in server memory (lost on restart) and expire after 15 minutes of inactivity.
* Traffic is plain TCP/HTTP (no TLS) — fine for a lab, not for production.
* "Connected ATM" = an open TCP socket, or a request seen in the last 60 s (browser ATMs use short-lived sockets via the gateway).

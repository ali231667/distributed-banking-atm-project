"""Central Bank TCP Server (real Python sockets + thread pool).

* Listens on a TCP port; every ATM connection is handled by a worker thread
  from a ThreadPoolExecutor, so many ATMs are served at the same time and one
  slow/stalled client only blocks its own worker (each socket has a timeout).
* Protocol: newline-delimited JSON  ->  {"action": "...", "atm_id": "...", ...}
* All shared banking state and locking live in BankService (bank_service.py).

Run:  python tcp_server.py [--host 127.0.0.1] [--port 9000]
"""
import argparse
import hmac
import json
import os
import re
import socket
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from bank_service import AUTH_MSG, BankService, clean_atm_id, err, ok
from database import DEFAULT_DB_PATH, init_db

MAX_LINE = 64 * 1024          # reject absurdly long requests
ATM_ACTIVE_SECONDS = 60       # an ATM with no open socket counts as "connected" this long after its last request


class BankTCPServer:
    def __init__(self, host="127.0.0.1", port=9000, service=None, admin_key=None,
                 max_workers=64, idle_timeout=300):
        self.host, self.port = host, port
        self.service = service or BankService()
        self.admin_key = admin_key or os.environ.get("ADMIN_KEY", "admin123")
        self.max_workers = max_workers
        self.idle_timeout = idle_timeout
        self.started_at = None
        self._running = threading.Event()
        self._sock = None
        self._executor = None
        self._conns = set()
        self._conns_lock = threading.Lock()
        self._atms = {}                     # atm_id -> {"connections", "last_seen", "requests"}
        self._atm_lock = threading.Lock()
        self._activity = deque(maxlen=200)  # recent server events for the admin dashboard
        self._activity_lock = threading.Lock()
        self._transaction_events = deque(maxlen=10000)
        self._transaction_lock = threading.Lock()
        self._active_workers = 0
        self._worker_lock = threading.Lock()

    # ---------------- lifecycle ----------------
    def start(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self._sock.listen(128)
        self.port = self._sock.getsockname()[1]      # real port (useful when port=0)
        self._running.set()
        self.started_at = time.time()
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="atm-conn")
        threading.Thread(target=self._accept_loop, name="acceptor", daemon=True).start()
        self._event(f"Server started on {self.host}:{self.port}")

    def _accept_loop(self):
        while self._running.is_set():
            try:
                conn, addr = self._sock.accept()
            except OSError:
                break                                  # listening socket closed -> stop
            self._executor.submit(self._serve_client, conn, addr)

    def stop(self):
        self._running.clear()
        try:
            self._sock.close()
        except OSError:
            pass
        with self._conns_lock:
            for c in list(self._conns):
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                c.close()
            self._conns.clear()
        if self._executor:
            self._executor.shutdown(wait=False, cancel_futures=True)

    # ---------------- bookkeeping ----------------
    def _event(self, text):
        with self._activity_lock:
            self._activity.append({"time": time.strftime("%H:%M:%S"), "event": text})

    def _touch_atm(self, atm_id, new_connection=False, request=False, address=None):
        with self._atm_lock:
            a = self._atms.setdefault(atm_id, {
                "connections": 0,
                "last_seen": 0.0,
                "requests": 0,
                "address": address or "UNKNOWN",
                "connected_since": time.time(),
            })
            a["last_seen"] = time.time()
            if address:
                a["address"] = address
            if new_connection:
                if a["connections"] == 0:
                    a["connected_since"] = time.time()
                a["connections"] += 1
            if request:
                a["requests"] += 1

    def _release_atm(self, atm_id):
        with self._atm_lock:
            if atm_id in self._atms:
                self._atms[atm_id]["connections"] = max(0, self._atms[atm_id]["connections"] - 1)
                self._atms[atm_id]["last_seen"] = time.time()

    def _atm_list(self):
        now = time.time()
        with self._atm_lock:
            out = []
            for atm_id, a in sorted(self._atms.items()):
                connected = a["connections"] > 0 or now - a["last_seen"] <= ATM_ACTIVE_SECONDS
                out.append({"atm_id": atm_id, "connected": connected, "open_sockets": a["connections"],
                                "requests": a["requests"], "address": a["address"],
                                "connected_since": time.strftime("%H:%M:%S", time.localtime(a["connected_since"])),
                                "last_seen": time.strftime("%H:%M:%S", time.localtime(a["last_seen"]))})
            return out

    # ---------------- per-connection thread ----------------
    def _serve_client(self, conn, addr):
        with self._worker_lock:
            self._active_workers += 1
        conn.settimeout(self.idle_timeout)             # a silent client cannot hold a worker forever
        with self._conns_lock:
            self._conns.add(conn)
        registered = set()                             # ATM ids that opened this socket
        try:
            f = conn.makefile("rwb")
            while self._running.is_set():
                line = f.readline(MAX_LINE + 1)
                if not line:
                    break                              # client closed the connection
                if len(line) > MAX_LINE:
                    self._send(f, err("Request too large.", "VALIDATION"))
                    break
                try:
                    msg = json.loads(line)
                    if not isinstance(msg, dict):
                        raise ValueError
                except ValueError:
                    self._send(f, err("Malformed JSON request.", "VALIDATION"))
                    continue
                action = str(msg.get("action", ""))
                if not action.startswith("admin_"):
                    atm_id = clean_atm_id(msg.get("atm_id"))
                    if atm_id not in registered:
                        registered.add(atm_id)
                        self._touch_atm(atm_id, new_connection=True, address=f"{addr[0]}:{addr[1]}")
                        self._event(f"{atm_id} connected from {addr[0]}:{addr[1]}")
                    self._touch_atm(atm_id, request=True)
                try:
                    response = self._dispatch(action, msg)
                except Exception as e:                  # never let one bad request kill the thread
                    self._event(f"Internal error in '{action}': {e}")
                    response = err("Internal server error.", "SERVER")
                self._send(f, response)
        except OSError:
            pass                                        # timeout / reset by peer
        finally:
            with self._worker_lock:
                self._active_workers = max(0, self._active_workers - 1)
            for atm_id in registered:
                self._release_atm(atm_id)
                self._event(f"{atm_id} disconnected")
            with self._conns_lock:
                self._conns.discard(conn)
            try:
                conn.close()
            except OSError:
                pass

    @staticmethod
    def _send(f, response):
        f.write((json.dumps(response) + "\n").encode("utf-8"))
        f.flush()

    # ---------------- request routing ----------------
    def _dispatch(self, action, msg):
        s = self.service
        atm_id = clean_atm_id(msg.get("atm_id"))
        token = msg.get("token")
        if action == "ping":
            return ok("pong")
        if action in ("logout", "balance", "deposit", "withdraw", "transfer", "statement"):
            if not s.sessions.matches_atm(token, atm_id):
                return err(AUTH_MSG, "AUTH")
        if action == "login":
            r = s.login(msg.get("account_number"), msg.get("pin"), atm_id)
        elif action == "logout":
            r = s.logout(token)
        elif action == "balance":
            r = s.balance(token, atm_id)
        elif action == "deposit":
            r = s.deposit(token, atm_id, msg.get("amount"))
        elif action == "withdraw":
            r = s.withdraw(token, atm_id, msg.get("amount"))
        elif action == "transfer":
            r = s.transfer(token, atm_id, msg.get("dest_account"), msg.get("amount"))
        elif action == "statement":
            r = s.statement(token, msg.get("limit", 10), atm_id)
        elif action.startswith("admin_"):
            supplied_key = str(msg.get("admin_key", "")).encode("utf-8")
            configured_key = str(self.admin_key).encode("utf-8")
            if not hmac.compare_digest(supplied_key, configured_key):
                return err("Admin authentication failed.", "AUTH")
            if action == "admin_stats":
                now = time.time()
                with self._transaction_lock:
                    recent_transactions = sum(1 for ts in self._transaction_events if now - ts <= 60)
                atms = self._atm_list()
                with self._activity_lock:
                    activity = list(self._activity)[-30:][::-1]
                return ok("Stats", status="ONLINE", uptime_seconds=int(time.time() - self.started_at),
                          atms=atms,
                          connected_atms=sum(1 for a in atms if a["connected"]),
                          active_sessions=s.sessions.active_count(),
                          active_threads=self._active_workers,
                          transactions_per_second=round(recent_transactions / 60.0, 3),
                          locks=s.locks.snapshot(),
                          transactions=s.admin_summary(),
                          activity=activity)
            if action == "admin_transactions":
                limit = msg.get("limit", 50)
                return ok("Transactions", transactions=s.admin_transactions(limit if isinstance(limit, int) and 0 < limit <= 200 else 50))
            return err("Unknown admin action.", "VALIDATION")
        else:
            return err("Unknown action.", "VALIDATION")
        # one line per customer request in the live activity feed (never logs PINs/tokens)
        self._event(f"{atm_id}: {action} -> {'OK' if r['ok'] else 'FAILED'} ({r['message']})")
        if action in ("deposit", "withdraw", "transfer"):
            with self._transaction_lock:
                self._transaction_events.append(time.time())
        return r


def main():
    p = argparse.ArgumentParser(description="Central Bank TCP Server")
    p.add_argument("--host", default=os.environ.get("BANK_TCP_HOST", "127.0.0.1"),
                   help="use 0.0.0.0 to accept ATM clients from other computers")
    p.add_argument("--port", type=int, default=int(os.environ.get("BANK_TCP_PORT", 9000)))
    p.add_argument("--db", default=DEFAULT_DB_PATH)
    a = p.parse_args()
    if not os.path.exists(a.db):
        init_db(a.db, seed=True)
        print(f"Database created with sample data: {a.db}")
    server = BankTCPServer(a.host, a.port, BankService(a.db))
    server.start()
    print(f"Bank TCP server listening on {server.host}:{server.port}  (Ctrl+C to stop)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.stop()


if __name__ == "__main__":
    main()

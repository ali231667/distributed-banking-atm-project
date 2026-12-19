"""TCP client for the bank server (used by the FastAPI gateway AND as a
standalone console ATM).

Protocol: one JSON object per line ("\n"-terminated) in each direction.

Run a console ATM:   python tcp_client.py --atm-id ATM-1
"""
import argparse
import getpass
import json
import socket


class BankConnectionError(Exception):
    """Raised when the bank server cannot be reached or replies badly."""


class BankClient:
    def __init__(self, host="127.0.0.1", port=9000, timeout=10.0):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock = None
        self.file = None

    def connect(self):
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            self.file = self.sock.makefile("rwb")
        except OSError as e:
            self.sock = self.file = None
            raise BankConnectionError(f"Cannot connect to bank server at {self.host}:{self.port} ({e})")

    def close(self):
        for obj in (self.file, self.sock):
            try:
                if obj:
                    obj.close()
            except OSError:
                pass
        self.sock = self.file = None

    def request(self, message: dict) -> dict:
        if self.sock is None:
            self.connect()
        try:
            self.file.write((json.dumps(message) + "\n").encode("utf-8"))
            self.file.flush()
            line = self.file.readline()
            if not line:
                raise BankConnectionError("Bank server closed the connection.")
            return json.loads(line)
        except (OSError, ValueError) as e:
            self.close()
            raise BankConnectionError(f"Communication error with bank server: {e}")

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()


def request_once(host, port, message, timeout=10.0) -> dict:
    """Open a connection, send one request, read one reply, close."""
    with BankClient(host, port, timeout) as c:
        return c.request(message)


# ------------------------- console ATM -------------------------
def _ask_int(prompt):
    return input(prompt).strip()


def run_console_atm(host, port, atm_id):
    print(f"=== Console ATM [{atm_id}] connecting to {host}:{port} ===")
    token = None
    try:
        with BankClient(host, port, timeout=300) as c:
            def call(action, **kw):
                return c.request({"action": action, "atm_id": atm_id, "token": token, **kw})

            while True:
                if token is None:
                    print("\n1) Login   0) Exit")
                    choice = input("> ").strip()
                    if choice == "1":
                        acct = input("Account number: ").strip()
                        pin = getpass.getpass("PIN: ")
                        r = call("login", account_number=acct, pin=pin)
                        print(r["message"])
                        if r["ok"]:
                            token = r["data"]["token"]
                            print(f"Welcome, {r['data']['name']}!")
                    elif choice == "0":
                        break
                    continue
                print("\n1) Balance  2) Deposit  3) Withdraw  4) Transfer  5) Mini statement  6) Logout  0) Exit")
                choice = input("> ").strip()
                if choice == "1":
                    r = call("balance")
                    print(r["message"] if not r["ok"] else f"Balance: Rs. {r['data']['balance']:,}")
                elif choice in ("2", "3"):
                    r = call("deposit" if choice == "2" else "withdraw", amount=_ask_int("Amount (Rs.): "))
                    print(r["message"], f"| New balance: Rs. {r['data']['balance']:,}" if r["ok"] else "")
                elif choice == "4":
                    dest = _ask_int("Destination account: ")
                    r = call("transfer", dest_account=dest, amount=_ask_int("Amount (Rs.): "))
                    print(r["message"], f"| New balance: Rs. {r['data']['balance']:,}" if r["ok"] else "")
                elif choice == "5":
                    r = call("statement")
                    if not r["ok"]:
                        print(r["message"])
                        continue
                    for t in r["data"]["transactions"]:
                        print(f"#{t['txn_id']:<5} {t['timestamp']} {t['atm_id']:<10} {t['txn_type']:<9} "
                              f"Rs.{t['amount']:>8,} {t['direction']:<6} {t['status']}")
                elif choice == "6":
                    call("logout")
                    token = None
                    print("Logged out.")
                elif choice == "0":
                    break
    except BankConnectionError as e:
        print("ERROR:", e)
    except (KeyboardInterrupt, EOFError):
        print("\nBye.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Console ATM client")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--atm-id", default="ATM-1")
    a = p.parse_args()
    run_console_atm(a.host, a.port, a.atm_id)

"""Authentication helpers: PIN hashing and server-side login sessions.

PINs are NEVER stored in plain text. We use PBKDF2-HMAC-SHA256 from Python's
standard library (no extra dependency) with a random salt per account.
"""
import hashlib
import hmac
import secrets
import threading
import time

ITERATIONS = 100_000


def hash_pin(pin: str, salt: bytes = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        _algo, iterations, salt_hex, hash_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt_hex), int(iterations))
        # compare_digest avoids timing attacks
        return hmac.compare_digest(digest.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


# Used to spend the same time on unknown accounts (so attackers cannot tell
# "account does not exist" apart from "wrong PIN" by timing).
DUMMY_HASH = hash_pin("0000")


class SessionManager:
    """Thread-safe store of login sessions (token -> account number).

    Many ATM threads call this at once, so every access is protected by a lock.
    Sessions expire after `ttl` seconds of inactivity.
    """

    def __init__(self, ttl: int = 900):
        self.ttl = ttl
        self._sessions = {}
        self._lock = threading.Lock()

    def create(self, account_number: int, atm_id: str) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[token] = {"account": account_number, "atm_id": atm_id, "last": time.time()}
        return token

    def get_account(self, token):
        if not token or not isinstance(token, str):
            return None
        with self._lock:
            s = self._sessions.get(token)
            if s is None:
                return None
            if time.time() - s["last"] > self.ttl:
                del self._sessions[token]
                return None
            s["last"] = time.time()
            return s["account"]

    def matches_atm(self, token, atm_id):
        if not token or not isinstance(token, str):
            return False
        with self._lock:
            s = self._sessions.get(token)
            if s is None:
                return False
            if time.time() - s["last"] > self.ttl:
                del self._sessions[token]
                return False
            return s["atm_id"] == atm_id

    def delete(self, token) -> bool:
        with self._lock:
            return self._sessions.pop(token, None) is not None

    def active_count(self) -> int:
        now = time.time()
        with self._lock:
            return sum(1 for s in self._sessions.values() if now - s["last"] <= self.ttl)

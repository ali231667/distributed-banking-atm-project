"""FastAPI gateway: HTTP (browser) <-> TCP (central bank server).

The gateway holds NO banking logic and NO locks. It only translates each HTTP
request into a JSON message, sends it over a TCP socket to tcp_server.py and
returns the reply. Run:  uvicorn main:app --port 8000
"""
import hmac
import os
from pathlib import Path

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from concurrency_demo import run_deadlock_demo, run_lost_update_demo
from models import AmountRequest, LoginRequest, TransferRequest
from tcp_client import BankConnectionError, request_once

TCP_HOST = os.environ.get("BANK_TCP_HOST", "127.0.0.1")
TCP_PORT = int(os.environ.get("BANK_TCP_PORT", 9000))
ADMIN_KEY = os.environ.get("ADMIN_KEY", "admin123")
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Distributed Banking ATM Gateway")


def _token(authorization):
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def call_bank(payload: dict):
    """Forward a request to the TCP bank server and map the reply to an HTTP status."""
    try:
        resp = request_once(TCP_HOST, TCP_PORT, payload, timeout=10)
    except BankConnectionError as e:
        return JSONResponse(status_code=503, content={"ok": False, "message": f"Bank server unavailable: {e}"})
    if resp.get("ok"):
        return resp
    code = resp.get("code")
    status = 401 if code == "AUTH" else 404 if code == "NOTFOUND" else 400
    return JSONResponse(status_code=status, content=resp)


def _admin_check(key):
    if not key:
        return JSONResponse(status_code=401, content={"ok": False, "message": "Invalid admin key."})
    if not hmac.compare_digest(str(key).encode("utf-8"), ADMIN_KEY.encode("utf-8")):
        return JSONResponse(status_code=401, content={"ok": False, "message": "Invalid admin key."})
    return None


# ---------------- customer API ----------------
@app.post("/api/login")
def login(body: LoginRequest, x_atm_id: str = Header("WEB-ATM")):
    return call_bank({"action": "login", "atm_id": x_atm_id, "account_number": body.account_number, "pin": body.pin})


@app.post("/api/logout")
def logout(authorization: str = Header(None), x_atm_id: str = Header("WEB-ATM")):
    return call_bank({"action": "logout", "atm_id": x_atm_id, "token": _token(authorization)})


@app.get("/api/balance")
def balance(authorization: str = Header(None), x_atm_id: str = Header("WEB-ATM")):
    return call_bank({"action": "balance", "atm_id": x_atm_id, "token": _token(authorization)})


@app.post("/api/deposit")
def deposit(body: AmountRequest, authorization: str = Header(None), x_atm_id: str = Header("WEB-ATM")):
    return call_bank({"action": "deposit", "atm_id": x_atm_id, "token": _token(authorization), "amount": body.amount})


@app.post("/api/withdraw")
def withdraw(body: AmountRequest, authorization: str = Header(None), x_atm_id: str = Header("WEB-ATM")):
    return call_bank({"action": "withdraw", "atm_id": x_atm_id, "token": _token(authorization), "amount": body.amount})


@app.post("/api/transfer")
def transfer(body: TransferRequest, authorization: str = Header(None), x_atm_id: str = Header("WEB-ATM")):
    return call_bank({"action": "transfer", "atm_id": x_atm_id, "token": _token(authorization),
                      "dest_account": body.dest_account, "amount": body.amount})


@app.get("/api/statement")
def statement(authorization: str = Header(None), x_atm_id: str = Header("WEB-ATM")):
    return call_bank({"action": "statement", "atm_id": x_atm_id, "token": _token(authorization), "limit": 10})


# ---------------- admin API ----------------
@app.post("/api/admin/login")
def admin_login(x_admin_key: str = Header(None)):
    return _admin_check(x_admin_key) or {"ok": True, "message": "Admin authenticated."}


@app.get("/api/admin/stats")
def admin_stats(x_admin_key: str = Header(None)):
    return _admin_check(x_admin_key) or call_bank({"action": "admin_stats", "admin_key": x_admin_key})


@app.get("/api/admin/transactions")
def admin_transactions(x_admin_key: str = Header(None)):
    return _admin_check(x_admin_key) or call_bank({"action": "admin_transactions", "admin_key": x_admin_key, "limit": 50})


# ---------------- concurrency demos (isolated, in-memory, never touch the DB) ----------------
@app.post("/api/demo/lost-update")
def demo_lost_update(use_locks: bool = False):
    return {"ok": True, "data": run_lost_update_demo(use_locks)}


@app.post("/api/demo/deadlock")
def demo_deadlock(ordered: bool = True):
    return {"ok": True, "data": run_deadlock_demo(ordered)}


# ---------------- frontend ----------------
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/login.html")


app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

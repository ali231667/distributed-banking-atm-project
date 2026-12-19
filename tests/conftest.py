import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

from bank_service import BankService  # noqa: E402
from database import init_db  # noqa: E402
from tcp_server import BankTCPServer  # noqa: E402

ADMIN_KEY = "testkey"


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "test_bank.db")
    init_db(path, seed=True)
    return path


@pytest.fixture
def service(db_path):
    return BankService(db_path)


@pytest.fixture
def tcp_server(db_path):
    server = BankTCPServer("127.0.0.1", 0, BankService(db_path), admin_key=ADMIN_KEY)
    server.start()
    yield server
    server.stop()


def login(service, account=1001, pin="1234", atm="ATM-T"):
    r = service.login(str(account), pin, atm)
    assert r["ok"], r
    return r["data"]["token"]


def get_balance(service, account, pin):
    return service.balance(login(service, account, pin))["data"]["balance"]

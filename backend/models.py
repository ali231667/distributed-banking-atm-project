"""Request models for the FastAPI gateway (validation of HTTP bodies)."""
from typing import Any

from pydantic import BaseModel


class LoginRequest(BaseModel):
    account_number: Any
    pin: Any


class AmountRequest(BaseModel):
    # Kept as Any on purpose: the bank server validates and LOGS bad amounts.
    amount: Any


class TransferRequest(BaseModel):
    dest_account: Any
    amount: Any

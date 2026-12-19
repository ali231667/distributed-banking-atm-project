"""Create (or reset) the SQLite database and insert the sample customers.

Usage (from the project root):
    python scripts/init_database.py            # create if missing
    python scripts/init_database.py --reset    # delete and recreate
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from database import DEFAULT_DB_PATH, SAMPLE_CUSTOMERS, init_db  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--reset", action="store_true", help="delete the existing database first")
p.add_argument("--db", default=DEFAULT_DB_PATH)
a = p.parse_args()
path = init_db(a.db, seed=True, reset=a.reset)
print(f"Database ready: {path}\n\nDemo credentials:")
for name, _phone, acct, pin, bal in SAMPLE_CUSTOMERS:
    print(f"  Account {acct}  PIN {pin}  Rs. {bal:>7,}  ({name})")

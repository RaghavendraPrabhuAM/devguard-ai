# The secure version of vulnerable_app.py. Scanners should report nothing high here.
import hashlib
import json
import os
import sqlite3
import subprocess
from urllib.parse import urlparse

import requests
import yaml

API_KEY = os.environ.get("API_KEY", "")
ALLOWED_HOSTS = {"api.example.com"}


def get_user(conn: sqlite3.Connection, user_id: str):
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def ping(host: str) -> int:
    return subprocess.call(["ping", "-c", "1", host])  # noqa: S603,S607


def load_profile(blob: bytes):
    return json.loads(blob)


def load_config(text: str):
    return yaml.safe_load(text)


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(url: str) -> str:
    if urlparse(url).hostname not in ALLOWED_HOSTS:
        raise ValueError("host not allowed")
    return requests.get(url, timeout=5).text


def orders_for(conn, customers):
    marks = ",".join("?" for _ in customers)
    rows = conn.execute(
        f"SELECT customer_id, SUM(total) FROM orders WHERE customer_id IN ({marks}) "  # noqa: S608
        "GROUP BY customer_id",
        tuple(customers),
    )
    return dict(rows.fetchall())

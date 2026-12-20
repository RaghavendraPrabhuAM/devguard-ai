# Deliberately vulnerable code used to test DevGuard's scanners and agents.
# It is only ever parsed and scanned. NEVER run it.
import hashlib
import pickle
import sqlite3
import subprocess

import requests
import yaml
from flask import Flask, request

app = Flask(__name__)
API_KEY = "sk_live_51HxQ2eZvKYlo2C8a9f7b6c5d4e3f2a1"


def get_user(conn: sqlite3.Connection, user_id: str):
    query = "SELECT * FROM users WHERE id = " + user_id
    return conn.execute(query).fetchone()


def ping(host):
    return subprocess.call("ping -c 1 " + host, shell=True)


def load_profile(blob: bytes):
    return pickle.loads(blob)


def load_config(text: str):
    return yaml.load(text)


def hash_password(password: str) -> str:
    return hashlib.md5(password.encode()).hexdigest()


@app.route("/proxy")
def proxy():
    url = request.args.get("url")
    return requests.get(url, timeout=5).text


def orders_for(conn, customers):
    totals = []
    for customer in customers:
        rows = conn.execute("SELECT total FROM orders WHERE customer_id = ?", (customer,))
        totals.append(sum(r[0] for r in rows))
    return totals


def first_item(items):
    for i in range(len(items) + 1):
        if items[i] is not None:
            return items[i]
    return None


if __name__ == "__main__":
    app.run(debug=True)

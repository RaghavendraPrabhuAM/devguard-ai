import os

from flask import request

BASE = "/srv/files"


def download():
    name = request.args.get("name")
    with open(os.path.join(BASE, name), "rb") as fh:
        return fh.read()

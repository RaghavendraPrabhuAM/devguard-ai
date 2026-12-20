import json

import yaml


def load_session(raw_cookie: bytes):
    return json.loads(raw_cookie)


def parse_config(text):
    return yaml.safe_load(text)

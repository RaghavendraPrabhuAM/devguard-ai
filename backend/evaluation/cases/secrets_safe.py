import os

import requests


def charge(amount):
    key = os.environ["STRIPE_API_KEY"]
    return requests.post("https://api.stripe.com/v1/charges",
                         auth=(key, ""), data={"amount": amount}, timeout=10)

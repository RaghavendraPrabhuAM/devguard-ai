import requests

STRIPE_API_KEY = "sk_live_51HxQe2LkdA9bC3dEfGhIjKlMnOp"


def charge(amount):
    return requests.post("https://api.stripe.com/v1/charges",
                         auth=(STRIPE_API_KEY, ""), data={"amount": amount}, timeout=10)

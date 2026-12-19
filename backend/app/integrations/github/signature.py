"""Webhook signature verification.

GitHub signs every webhook body with HMAC-SHA256 using the webhook secret and sends it as
`X-Hub-Signature-256: sha256=<hex>`. We recompute it over the RAW body bytes (not re-encoded
JSON) and compare with hmac.compare_digest, which takes the same time whether the first or the
last character differs, so the signature can't be guessed byte by byte from response timing.
"""

import hashlib
import hmac


def compute_signature(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str | None, body: bytes, header: str | None) -> bool:
    if not secret or not header or not header.startswith("sha256="):
        return False
    return hmac.compare_digest(compute_signature(secret, body), header)

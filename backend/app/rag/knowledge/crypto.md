---
source: OWASP Cheat Sheet Series
title: Cryptographic Storage and Password Storage
url: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
agents: security
cwe: CWE-327, CWE-328, CWE-916, CWE-330
---
## Weak hashes and ciphers
MD5 and SHA-1 are broken for collision resistance and must not be used for signatures, integrity checks of untrusted data or password storage. DES, 3DES, RC4 and ECB mode are weak ciphers or modes. Use SHA-256 or better for integrity, HMAC-SHA256 for message authentication, and an AEAD cipher such as AES-GCM or ChaCha20-Poly1305 through a high-level library (`cryptography`'s Fernet or AESGCM).

## Passwords
Never store passwords with a plain or fast hash (MD5, SHA-*), even with a salt. Use a slow, memory-hard password hash: Argon2id (preferred), scrypt, or bcrypt, with library defaults or stronger. Compare secrets with a constant-time function such as `hmac.compare_digest`.

## Randomness
Use `secrets` (Python) or `crypto.randomBytes`/`crypto.randomUUID` (Node.js) for tokens, password reset links and session ids. The `random` module and `Math.random()` are predictable and are not suitable for security.

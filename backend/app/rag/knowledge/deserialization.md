---
source: OWASP Cheat Sheet Series
title: Deserialization
url: https://cheatsheetseries.owasp.org/cheatsheets/Deserialization_Cheat_Sheet.html
agents: security
cwe: CWE-502
---
## Unsafe deserialisation
Some formats can create arbitrary objects and run code while loading. In Python, `pickle.loads`, `pickle.load`, `shelve`, `dill`, `jsonpickle`, `marshal` and `yaml.load` without `SafeLoader` can execute attacker-controlled code if the bytes come from a user, a network peer, a cache an attacker can write, or an uploaded file. In JavaScript, libraries such as `node-serialize` and `eval`-based parsers have the same problem.

## Safer alternatives
Use data-only formats: JSON (`json.loads`) validated with a schema (Pydantic), or `yaml.safe_load`. If you must exchange Python objects between trusted services, sign the payload with an HMAC and verify it before loading, and never accept pickles from clients. Validate the shape and size of the decoded data before using it.

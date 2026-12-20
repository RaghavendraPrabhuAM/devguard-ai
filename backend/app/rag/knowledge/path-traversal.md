---
source: OWASP
title: Path Traversal
url: https://owasp.org/www-community/attacks/Path_Traversal
agents: security
cwe: CWE-22
---
## The attack
When a file path is built from user input, sequences like `../` or absolute paths let an attacker read or overwrite files outside the intended folder, for example application secrets or `/etc/passwd`. Sinks include `open(os.path.join(base, name))`, `send_file`, `FileResponse`, `fs.readFile(path.join(dir, name))` and archive extraction (zip slip).

## Prevention
Prefer opaque identifiers (look the file up by id in the database). Otherwise resolve the final path and check that it is still inside the base directory: in Python `resolved = (base / name).resolve()` then `resolved.is_relative_to(base.resolve())`; in Node.js compare `path.resolve(base, name)` with `base + path.sep`. Reject absolute paths and names containing NUL bytes. When extracting archives, validate every member path the same way.

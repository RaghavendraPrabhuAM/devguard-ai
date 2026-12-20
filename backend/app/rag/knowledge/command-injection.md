---
source: OWASP Cheat Sheet Series
title: OS Command Injection Defense
url: https://cheatsheetseries.owasp.org/cheatsheets/OS_Command_Injection_Defense_Cheat_Sheet.html
agents: security
cwe: CWE-78
---
## How command injection happens
Passing user input to a shell lets an attacker add shell syntax such as `;`, `&&`, `|`, backticks or `$(...)` and run arbitrary programs with the application's privileges. In Python the risky calls are `os.system`, `os.popen`, `subprocess.*` with `shell=True`, and `commands`/`popen2` in old code. In Node.js the risky calls are `child_process.exec` and `execSync`, which always use a shell.

## Safer patterns
Prefer a library API over running a program at all (for example use `shutil`, `zipfile` or an SDK instead of `tar`/`curl`). When a program must run, pass the arguments as a list without a shell: `subprocess.run(["convert", src, dst], check=True)` in Python or `execFile("convert", [src, dst])` / `spawn` in Node.js. Put `--` before user-supplied file names so they cannot be read as options. Validate values against an allow-list (for example a fixed set of formats) rather than trying to strip dangerous characters.

## If a shell is unavoidable
Quote every interpolated value with `shlex.quote` (Python), keep the command template constant, and run with the least privilege and a minimal environment. Log the full argument list for auditing.

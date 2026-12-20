---
source: CWE
title: Hard-coded Credentials
url: https://cwe.mitre.org/data/definitions/798.html
agents: security
cwe: CWE-798, CWE-259, CWE-321
---
## Why hard-coded secrets are a vulnerability
Passwords, API keys, tokens and private keys written into source code end up in every clone, fork, build artifact and log of the repository, and stay in git history even after the line is deleted. Anyone with read access, including future contributors and leaked backups, gets the credential.

## What to do instead
Load secrets at runtime from environment variables, a `.env` file that is git-ignored, or a secrets manager (AWS Secrets Manager, SSM Parameter Store, Vault). Use a settings layer that fails fast when a required secret is missing in production. Keep example files (`.env.example`) with empty values only.

## If a secret was committed
Treat it as leaked: revoke or rotate it first, then remove it from the code. Rewriting git history alone is not enough because copies may already exist. Enable secret scanning (for example GitHub push protection) to stop it happening again.

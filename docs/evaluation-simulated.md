# DevGuard evaluation

Mode: **simulated (scanners + heuristics)** · 22 files (5 safe)

| Metric | Value |
|---|---|
| True positives | 16 |
| False negatives (missed) | 1 |
| False positives (medium+ security on wrong line/file) | 0 |
| Precision | 1.00 |
| Recall | 0.94 |
| Safe files with a medium+ security finding | 0 of 5 |

## Recall by CWE

| CWE | Found | Missed |
|---|---|---|
| CWE-22 | 1 | 0 |
| CWE-295 | 1 | 0 |
| CWE-328 | 1 | 0 |
| CWE-347 | 1 | 0 |
| CWE-502 | 2 | 0 |
| CWE-639 | 0 | 1 |
| CWE-78 | 3 | 0 |
| CWE-79 | 1 | 0 |
| CWE-798 | 1 | 0 |
| CWE-89 | 3 | 0 |
| CWE-918 | 1 | 0 |
| CWE-95 | 1 | 0 |

## Per file

- ok `sqli_fstring.py`: TP 1, FN 0, FP 0
- ok `sqli_percent.py`: TP 1, FN 0, FP 0
- ok `sqli_safe.py`: TP 0, FN 0, FP 0
- ok `cmd_os_system.py`: TP 1, FN 0, FP 0
- ok `cmd_subprocess.py`: TP 1, FN 0, FP 0
- ok `cmd_safe.py`: TP 0, FN 0, FP 0
- ok `deserialize_pickle.py`: TP 1, FN 0, FP 0
- ok `deserialize_yaml.py`: TP 1, FN 0, FP 0
- ok `deserialize_safe.py`: TP 0, FN 0, FP 0
- ok `ssrf_requests.py`: TP 1, FN 0, FP 0
- ok `path_traversal.py`: TP 1, FN 0, FP 0
- ok `weak_hash.py`: TP 1, FN 0, FP 0
- ok `secrets_hardcoded.py`: TP 1, FN 0, FP 0
- ok `secrets_safe.py`: TP 0, FN 0, FP 0
- ok `jwt_no_verify.py`: TP 1, FN 0, FP 0
- ok `tls_disabled.py`: TP 1, FN 0, FP 0
- ok `eval_input.py`: TP 1, FN 0, FP 0
- CHECK `idor_missing_owner_check.py`: TP 0, FN 1, FP 0
  - missed: CWE-639 line 8
- ok `xss_innerhtml.js`: TP 1, FN 0, FP 0
- ok `sqli_template.js`: TP 1, FN 0, FP 0
- ok `cmd_exec.js`: TP 1, FN 0, FP 0
- ok `js_safe.js`: TP 0, FN 0, FP 0

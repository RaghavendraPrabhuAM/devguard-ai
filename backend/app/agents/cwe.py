"""CWE helpers shared by the verifier and the evaluation benchmark."""

# CWEs that describe the same weakness at different levels of detail (tools disagree on which
# one to use: Bandit calls eval() CWE-78, Semgrep CWE-95, and so on).
EQUIVALENT: list[set[str]] = [
    {"CWE-327", "CWE-328", "CWE-916", "CWE-759"},
    {"CWE-78", "CWE-77"},
    {"CWE-95", "CWE-94"},
    {"CWE-798", "CWE-259", "CWE-321"},
    {"CWE-639", "CWE-284", "CWE-285", "CWE-862", "CWE-863"},
    {"CWE-22", "CWE-23", "CWE-73"},
]
# Catch-all ids that say little about the actual weakness.
GENERIC = {"CWE-20", "CWE-703", "CWE-710", "CWE-664"}


def same_cwe(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    a, b = a.upper(), b.upper()
    return a == b or any(a in group and b in group for group in EQUIVALENT)


def is_generic(cwe: str | None) -> bool:
    return bool(cwe) and cwe.upper() in GENERIC

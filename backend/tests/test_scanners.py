"""Phase 4 tests: Tree-sitter structure, duplicates, sandbox paths, scanner parsing, and
(marked integration) real Semgrep + Bandit runs on vulnerable and safe fixtures."""

import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.models.enums import Severity
from app.scanners import run_static_analysis
from app.scanners.duplicates import SourceFile, find_duplicates
from app.scanners.models import ScannerFinding
from app.scanners.sandbox import UnsafePath, safe_relative_path, workspace
from app.scanners.tools import parse_bandit, parse_semgrep
from app.scanners.treesitter import analyse_source, classify_call
from app.services.pr_context import ChangedFile

FIXTURES = Path(__file__).parent / "fixtures"
VULN_PY = (FIXTURES / "vulnerable_app.py").read_text(encoding="utf-8")
SAFE_PY = (FIXTURES / "safe_app.py").read_text(encoding="utf-8")
VULN_JS = (FIXTURES / "vulnerable_api.js").read_text(encoding="utf-8")


def _file(path: str, content: str, language: str) -> ChangedFile:
    lines = set(range(1, content.count("\n") + 2))  # whole file is "added"
    return ChangedFile(path=path, status="added", language=language, patch="@@", content=content,
                       added_lines=lines, commentable_lines=lines)  # fmt: skip


# ---------------------------------------------------------------- tree-sitter
def test_python_functions_complexity_and_n_plus_one():
    s = analyse_source("app.py", "python", VULN_PY, changed_lines={18})
    by_name = {f.name: f for f in s.functions}
    assert {"get_user", "ping", "orders_for", "first_item", "proxy"} <= by_name.keys()
    assert by_name["get_user"].params == ["conn", "user_id"]
    assert by_name["get_user"].changed is True and by_name["ping"].changed is False
    orders = by_name["orders_for"]
    assert orders.max_loop_depth >= 1
    db_calls = [c for c in orders.calls_in_loops if c.kind == "db"]
    assert db_calls and db_calls[0].name == "conn.execute"  # the N+1 query
    assert by_name["first_item"].complexity >= 3  # for + if
    assert any("import pickle" in i for i in s.imports)
    assert not s.parse_error


def test_javascript_arrow_function_names_and_foreach_loops():
    s = analyse_source("api.js", "javascript", VULN_JS)
    names = {f.name for f in s.functions}
    assert {"findUser", "convert", "render", "loadAll"} <= names
    load_all = next(f for f in s.functions if f.name == "loadAll")
    assert any(c.kind == "db" for c in load_all.calls_in_loops)  # query inside forEach


def test_typescript_parses():
    s = analyse_source("a.ts", "typescript", "export function add(a: number, b: number) {\n"
                       "  return a > b ? a : b;\n}\n")  # fmt: skip
    assert s.functions[0].name == "add" and s.functions[0].complexity == 2


def test_unsupported_language_is_empty():
    assert analyse_source("x.go", "go", "package main").functions == []


@pytest.mark.parametrize(
    ("name", "kind"),
    [("cursor.execute", "db"), ("session.scalars", "db"), ("User.objects.filter", "db"),
     ("requests.get", "http"), ("fetch", "http"), ("open", "io"), ("items.append", "other"),
     ("settings.get", "other")],
)  # fmt: skip
def test_call_classification(name, kind):
    assert classify_call(name) == kind


# ---------------------------------------------------------------- duplicates
def test_duplicate_blocks_only_reported_when_new():
    block = "\n".join(
        f"    total_{i} = compute_value(order, item_{i}, discount_rate)" for i in range(8)
    )
    a = SourceFile("a.py", f"def a():\n{block}\n", changed_lines=set())
    b = SourceFile("b.py", f"def b():\n{block}\n", changed_lines={3})
    dups = find_duplicates([a, b])
    assert dups and dups[0].file_a == "b.py" and dups[0].file_b == "a.py"
    assert find_duplicates([a, SourceFile("c.py", f"def c():\n{block}\n", set())]) == []


# ---------------------------------------------------------------- sandbox paths
@pytest.mark.parametrize(
    "bad", ["../etc/passwd", "/abs/path.py", "a/../../x.py", "C:/win.py", "a\\b.py", "a\x00.py", ""]
)
def test_unsafe_paths_rejected(bad):
    with pytest.raises(UnsafePath):
        safe_relative_path(bad)


def test_workspace_is_created_and_removed():
    with workspace({"pkg/mod.py": "x = 1\n"}) as ws:
        assert (ws / "pkg" / "mod.py").read_text() == "x = 1\n"
    assert not ws.exists()


# ---------------------------------------------------------------- output parsing
def test_parse_semgrep_json():
    out = json.dumps({"results": [{
        "check_id": "app.scanners.rules.python-eval-exec", "path": "/src/app/x.py",
        "start": {"line": 3}, "end": {"line": 3},
        "extra": {"severity": "ERROR", "message": "eval", "lines": "eval(x)",
                  "metadata": {"cwe": ["CWE-95: Eval Injection"], "confidence": "MEDIUM"}},
    }]})  # fmt: skip
    [f] = parse_semgrep(out)
    assert (f.tool, f.rule_id, f.file_path, f.severity, f.cwe) == (
        "semgrep",
        "python-eval-exec",
        "app/x.py",
        Severity.high,
        "CWE-95",
    )


def test_semgrep_rule_errors_fail_the_scan_instead_of_passing_silently():
    from app.scanners.tools import ScannerConfigError

    out = json.dumps({"results": [], "errors": [{"level": "error", "type": ["Rule parse error"],
                                                  "message": "Invalid YAML"}]})  # fmt: skip
    with pytest.raises(ScannerConfigError):
        parse_semgrep(out)


def test_bundled_semgrep_rules_are_valid_yaml():
    import yaml

    from app.scanners.sandbox import RULES_DIR

    rules = yaml.safe_load((RULES_DIR / "devguard.yml").read_text(encoding="utf-8"))["rules"]
    assert len(rules) >= 15
    assert all(r["metadata"]["cwe"].startswith("CWE-") for r in rules)


def test_parse_bandit_json():
    out = json.dumps({"results": [{
        "test_id": "B301", "test_name": "pickle", "filename": ".\\app\\x.py", "line_number": 9,
        "line_range": [9, 10], "issue_severity": "MEDIUM", "issue_confidence": "HIGH",
        "issue_text": "Pickle", "issue_cwe": {"id": 502}, "code": "pickle.loads(b)",
    }]})  # fmt: skip
    [f] = parse_bandit(out)
    assert (f.rule_id, f.file_path, f.end_line, f.cwe, f.confidence) == (
        "B301:pickle",
        "app/x.py",
        10,
        "CWE-502",
        "high",
    )


def test_garbage_scanner_output_is_a_failed_run_not_a_crash(monkeypatch, tmp_path):
    from app.scanners import tools
    from app.scanners.sandbox import ToolResult

    monkeypatch.setattr(tools, "run_tool", lambda *a, **k: ToolResult(2, "not json", "boom", 5))
    findings, run = tools.run_scanner("bandit", Settings(), "local", tmp_path)
    assert findings == [] and run.status == "failed" and run.detail == "boom"


def test_mode_off_skips_external_scanners():
    result = run_static_analysis([_file("a.py", VULN_PY, "python")], Settings(scanner_mode="off"))
    assert {r.tool: r.status for r in result.runs} == {
        "tree-sitter": "ok", "semgrep": "skipped", "bandit": "skipped"
    }  # fmt: skip
    assert result.structures and not result.findings


def test_dedupe_keeps_highest_severity():
    from app.scanners import _dedupe

    common = {"file_path": "a.py", "start_line": 5, "end_line": 5, "cwe": "CWE-89", "message": "m"}
    low = ScannerFinding(tool="bandit", rule_id="B608", severity=Severity.medium, **common)
    high = ScannerFinding(tool="semgrep", rule_id="sqli", severity=Severity.high, **common)
    [kept] = _dedupe([low, high])
    assert kept.tool == "semgrep" and "also reported by bandit" in kept.message


# ---------------------------------------------------------------- real scanners
@pytest.mark.integration
@pytest.mark.parametrize("mode", ["local", "docker"])
def test_real_scanners_find_known_vulnerabilities(mode):
    from app.scanners.sandbox import docker_available

    settings = Settings(scanner_mode=mode)
    if mode == "docker" and not docker_available(settings.scanner_image):
        pytest.skip("scanner image not built (docker build -t devguard-scanner:1 ...)")
    files = [
        _file("app/vulnerable_app.py", VULN_PY, "python"),
        _file("web/vulnerable_api.js", VULN_JS, "javascript"),
    ]
    result = run_static_analysis(files, settings)
    runs = {r.tool: r for r in result.runs}
    assert runs["semgrep"].status == "ok", runs["semgrep"].detail
    assert runs["bandit"].status == "ok", runs["bandit"].detail

    py = {f.cwe for f in result.findings if f.file_path == "app/vulnerable_app.py"}
    js = {f.cwe for f in result.findings if f.file_path == "web/vulnerable_api.js"}
    assert {"CWE-89", "CWE-78", "CWE-502", "CWE-798", "CWE-918"} <= py
    assert {"CWE-89", "CWE-78", "CWE-79", "CWE-798"} <= js
    assert all(f.in_diff for f in result.findings)


@pytest.mark.integration
def test_real_scanners_quiet_on_safe_code():
    result = run_static_analysis([_file("app/safe_app.py", SAFE_PY, "python")],
                                 Settings(scanner_mode="local"))  # fmt: skip
    serious = [f for f in result.findings if f.severity.rank >= Severity.high.rank]
    assert serious == [], [(f.rule_id, f.start_line) for f in serious]

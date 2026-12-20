"""Phase 9: accuracy guard. Fails if a change makes DevGuard miss known vulnerabilities or
start flagging the safe versions. Slow (Semgrep runs per file), so it has its own marker:

    pytest -m benchmark
"""

import pytest

from app.core.config import Settings
from evaluation.run import evaluate

pytestmark = pytest.mark.benchmark


def test_benchmark_precision_and_recall():
    results, simulated = evaluate(Settings(scanner_mode="local"), use_llm=False)
    assert simulated
    tp = sum(len(r.tp) for r in results)
    fn = sum(len(r.fn) for r in results)
    fp = sum(len(r.fp) for r in results)
    assert tp / (tp + fn) >= 0.9, [x for r in results for x in r.fn]
    assert tp / (tp + fp) >= 0.9, [x for r in results for x in r.fp]
    assert not [r.name for r in results if not r.expected and r.fp]  # safe files stay clean

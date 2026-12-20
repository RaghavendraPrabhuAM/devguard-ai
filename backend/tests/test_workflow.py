"""Phase 6: the LangGraph review workflow, checkpoint resume and publishing."""

import uuid

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

from app.api.v1.reviews import get_publish_client_factory
from app.models import FindingStatus, ReviewRun, ReviewStatus
from app.services.review_runner import run_review
from tests.github_fakes import FakeGitHub
from tests.test_github_flow import SETTINGS, _install, _post, _pr_event, queued  # noqa: F401

pytestmark = pytest.mark.integration

PARALLEL = {"bug_agent", "security_agent", "quality_agent", "performance_agent", "test_agent"}


class Crash(BaseException):
    """Stands in for the worker process dying (not caught by `except Exception`)."""


def _new_run(api, delivery: str) -> str:
    _install(api)
    return _post(api, "pull_request", _pr_event(), delivery).json()["review_run_id"]


def _run(db, run_id, fake, saver, steps, **kw):
    def on_node(name: str) -> None:
        steps.append(name)
        print("node:", name, flush=True)
        if kw.get("crash_at") == name and not kw.get("crashed"):
            kw["crashed"] = True
            raise Crash(name)

    return run_review(run_id, session_factory=lambda: db, client_factory=fake.client_factory(),
                      settings=SETTINGS, checkpointer=saver, on_node=on_node)  # fmt: skip


def test_graph_runs_every_node_and_agents_in_parallel(api, queued, db):  # noqa: F811
    run_id = _new_run(api, "wf-1")
    steps: list[str] = []
    assert _run(db, run_id, FakeGitHub(), InMemorySaver(), steps) == "completed"
    assert steps[:5] == ["receive_pr", "fetch_context", "parse_code", "run_scanners",
                         "retrieve_guidance"]  # fmt: skip
    assert set(steps[5:10]) == PARALLEL  # one superstep, any order
    assert steps[10:] == ["aggregate", "verify", "generate_report", "store_results"]
    run = db.get(ReviewRun, uuid.UUID(run_id))
    agents = {e.agent_name for e in run.agent_executions}
    assert {"bug", "security", "quality", "performance", "tests", "verification"} <= agents
    assert run.summary["simulated"] is True and "Simulated mode" in run.report_markdown


def test_no_reviewable_files_skips_agents(api, queued, db):  # noqa: F811
    run_id = _new_run(api, "wf-2")
    steps: list[str] = []
    fake = FakeGitHub(files={"README.md": "# hi\n"})
    assert _run(db, run_id, fake, InMemorySaver(), steps) == "completed"
    assert not PARALLEL & set(steps)
    assert "nothing to review" in db.get(ReviewRun, uuid.UUID(run_id)).report_markdown


def test_crashed_worker_resumes_from_checkpoint(api, queued, db):  # noqa: F811
    run_id = _new_run(api, "wf-3")
    saver, fake = InMemorySaver(), FakeGitHub()
    steps: list[str] = []
    with pytest.raises(Crash):
        _run(db, run_id, fake, saver, steps, crash_at="verify")
    run = db.get(ReviewRun, uuid.UUID(run_id))
    db.refresh(run)
    assert run.status == ReviewStatus.running  # the "process" died mid-review
    github_calls = len(fake.requests)

    resumed: list[str] = []
    assert _run(db, run_id, fake, saver, resumed) == "completed"
    assert resumed[0] == "verify"  # picked up at the node that crashed
    assert not PARALLEL & set(resumed)  # agents (LLM spend) are not repeated
    assert len(fake.requests) == github_calls  # nor are GitHub fetches


def _completed_run(api, db, delivery):
    run_id = _new_run(api, delivery)
    assert _run(db, run_id, FakeGitHub(), InMemorySaver(), []) == "completed"
    run = db.scalar(select(ReviewRun).where(ReviewRun.delivery_id == delivery))
    return run


def test_publish_posts_only_approved_findings(api, queued, db, auth_headers, monkeypatch):  # noqa: F811
    from app.core.config import Settings, get_settings

    settings = SETTINGS.model_copy(update={"github_app_id": "1",
                                          "github_private_key": "unused"})  # fmt: skip
    monkeypatch.setattr(Settings, "github_app_configured", property(lambda s: True))
    api.app.dependency_overrides[get_settings] = lambda: settings
    fake = FakeGitHub()
    api.app.dependency_overrides[get_publish_client_factory] = fake.client_factory

    run = _completed_run(api, db, "wf-4")
    finding = next(f for f in run.findings if f.cwe_id == "CWE-89")
    url = f"/api/v1/reviews/{run.id}/publish"

    # the webhook-created repo has no owner yet; give it to the signed-in test user
    me = api.get("/api/v1/auth/me", headers=auth_headers).json()
    run.pull_request.repository.owner_user_id = uuid.UUID(me["id"])
    db.flush()

    # not approved yet -> refused, nothing sent
    r = api.post(url, json={"finding_ids": [str(finding.id)]}, headers=auth_headers)
    assert r.status_code == 409 and "approved" in r.json()["detail"]
    assert fake.reviews_posted == []

    finding.title = "SQL injection, ping @admins"
    finding.status = FindingStatus.approved
    db.flush()
    r = api.post(url, json={"finding_ids": [str(finding.id)]}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["published"] == 1
    posted = fake.reviews_posted[0]
    assert posted["event"] == "COMMENT" and posted["commit_id"] == run.head_sha
    text = posted["body"] + "".join(c["body"] for c in posted.get("comments", []))
    assert "@admins" not in text and "@\u200badmins" in text
    db.refresh(finding)
    assert finding.status == FindingStatus.published

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, Timestamps, UUIDPrimaryKey
from app.models.enums import (
    AgentStatus,
    FindingCategory,
    FindingStatus,
    ReviewStatus,
    ReviewTrigger,
    Severity,
)


def _enum(cls: type, name: str) -> Enum:
    return Enum(cls, name=name, native_enum=False, length=20, validate_strings=True)


class ReviewRun(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "review_runs"

    pull_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pull_requests.id", ondelete="CASCADE"), index=True, nullable=False
    )
    head_sha: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[ReviewStatus] = mapped_column(
        _enum(ReviewStatus, "review_status"), default=ReviewStatus.queued, index=True
    )
    trigger: Mapped[ReviewTrigger] = mapped_column(
        _enum(ReviewTrigger, "review_trigger"), default=ReviewTrigger.manual
    )
    # X-GitHub-Delivery header: a unique id per webhook delivery, used to drop duplicates.
    delivery_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    current_step: Mapped[str | None] = mapped_column(String(50))  # for live progress in the UI
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    report_markdown: Mapped[str | None] = mapped_column(Text)

    pull_request: Mapped["PullRequest"] = relationship(back_populates="review_runs")  # noqa: F821
    agent_executions: Mapped[list["AgentExecution"]] = relationship(
        back_populates="review_run", cascade="all, delete-orphan"
    )
    findings: Mapped[list["Finding"]] = relationship(
        back_populates="review_run", cascade="all, delete-orphan"
    )
    test_suggestions: Mapped[list["TestSuggestion"]] = relationship(
        back_populates="review_run", cascade="all, delete-orphan"
    )

    @property
    def repository_full_name(self) -> str | None:
        return self.pull_request.repository.full_name if self.pull_request else None

    @property
    def pr_number(self) -> int | None:
        return self.pull_request.number if self.pull_request else None

    @property
    def pr_title(self) -> str | None:
        return self.pull_request.title if self.pull_request else None

    @property
    def pr_url(self) -> str | None:
        return self.pull_request.html_url if self.pull_request else None



class AgentExecution(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "agent_executions"

    review_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    agent_name: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[AgentStatus] = mapped_column(
        _enum(AgentStatus, "agent_status"), default=AgentStatus.pending
    )
    model: Mapped[str | None] = mapped_column(String(100))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)

    review_run: Mapped[ReviewRun] = relationship(back_populates="agent_executions")


class Finding(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "findings"

    review_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    agent: Mapped[str] = mapped_column(String(50), nullable=False)
    category: Mapped[FindingCategory] = mapped_column(_enum(FindingCategory, "finding_category"))
    severity: Mapped[Severity] = mapped_column(_enum(Severity, "severity"), index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    code_snippet: Mapped[str | None] = mapped_column(Text)
    suggested_fix: Mapped[str | None] = mapped_column(Text)
    cwe_id: Mapped[str | None] = mapped_column(String(20))
    scanner_rule_id: Mapped[str | None] = mapped_column(String(200))
    # Evidence: scanner hits, reasoning, RAG citations. Kept as JSON so the shape can grow.
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    references: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    status: Mapped[FindingStatus] = mapped_column(
        _enum(FindingStatus, "finding_status"), default=FindingStatus.open, index=True
    )
    fingerprint: Mapped[str | None] = mapped_column(String(64), index=True)
    github_comment_id: Mapped[int | None] = mapped_column(BigInteger)  # ids exceed 2^31

    review_run: Mapped[ReviewRun] = relationship(back_populates="findings")


class TestSuggestion(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "test_suggestions"
    __test__ = False  # stop pytest trying to collect this class

    review_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    target_function: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    test_code: Mapped[str] = mapped_column(Text, nullable=False)  # NEVER executed automatically
    framework: Mapped[str] = mapped_column(String(30), default="pytest")

    review_run: Mapped[ReviewRun] = relationship(back_populates="test_suggestions")

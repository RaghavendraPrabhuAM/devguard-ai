"""Pydantic request/response schemas (the API contract). ORM models never leave the API
directly; they are converted to these, so internal columns like hashed_password can't leak."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.enums import (
    AgentStatus,
    FindingCategory,
    FindingStatus,
    ReviewStatus,
    ReviewTrigger,
    Severity,
)


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth ----------
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    name: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int


class UserOut(ORMModel):
    id: uuid.UUID
    email: str | None
    name: str | None
    github_login: str | None
    avatar_url: str | None
    created_at: datetime


# ---------- repositories ----------
class RepositoryCreate(BaseModel):
    full_name: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
    default_branch: str = Field(default="main", max_length=100)
    private: bool = False


class RepositoryUpdate(BaseModel):
    is_active: bool | None = None
    auto_review: bool | None = None


class RepositoryOut(ORMModel):
    id: uuid.UUID
    full_name: str
    default_branch: str
    private: bool
    is_active: bool
    auto_review: bool
    github_repo_id: int | None
    created_at: datetime


# ---------- pull requests ----------
class PullRequestOut(ORMModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    number: int
    title: str
    author_login: str | None
    state: str
    head_sha: str | None
    head_ref: str | None
    base_ref: str | None
    html_url: str | None
    updated_at: datetime


# ---------- reviews ----------
class AgentExecutionOut(ORMModel):
    agent_name: str
    status: AgentStatus
    model: str | None
    input_tokens: int
    output_tokens: int
    latency_ms: int
    attempts: int
    error: str | None


class FindingOut(ORMModel):
    id: uuid.UUID
    agent: str
    category: FindingCategory
    severity: Severity
    title: str
    description: str
    file_path: str
    start_line: int
    end_line: int
    code_snippet: str | None
    suggested_fix: str | None
    cwe_id: str | None
    scanner_rule_id: str | None
    evidence: dict[str, Any]
    references: list[dict[str, Any]]
    confidence: float
    status: FindingStatus


class FindingStatusUpdate(BaseModel):
    status: FindingStatus

    @field_validator("status")
    @classmethod
    def _not_published(cls, v: FindingStatus) -> FindingStatus:
        # "published" is set only by the publish endpoint, after GitHub accepts the comment.
        if v == FindingStatus.published:
            raise ValueError("use the publish endpoint to publish findings")
        return v


class TestSuggestionOut(ORMModel):
    __test__ = False
    id: uuid.UUID
    file_path: str
    target_function: str | None
    description: str
    test_code: str
    framework: str


class ReviewRunOut(ORMModel):
    id: uuid.UUID
    pull_request_id: uuid.UUID
    head_sha: str | None
    status: ReviewStatus
    trigger: ReviewTrigger
    current_step: str | None
    started_at: datetime | None
    completed_at: datetime | None
    error: str | None
    summary: dict[str, Any]
    created_at: datetime
    # Denormalised for lists and headers (from the pull request; loaded eagerly)
    repository_full_name: str | None = None
    pr_number: int | None = None
    pr_title: str | None = None
    pr_url: str | None = None


class ReviewRunDetail(ReviewRunOut):
    report_markdown: str | None
    agent_executions: list[AgentExecutionOut]
    findings: list[FindingOut]
    test_suggestions: list[TestSuggestionOut]


class AuditLogOut(ORMModel):
    id: uuid.UUID
    actor_label: str
    action: str
    target_type: str | None
    target_id: str | None
    details: dict[str, Any]
    created_at: datetime


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int

"""All ORM models. Importing this package registers every table on Base.metadata,
which Alembic autogenerate relies on."""

from app.models.audit import EMBEDDING_DIM, AuditLog, RagChunk, RagDocument
from app.models.enums import (
    AgentStatus,
    FindingCategory,
    FindingStatus,
    ReviewStatus,
    ReviewTrigger,
    Severity,
)
from app.models.repository import PullRequest, Repository
from app.models.review import AgentExecution, Finding, ReviewRun, TestSuggestion
from app.models.user import GitHubInstallation, User

__all__ = [
    "EMBEDDING_DIM",
    "AgentExecution",
    "AgentStatus",
    "AuditLog",
    "Finding",
    "FindingCategory",
    "FindingStatus",
    "GitHubInstallation",
    "PullRequest",
    "RagChunk",
    "RagDocument",
    "Repository",
    "ReviewRun",
    "ReviewStatus",
    "ReviewTrigger",
    "Severity",
    "TestSuggestion",
    "User",
]

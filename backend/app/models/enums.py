"""String enums shared by models, schemas and agents.

Stored as VARCHAR + CHECK constraint (native_enum=False), so adding a value later is a
simple migration instead of an ALTER TYPE.
"""

from enum import StrEnum


class ReviewStatus(StrEnum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class ReviewTrigger(StrEnum):
    webhook = "webhook"
    manual = "manual"


class AgentStatus(StrEnum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    skipped = "skipped"


class FindingCategory(StrEnum):
    bug = "bug"
    security = "security"
    quality = "quality"
    performance = "performance"


class Severity(StrEnum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"
    info = "info"

    @property
    def rank(self) -> int:
        return ["info", "low", "medium", "high", "critical"].index(self.value)


class FindingStatus(StrEnum):
    open = "open"  # produced by the review, waiting for a human
    approved = "approved"  # human selected it for publishing
    dismissed = "dismissed"  # human rejected it (false positive / won't fix)
    published = "published"  # posted to GitHub as a review comment

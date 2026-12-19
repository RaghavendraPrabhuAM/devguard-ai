import uuid

from sqlalchemy import BigInteger, Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, Timestamps, UUIDPrimaryKey


class User(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "users"

    # A user signs in either with email+password (local dev) or with GitHub OAuth (Phase 3).
    email: Mapped[str | None] = mapped_column(String(320), unique=True, index=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255))
    github_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, index=True)
    github_login: Mapped[str | None] = mapped_column(String(100))
    name: Mapped[str | None] = mapped_column(String(200))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    installations: Mapped[list["GitHubInstallation"]] = relationship(back_populates="user")
    repositories: Mapped[list["Repository"]] = relationship(back_populates="owner")  # noqa: F821


class GitHubInstallation(UUIDPrimaryKey, Timestamps, Base):
    """One installation of the DevGuard GitHub App on a user or organisation account.

    We store the installation_id only. Short-lived installation tokens are minted on demand
    from the App's private key, so no long-lived GitHub token is ever stored.
    """

    __tablename__ = "github_installations"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    installation_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    account_login: Mapped[str] = mapped_column(String(100), nullable=False)
    account_type: Mapped[str] = mapped_column(String(20), default="User")
    # GitHub user id of whoever installed the App; links the installation to them at sign-in.
    installed_by_github_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    suspended: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    user: Mapped[User | None] = relationship(back_populates="installations")
    repositories: Mapped[list["Repository"]] = relationship(  # noqa: F821
        back_populates="installation"
    )

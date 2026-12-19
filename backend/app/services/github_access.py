"""Pick the right GitHub credentials for a repository."""

from app.core.config import Settings
from app.integrations.github import GitHubClient
from app.models import Repository


def client_for_repository(settings: Settings, repo: Repository, **kwargs) -> GitHubClient:
    """Installation token if the App is installed on the repo, otherwise public access
    (optional GITHUB_TOKEN, else anonymous). Public access only works for public repos."""
    if settings.github_app_configured and repo.installation is not None:
        return GitHubClient.for_installation(settings, repo.installation.installation_id, **kwargs)
    return GitHubClient.for_public_access(settings, **kwargs)

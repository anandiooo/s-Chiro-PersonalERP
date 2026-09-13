"""GitHub integration adapter (Phase 7).

Transport and translation only. Nothing here knows about the database, and no ERP
business logic lives in it (spec 22): a task goes in, an issue comes out.
"""

from infrastructure.github.adapter import GitHubAdapter
from infrastructure.github.client import GitHubClient, GitHubError, IssueRef
from infrastructure.github.router import router as github_router

__all__ = [
    "GitHubAdapter",
    "GitHubClient",
    "GitHubError",
    "IssueRef",
    "github_router",
]

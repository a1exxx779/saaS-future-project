"""A Git repository for tests that are about what is in it, not about how it is read."""

from __future__ import annotations

from contextlib import contextmanager

from app.services.git_repository import RepositoryFiles


def repository(contents: dict[str, str], opened: list | None = None):
    """Stands in for `open_repository`. `opened` gets (address, branch, token) of every time it is used."""

    @contextmanager
    def open_repository(repo_url, branch, auth_token=None, validator_fn=None):
        if opened is not None:
            opened.append((repo_url, branch, auth_token))
        yield RepositoryFiles.of(contents)

    return open_repository

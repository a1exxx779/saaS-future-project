"""A Git repository for tests that are about what is in it, not about how it is read."""

from __future__ import annotations

from contextlib import contextmanager

from app.services.git_repository import RepositoryFiles


def repository(contents: dict[str, str], opened: list | None = None, pushed: list | None = None):
    """Stands in for `open_repository`. `opened` gets (address, branch, token) of every time it is used, `pushed` what is
    pushed: (branch, changes, message, options). An exception put in it beforehand is raised instead."""

    def push(branch, changes, message, options=()):
        if pushed and isinstance(pushed[-1], Exception):
            raise pushed.pop()
        pushed.append((branch, changes, message, list(options)))
        return ""

    @contextmanager
    def open_repository(repo_url, branch, auth_token=None, validator_fn=None):
        if opened is not None:
            opened.append((repo_url, branch, auth_token))
        files = RepositoryFiles.of(contents)
        if pushed is not None:
            files.push = push
        yield files

    return open_repository

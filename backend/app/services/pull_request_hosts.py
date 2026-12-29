"""Opens a pull request (GitLab: a merge request) for a branch ZELQORA pushed (v5 roadmap item 11).

- GitHub: through its API, with the token that pushed the branch.
- GitLab, also one that a company runs itself: the push asks for the merge request with push options, so a token with
  `write_repository` is enough and the API, with its much wider scope, isn't needed. Other servers ignore those options.
- Everywhere else, and when the request can't be opened: the branch is there, and the person gets the link to the page
  where they open it with one click.

Links that come from a server are shown only when they lead to that same server.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Optional
from urllib.parse import quote, urlencode, urlsplit

import httpx

from app.core.egress import safe_sync_http_client
from app.services.git_repository import is_from, is_github, web_address

logger = logging.getLogger(__name__)

API_TIMEOUT_SECONDS = 15
_BY_HAND_HOSTS = ("bitbucket.org", "dev.azure.com")
_MERGE_REQUEST = re.compile(r"/merge_requests/\d+$")
_LINK = re.compile(r"https://[^\s\"'<>]+")


@dataclass(frozen=True)
class PullRequest:
    url: str
    opened: bool  # False: the branch is pushed, and somebody opens the request at `url`


def _page(repo_url: str) -> str:
    return web_address(repo_url).removesuffix(".git")


def _host(repo_url: str) -> str:
    return (urlsplit(web_address(repo_url)).hostname or "").lower()


def opened_by_hand(repo_url: str) -> bool:
    """Whether it is known beforehand that a person opens the request."""
    return _host(repo_url) in _BY_HAND_HOSTS or _host(repo_url).endswith(".visualstudio.com")


def push_options(repo_url: str, base: str, title: str, body: str) -> list[str]:
    """What asks GitLab to open the merge request while the branch is pushed."""
    if is_github(_host(repo_url)) or opened_by_hand(repo_url):
        return []
    # An option can't hold a line break: GitLab reads the two characters \n as one.
    return [
        "merge_request.create",
        f"merge_request.target={base}",
        f"merge_request.title={_one_line(title)}",
        "merge_request.description=" + body.replace("\r", "").replace("\n", "\\n"),
        "merge_request.remove_source_branch",
    ]


def _one_line(text: str) -> str:
    return " ".join(text.split())


def request_for(
    repo_url: str,
    token: str,
    base: str,
    branch: str,
    title: str,
    body: str,
    said: str,
    http_client: Callable[..., Any] = safe_sync_http_client,
) -> PullRequest:
    """The pull request for a branch that was just pushed. `said` is what the Git server answered to the push."""
    host = _host(repo_url)
    if is_github(host):
        url = _open_on_github(repo_url, token, base, branch, title, body, http_client)
        return PullRequest(url, True) if url else PullRequest(_page_to_open(repo_url, base, branch, title, body), False)
    links = [link.rstrip(".,)") for link in _LINK.findall(said) if is_from(link.rstrip(".,)"), repo_url)]
    opened = next((link for link in links if _MERGE_REQUEST.search(link)), None)
    if opened:
        return PullRequest(opened, True)
    if opened_by_hand(repo_url):
        return PullRequest(_page_to_open(repo_url, base, branch, title, body), False)
    return PullRequest(links[0] if links else _page(repo_url), False)


def _page_to_open(repo_url: str, base: str, branch: str, title: str, body: str) -> str:
    """The page where somebody opens the request, filled in as far as the host allows."""
    page, host = _page(repo_url), _host(repo_url)
    if is_github(host):
        return f"{page}/compare/{quote(base)}...{quote(branch)}?{urlencode({'quick_pull': 1, 'title': title, 'body': body})}"
    if host == "bitbucket.org":
        return f"{page}/pull-requests/new?{urlencode({'source': branch, 'dest': base})}"
    return f"{page}/pullrequestcreate?{urlencode({'sourceRef': branch, 'targetRef': base})}"


def _open_on_github(
    repo_url: str, token: str, base: str, branch: str, title: str, body: str, http_client: Callable[..., Any]
) -> Optional[str]:
    """The address of the new pull request, or None when GitHub didn't open it."""
    host = _host(repo_url)
    repository = re.fullmatch(r"/([\w.-]+)/([\w.-]+)", urlsplit(_page(repo_url)).path)
    if not repository:
        return None
    api = f"https://api.{host}/repos/{repository[1]}/{repository[2]}/pulls"
    try:
        with http_client(api, timeout=API_TIMEOUT_SECONDS) as client:
            answer = client.post(
                api,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "ZELQORA",
                },
                json={"title": _one_line(title), "head": branch, "base": base, "body": body},
            )
        number = answer.json().get("number") if answer.status_code == 201 else None
    except (httpx.HTTPError, ValueError, OSError, AttributeError) as exc:
        logger.warning("GitHub couldn't be asked for a pull request: %s", type(exc).__name__)
        return None
    if not isinstance(number, int):
        logger.warning("GitHub didn't open a pull request (HTTP %s)", answer.status_code)
        return None
    return f"{_page(repo_url)}/pull/{number}"

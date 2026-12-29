"""Reads a Git repository over https, from any host, with the `git` program (v5 roadmap item 21).

A branch is fetched without its history and at first without the contents of its files; then only the YAML files come, so
a large repository costs little. Nothing of it is written out as files: contents are read from git's own object store. A
link or a hook in a repository therefore does nothing here.

The address comes from an organization's admin. git may only speak https, follows no redirect, and connects to the address
the egress guard has checked (`http.curloptResolve`), not to one it looked up itself. The access token goes to git through
its environment, never through a command line, and only to the host of the repository.
"""

from __future__ import annotations

import base64
import logging
import os
import posixpath
import re
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Optional
from urllib.parse import urlsplit

from app.core.egress import pinned_curl_resolve, validate_outbound_url
from app.services.secret_masking import mask_text

logger = logging.getLogger(__name__)

LIST_TIMEOUT_SECONDS = 8
READ_TIMEOUT_SECONDS = 25
MAX_FETCH_BYTES = 64 * 1024 * 1024
MAX_FILES_IN_REPOSITORY = 200_000
MAX_FILE_BYTES = 512 * 1024
MAX_FILES_READ = 1000
# A repository with more YAML files than this gets only those asked for, in more round trips.
MAX_FILES_FETCHED_AHEAD = 2000
MAX_READS_AT_ONCE = 4
WAIT_SECONDS = 5
_reading = threading.BoundedSemaphore(MAX_READS_AT_ONCE)

_ALLOWED_PROTOCOL = "https"
_YAML = (".yaml", ".yml")
# How GitHub's access tokens begin. They are of no use to another host, so it doesn't get one.
_GITHUB_TOKENS = ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_")
# What git doesn't allow in a branch name (git check-ref-format).
_NOT_IN_A_BRANCH_NAME = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]|\.\.|//|@\{|^[-/]|[/.]$|(?:^|/)\.|\.lock(?:/|$)|^(?:@|HEAD)$")
# What git needs from the server's environment. It doesn't get the rest, which holds the server's own secrets.
_PASSED_ON = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO", "GIT_EXEC_PATH")


class RepositoryUnreadable(Exception):
    """Why a repository couldn't be read, in words for the person who connected it."""


def web_address(repo_url: str) -> str:
    """The repository's https address, as typed or with the scheme that was left out."""
    clean = (repo_url or "").strip().rstrip("/")
    return clean if not clean or "://" in clean else f"https://{clean}"


def is_github(host: Optional[str]) -> bool:
    name = (host or "").lower()
    return name == "github.com" or name.endswith(".ghe.com")


def is_other_hosts_token(repo_url: str, token: Optional[str]) -> bool:
    """Whether the token is one of GitHub's for a repository that isn't there."""
    return (token or "").strip().startswith(_GITHUB_TOKENS) and not is_github(urlsplit(web_address(repo_url)).hostname)


def is_branch_name(name: str) -> bool:
    return bool(name) and len(name) <= 255 and not _NOT_IN_A_BRANCH_NAME.search(name)


def _git_addresses(repo_url: str) -> list[str]:
    """Where git may find the repository. GitLab and others answer an address without .git with a redirect, which git
    doesn't follow here."""
    url = web_address(repo_url)
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not url or url.endswith(".git") or is_github(host) or host == "bitbucket.org" or "/_git/" in parts.path:
        return [url] if url else []
    return [f"{url}.git", url]


def _token_header(url: str, token: Optional[str]) -> dict[str, str]:
    """The configuration that sends the token to the repository's host, for git's environment."""
    secret = (token or "").strip()
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not secret or parts.scheme != "https" or parts.username or is_other_hosts_token(url, secret):
        return {}
    # GitLab, Azure DevOps and Gitea take any user name with a token; the other two want their own.
    user = "x-access-token" if is_github(host) else "x-token-auth" if host == "bitbucket.org" else "oauth2"
    login = base64.b64encode(f"{user}:{secret}".encode()).decode("ascii")
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"http.https://{parts.netloc.lower()}/.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {login}",
    }


def _environment(url: str, token: Optional[str], home: str) -> dict[str, str]:
    env = {name: os.environ[name] for name in _PASSED_ON if os.environ.get(name)}
    return {
        **env,
        # No configuration but the one given here: not the machine's, nor that of the user the server runs as.
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": home,
        "LC_ALL": "C",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1",
        **_token_header(url, token),
    }


def _command(url: str, *args: str) -> list[str]:
    resolve = pinned_curl_resolve(url)
    options = [
        "http.followRedirects=false",
        "protocol.allow=never",
        f"protocol.{_ALLOWED_PROTOCOL}.allow=always",
        "credential.helper=",
        "gc.auto=0",
        # Without this, git says which commit it has, and the server leaves out that commit's files.
        "fetch.negotiationAlgorithm=noop",
        *([f"http.curloptResolve={resolve}"] if resolve else []),
    ]
    return ["git", *(part for option in options for part in ("-c", option)), *args]


def _first_line(stderr: Any) -> str:
    text = stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else str(stderr or "")
    return ((mask_text(text) or "").strip().splitlines() or [""])[0]


def discover_remote_branches(
    repo_url: str,
    auth_token: Optional[str] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> list[str]:
    """The repository's branches, read with git ls-remote. Empty when they can't be read."""
    for url in _git_addresses(repo_url):
        try:
            validator_fn(url, allow_local_ollama=False)
        except ValueError:
            return []
        try:
            with tempfile.TemporaryDirectory(prefix="zq-git-", ignore_cleanup_errors=True) as home:
                res = subprocess.run(
                    _command(url, "ls-remote", "--heads", "--", url),
                    capture_output=True,
                    text=True,
                    timeout=LIST_TIMEOUT_SECONDS,
                    env=_environment(url, auth_token, home),
                )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Remote Git branch discovery failed (%s)", type(exc).__name__)
            continue
        if res.returncode == 0:
            names = [line.partition("\trefs/heads/")[2].strip() for line in res.stdout.splitlines()]
            return list(dict.fromkeys(name for name in names if name))
        logger.warning("Git couldn't list the branches of a repository (exit status %s): %s", res.returncode, _first_line(res.stderr))
    return []


class RepositoryFiles:
    """The files of one branch: their paths, and the contents of those asked for."""

    def __init__(self, paths: Iterable[str], load: Callable[[list[str]], dict[str, str]]):
        self.paths = set(paths)
        self.folders = {""}
        for path in self.paths:
            parent = posixpath.dirname(path)
            while parent and parent not in self.folders:
                self.folders.add(parent)
                parent = posixpath.dirname(parent)
        self._load = load
        self._texts: dict[str, str] = {}

    @classmethod
    def of(cls, contents: dict[str, str]) -> "RepositoryFiles":
        return cls(contents, lambda paths: {p: contents[p] for p in paths})

    def load(self, paths: Iterable[str]) -> None:
        """Reads these files in one go; `text` alone would read them one by one."""
        wanted = [p for p in dict.fromkeys(paths) if p in self.paths and p not in self._texts]
        if len(self._texts) + len(wanted) > MAX_FILES_READ:
            raise RepositoryUnreadable(f"That folder uses more than {MAX_FILES_READ} files, which is more than ZELQORA compares.")
        if wanted:
            self._texts.update(self._load(wanted))

    def text(self, path: str) -> Optional[str]:
        """A file's contents. None when it doesn't exist or is larger than MAX_FILE_BYTES."""
        self.load([path])
        return self._texts.get(path)

    def yaml_in(self, folder: str) -> list[str]:
        """The YAML files directly in a folder."""
        return sorted(p for p in self.paths if p.endswith(_YAML) and posixpath.dirname(p) == folder)


class _Checkout:
    """A branch in git's object store, in a folder of its own that is deleted afterwards."""

    def __init__(self, folder: str, url: str, token: Optional[str]):
        self.folder, self.url = folder, url
        self.env = _environment(url, token, folder)
        self.deadline = time.monotonic() + READ_TIMEOUT_SECONDS

    def _too_large(self) -> bool:
        total = 0
        for file in Path(self.folder).rglob("*"):
            try:
                total += file.stat().st_size
            except OSError:
                continue  # git moves its temporary files while they are counted
        return total > MAX_FETCH_BYTES

    def git(self, *args: str, stdin: bytes = b"") -> bytes:
        """Runs git, and stops it when the time is up or it has fetched too much."""
        try:
            proc = subprocess.Popen(
                _command(self.url, *args),
                cwd=self.folder,
                env=self.env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=os.name == "posix",
            )
        except OSError as exc:
            logger.warning("git can't be run: %s", type(exc).__name__)
            raise RepositoryUnreadable("The ZELQORA server can't run git. Tell whoever runs it.") from exc
        send: Optional[bytes] = stdin
        while True:
            try:
                out, err = proc.communicate(send, timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                send = None
                late = time.monotonic() > self.deadline
                if late or self._too_large():
                    _stop(proc)
                    raise RepositoryUnreadable(
                        f"The Git server didn't send the repository within {READ_TIMEOUT_SECONDS} seconds. Try again in a moment."
                        if late
                        else f"The repository is too large: without its history it is over {MAX_FETCH_BYTES // 1024 // 1024} MB."
                    ) from None
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, args[0], out, err)
        return out

    def fetch(self, *what: str, stdin: bytes = b"") -> None:
        self.git("fetch", "--quiet", "--no-tags", "--filter=blob:none", *what, stdin=stdin)

    def sizes(self, ids: Iterable[str]) -> dict[str, int]:
        """The size of each of these files that is here already."""
        found = {}
        for line in self.git("cat-file", "--batch-check", stdin="\n".join(ids).encode()).decode().splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[1] == "blob":
                found[parts[0]] = int(parts[2])
        return found

    def bring(self, ids: Iterable[str]) -> dict[str, int]:
        """Fetches those of these files that aren't here yet, in one round trip."""
        wanted = list(dict.fromkeys(ids))
        sizes = self.sizes(wanted)
        missing = [i for i in wanted if i not in sizes]
        if missing:
            self.fetch("--no-write-fetch-head", "--stdin", "origin", stdin="\n".join(missing).encode())
            sizes.update(self.sizes(missing))
        return sizes

    def contents(self, ids: Iterable[str]) -> dict[str, str]:
        wanted = [i for i, size in self.bring(ids).items() if size <= MAX_FILE_BYTES]
        out, texts, at = self.git("cat-file", "--batch", stdin="\n".join(wanted).encode()), {}, 0
        for _ in wanted:
            end = out.index(b"\n", at)
            blob_id, _kind, size = out[at:end].decode().split()
            texts[blob_id] = out[end + 1 : end + 1 + int(size)].decode("utf-8", errors="replace")
            at = end + int(size) + 2
        return texts


def _stop(proc: subprocess.Popen) -> None:
    """Stops git and the helpers it started."""
    if os.name == "posix":
        os.killpg(proc.pid, signal.SIGKILL)
    else:
        proc.kill()
    proc.communicate()


def _why(exc: subprocess.CalledProcessError, branch: str) -> str:
    said = _first_line(exc.stderr)
    logger.warning("Git couldn't read a repository (exit status %s): %s", exc.returncode, said)
    if "couldn't find remote ref" in said:
        return f'The repository has no branch "{branch}".'
    if "resolve host" in said or "connect to" in said.lower():
        return "The Git server can't be reached from ZELQORA."
    return "The Git server didn't let ZELQORA read the repository. Check the address, and the access token if it is private."


@contextmanager
def open_repository(
    repo_url: str,
    branch: str,
    auth_token: Optional[str] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> Iterator[RepositoryFiles]:
    """The files of a branch, for as long as the `with` block runs. Raises RepositoryUnreadable."""
    if not _reading.acquire(timeout=WAIT_SECONDS):
        raise RepositoryUnreadable("ZELQORA is reading several repositories right now. Try again in a moment.")
    try:
        # git may still hold a file on Windows when it was stopped.
        with tempfile.TemporaryDirectory(prefix="zq-git-", ignore_cleanup_errors=True) as folder:
            yield _fetched(folder, repo_url, branch, auth_token, validator_fn)
    finally:
        _reading.release()


def _fetched(
    folder: str, repo_url: str, branch: str, auth_token: Optional[str], validator_fn: Callable[..., str]
) -> RepositoryFiles:
    problem = "Enter the repository's address."
    for url in _git_addresses(repo_url):
        try:
            validator_fn(url, allow_local_ollama=False)
        except ValueError as exc:
            logger.warning("A repository's address isn't allowed: %s", exc)
            raise RepositoryUnreadable("ZELQORA can't use that address: it reads Git servers on the public internet, over https.") from exc
        repo = _Checkout(folder, url, auth_token)
        try:
            repo.git("init", "--quiet", "--bare", "--template=", ".")
            repo.git("config", "remote.origin.url", url)
            repo.fetch("--depth=1", "origin", f"refs/heads/{branch}")
            return _files_of(repo)
        except subprocess.CalledProcessError as exc:
            problem = _why(exc, branch)
    raise RepositoryUnreadable(problem)


def _files_of(repo: _Checkout) -> RepositoryFiles:
    ids: dict[str, str] = {}
    for entry in repo.git("ls-tree", "-r", "-z", "FETCH_HEAD").split(b"\0"):
        about, _, path = entry.partition(b"\t")
        mode, _, rest = about.decode().partition(" ")
        if mode.startswith("100"):  # a file; links (120000) and submodules (160000) are left out
            ids[path.decode("utf-8", errors="replace")] = rest.split()[1]
    if len(ids) > MAX_FILES_IN_REPOSITORY:
        raise RepositoryUnreadable(f"The repository has more than {MAX_FILES_IN_REPOSITORY} files, which is more than ZELQORA reads.")
    ahead = [blob for path, blob in ids.items() if path.endswith(_YAML)]
    if len(ahead) <= MAX_FILES_FETCHED_AHEAD:
        repo.bring(ahead)

    def load(paths: list[str]) -> dict[str, str]:
        texts = repo.contents(ids[p] for p in paths)
        return {p: texts[ids[p]] for p in paths if ids[p] in texts}

    return RepositoryFiles(ids, load)

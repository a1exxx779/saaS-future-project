"""Reads a Git repository over https, from any host, with the `git` program (v5 roadmap item 21), and pushes a proposed
change to it as a new branch (item 11).

A branch is fetched without its history and at first without the contents of its files; then only the YAML files come, so
a large repository costs little. Nothing of it is written out as files: contents are read from git's own object store. A
link or a hook in a repository therefore does nothing here.

The address comes from an organization's admin. git may only speak https, follows no redirect, and connects to the address
the egress guard has checked (`http.curloptResolve`), not to one it looked up itself. The access token goes to git through
its environment, never through a command line, and only to the host of the repository.

Writing is a push of one commit to a branch that doesn't exist yet: no other branch can be changed or deleted from here.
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
from urllib.parse import parse_qs, unquote, urlsplit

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
# Who a proposed change is from. Not the person who asked for it: their address would be in the repository for good.
_AUTHOR = {"NAME": "ZELQORA", "EMAIL": "noreply@zelqora.dev"}
BRANCH_PREFIX = "zelqora/"
# How GitHub's access tokens begin. They are of no use to another host, so it doesn't get one.
_GITHUB_TOKENS = ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_")
# What git doesn't allow in a branch name (git check-ref-format).
_NOT_IN_A_BRANCH_NAME = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]|\.\.|//|@\{|^[-/]|[/.]$|(?:^|/)\.|\.lock(?:/|$)|^(?:@|HEAD)$")
# What git needs from the server's environment. It doesn't get the rest, which holds the server's own secrets.
_PASSED_ON = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO", "GIT_EXEC_PATH")


class RepositoryUnreadable(Exception):
    """Why a repository couldn't be read, in words for the person who connected it."""


class PushRefused(Exception):
    """Why the Git server didn't take a branch, in words."""


def web_address(repo_url: str) -> str:
    """The repository's https address, as typed or with the scheme that was left out."""
    clean = (repo_url or "").strip().rstrip("/")
    return clean if not clean or "://" in clean else f"https://{clean}"


# A folder's page: /o/r/tree/main/k8s on GitHub, /g/p/-/tree/main/k8s on GitLab, /w/r/src/main/k8s on Bitbucket and
# /o/r/src/branch/main/k8s on Gitea.
_FOLDER_PAGE = re.compile(r"(/[^/]+/.+?)/(?:-/tree|tree|src/branch|src)/(.+)")


def repository_of_page(repo_url: str) -> Optional[tuple[str, str]]:
    """For a repository's page as copied from the browser: the repository's address, and the place it shows as
    "branch/folder" ("/folder" without a branch, "" without either). None when the address has nothing to leave out."""
    url = web_address(repo_url)
    parts = urlsplit(url)
    path, place = parts.path.rstrip("/"), ""
    if "/_git/" in path:  # Azure DevOps: ?path=/k8s&version=GBmain
        query = parse_qs(parts.query)
        version = query.get("version", [""])[0]
        place = f"{version[2:] if version.startswith('GB') else ''}/{query.get('path', [''])[0].strip('/')}".rstrip("/")
    elif page := _FOLDER_PAGE.fullmatch(path):
        path, place = page[1], unquote(page[2])
    address = parts._replace(path=path, query="", fragment="").geturl()
    return (address, place) if address != url else None


def place_of_page(place: str, branches: Iterable[str]) -> tuple[str, str]:
    """The branch and the folder in "branch/folder". Both names can hold slashes, so the repository's branches decide."""
    branch = max((b for b in branches if f"{place}/".startswith(f"{b}/")), key=len, default="")
    return branch, place[len(branch):].strip("/") if branch or place.startswith("/") else ""


def is_github(host: Optional[str]) -> bool:
    name = (host or "").lower()
    return name == "github.com" or name.endswith(".ghe.com")


def is_from(url: str, repo_url: str) -> bool:
    """Whether a link is a web page of the repository's own server."""
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) and parts.hostname == urlsplit(web_address(repo_url)).hostname and not parts.username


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
        **{f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER") for key, value in _AUTHOR.items()},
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

    def __init__(
        self,
        paths: Iterable[str],
        load: Callable[[list[str]], dict[str, str]],
        push: Optional[Callable[[str, dict[str, str], str, list[str]], str]] = None,
    ):
        self.paths = set(paths)
        self.folders = {""}
        for path in self.paths:
            parent = posixpath.dirname(path)
            while parent and parent not in self.folders:
                self.folders.add(parent)
                parent = posixpath.dirname(parent)
        self._load = load
        self._push = push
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

    def files_read(self) -> list[str]:
        """The files whose contents were asked for so far."""
        return sorted(self._texts)

    def with_changes(self, changes: dict[str, str]) -> "RepositoryFiles":
        """The same files as they would be with these contents. Nothing is written."""

        def load(paths: list[str]) -> dict[str, str]:
            unchanged = [p for p in paths if p not in changes]
            self.load(unchanged)
            return {p: text for p in paths if (text := changes.get(p, self._texts.get(p))) is not None}

        return RepositoryFiles(self.paths | set(changes), load)

    def push(self, branch: str, changes: dict[str, str], message: str, options: Iterable[str] = ()) -> str:
        """Pushes these contents as one commit on a new branch, and returns what the Git server said. Raises PushRefused."""
        if self._push is None or not branch.startswith(BRANCH_PREFIX) or not is_branch_name(branch):
            raise PushRefused("ZELQORA only pushes new branches of its own.")
        return self._push(branch, changes, message, list(options))


class _Checkout:
    """A branch in git's object store, in a folder of its own that is deleted afterwards."""

    def __init__(self, folder: str, url: str, token: Optional[str]):
        self.folder, self.url = folder, url
        self.env = _environment(url, token, folder)
        self.said = b""  # what the last git command wrote for a person, and what the Git server had it say
        self.more_time()

    def more_time(self) -> None:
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
                        f"The Git server didn't answer within {READ_TIMEOUT_SECONDS} seconds. Try again in a moment."
                        if late
                        else f"The repository is too large: without its history it is over {MAX_FETCH_BYTES // 1024 // 1024} MB."
                    ) from None
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, args[0], out, err)
        self.said = err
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

    def new_commit(self, message: str, changed: dict[str, tuple[str, str]], after: Optional[str]) -> str:
        """A commit in this folder with some files changed (path: mode and contents) after another commit, or an empty one."""
        self.git("read-tree", *([after] if after else ["--empty"]))
        entries = [
            f"{mode} {self.git('hash-object', '-w', '--stdin', stdin=text.encode()).decode().strip()}\t{path}"
            for path, (mode, text) in changed.items()
        ]
        if entries:
            self.git("update-index", "-z", "--index-info", stdin="".join(f"{entry}\0" for entry in entries).encode())
        tree = self.git("write-tree", "--missing-ok").decode().strip()  # the contents of the other files were never fetched
        return self.git("commit-tree", tree, *(["-p", after] if after else []), stdin=message.encode()).decode().strip()

    def push(self, commit: str, branch: str, options: Iterable[str] = ()) -> str:
        """Pushes a commit as a branch. The server refuses it when the branch exists already."""
        ref = f"refs/heads/{branch}"
        given = [f"--push-option={option}" for option in options]
        try:
            self.git("push", "--no-thin", f"--force-with-lease={ref}:", *given, self.url, f"{commit}:{ref}")
        except subprocess.CalledProcessError as exc:
            if given and b"push options" in exc.stderr:  # the server doesn't know them
                return self.push(commit, branch)
            raise
        return self.said.decode("utf-8", errors="replace")


def _stop(proc: subprocess.Popen) -> None:
    """Stops git and the helpers it started."""
    if os.name == "posix":
        os.killpg(proc.pid, signal.SIGKILL)
    else:
        proc.kill()
    proc.communicate()


def _why_not_pushed(exc: subprocess.CalledProcessError, branch: str) -> str:
    said = (mask_text(exc.stderr.decode("utf-8", errors="replace")) or "").strip()
    logger.warning("Git couldn't push a branch (exit status %s): %s", exc.returncode, said.rpartition("\n")[2])
    if "stale info" in said or "already exists" in said:
        return f'The repository already has a branch "{branch}". Use that one, or delete it and try again.'
    # A rule of the server or of the repository, in its own words.
    rule = next((line for line in re.findall(r"^remote:\s*(?:error:\s*)?(\S.*?)\s*$", said, re.MULTILINE) if "denied" not in line.lower()), "")
    if "[remote rejected]" in said:
        return f"The Git server refused the new branch{f': {rule[:200]}' if rule else '.'}"
    return "The Git server didn't let ZELQORA push a branch. The access token must be allowed to write to this repository."


def check_can_push(
    repo_url: str, auth_token: Optional[str], validator_fn: Callable[..., str] = validate_outbound_url
) -> None:
    """Asks the Git server whether the token may push, without pushing. Raises PushRefused or RepositoryUnreadable."""
    branch = f"{BRANCH_PREFIX}check"
    problem = "Enter the repository's address."
    with tempfile.TemporaryDirectory(prefix="zq-git-", ignore_cleanup_errors=True) as folder:
        for url in _git_addresses(repo_url):
            repo = _checkout(folder, url, auth_token, validator_fn)
            try:
                commit = repo.new_commit("check", {}, None)
                repo.git("push", "--dry-run", url, f"{commit}:refs/heads/{branch}")
                return
            except subprocess.CalledProcessError as exc:
                problem = _why_not_pushed(exc, branch)
    raise PushRefused(problem)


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


def _checkout(folder: str, url: str, auth_token: Optional[str], validator_fn: Callable[..., str]) -> _Checkout:
    """An empty repository in `folder` for one at `url`, an address that is checked first."""
    try:
        validator_fn(url, allow_local_ollama=False)
    except ValueError as exc:
        logger.warning("A repository's address isn't allowed: %s", exc)
        raise RepositoryUnreadable("ZELQORA can't use that address: it reads Git servers on the public internet, over https.") from exc
    repo = _Checkout(folder, url, auth_token)
    try:
        repo.git("init", "--quiet", "--bare", "--template=", ".")
    except subprocess.CalledProcessError as exc:
        raise RepositoryUnreadable(_why(exc, "")) from exc
    return repo


def _fetched(
    folder: str, repo_url: str, branch: str, auth_token: Optional[str], validator_fn: Callable[..., str]
) -> RepositoryFiles:
    problem = "Enter the repository's address."
    for url in _git_addresses(repo_url):
        repo = _checkout(folder, url, auth_token, validator_fn)
        try:
            repo.git("config", "remote.origin.url", url)
            repo.fetch("--depth=1", "origin", f"refs/heads/{branch}")
            return _files_of(repo)
        except subprocess.CalledProcessError as exc:
            problem = _why(exc, branch)
    raise RepositoryUnreadable(problem)


def _files_of(repo: _Checkout) -> RepositoryFiles:
    ids: dict[str, str] = {}
    modes: dict[str, str] = {}
    for entry in repo.git("ls-tree", "-r", "-z", "FETCH_HEAD").split(b"\0"):
        about, _, path = entry.partition(b"\t")
        mode, _, rest = about.decode().partition(" ")
        if mode.startswith("100"):  # a file; links (120000) and submodules (160000) are left out
            name = path.decode("utf-8", errors="replace")
            ids[name], modes[name] = rest.split()[1], mode
    if len(ids) > MAX_FILES_IN_REPOSITORY:
        raise RepositoryUnreadable(f"The repository has more than {MAX_FILES_IN_REPOSITORY} files, which is more than ZELQORA reads.")
    ahead = [blob for path, blob in ids.items() if path.endswith(_YAML)]
    if len(ahead) <= MAX_FILES_FETCHED_AHEAD:
        repo.bring(ahead)

    def load(paths: list[str]) -> dict[str, str]:
        texts = repo.contents(ids[p] for p in paths)
        return {p: texts[ids[p]] for p in paths if ids[p] in texts}

    def push(branch: str, changes: dict[str, str], message: str, options: list[str]) -> str:
        repo.more_time()
        try:
            changed = {path: (modes.get(path, "100644"), text) for path, text in changes.items()}
            return repo.push(repo.new_commit(message, changed, "FETCH_HEAD"), branch, options)
        except subprocess.CalledProcessError as exc:
            raise PushRefused(_why_not_pushed(exc, branch)) from exc

    return RepositoryFiles(ids, load, push)

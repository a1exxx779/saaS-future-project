"""The workloads an organization's Git repository declares: with Kustomize, a Helm chart or plain YAML files, or in one
YAML file behind a link. Nothing is guessed: what can't be read is named, and isn't compared."""

from __future__ import annotations

import logging
import os
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional
from urllib.parse import unquote, urlsplit

import httpx
import yaml

from app.core.egress import safe_sync_http_client, validate_outbound_url
from app.services.git_repository import (
    RepositoryFiles,
    RepositoryUnreadable,
    is_branch_name,
    is_github,
    open_repository,
    web_address,
)
from app.services.helm_chart import ChartUnreadable, HelmChart, chart_at
from app.services.kustomize_render import (
    FILE_NAMES,
    WORKLOADS,
    Resource,
    items,
    kustomization_file,
    mapping,
    render,
    resources_in,
    text_of,
)
from app.services.manifest_yaml import MAX_MANIFEST_BYTES, load_documents

logger = logging.getLogger(__name__)

_YAML = (".yaml", ".yml")
_ORIG_HTTPX_GET = httpx.get
MAX_FOLDERS_SUGGESTED = 6


@dataclass
class Manifests:
    # (namespace, name) -> kind, replicas, render_engine and `containers`: the (name, image) of each
    workloads: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    source: Optional[str] = None  # KUSTOMIZE_RENDERED, HELM_RENDERED or LIVE_GIT_FETCH (plain YAML)
    problem: Optional[str] = None  # why there are no workloads
    unread: list[str] = field(default_factory=list)  # parts that couldn't be followed
    chart: Optional[HelmChart] = None

    def running_in(self, running: Iterable[tuple[str, str, str, str]]) -> dict[tuple[str, str], dict[str, Any]]:
        """The workloads as they are called in one cluster, where these run: (kind, namespace, name, image). A chart's have
        other names and namespaces in each place it is installed."""
        if self.chart is None:
            return self.workloads
        found: dict[tuple[str, str], dict[str, Any]] = {}
        for namespace, release in self.chart.releases_in(running):
            out = self.chart.render(release, namespace)
            self.unread += [problem for problem in out.problems() if problem not in self.unread]
            for key, workload in _workloads(out.resources(), "helm").items():
                found.setdefault(key, workload)
        return found or self.workloads


def is_manifest_file_url(repo_url: str) -> bool:
    """Whether the address is one YAML file rather than a repository, so it has no branches to list."""
    parsed = urlsplit(web_address(repo_url))
    return (parsed.hostname or "").lower() == "raw.githubusercontent.com" or parsed.path.lower().endswith(_YAML)


def safe_folder(value: str) -> bool:
    """Whether a folder or file name stays inside the repository."""
    return not ("%" in value or ".." in unquote(value) or "://" in value or any(ch in value for ch in "?#\\\r\n\x00"))


def read_manifests(
    repo_url: str,
    branch: str,
    manifest_path: str,
    *,
    auth_token: Optional[str] = None,
    allow_env_token: bool = False,
    http_get_fn: Callable[..., Any] = httpx.get,
    validator_fn: Callable[..., str] = validate_outbound_url,
    open_repository_fn: Callable[..., Any] = open_repository,
) -> Manifests:
    """The workloads declared in a folder (or file) of a Git repository, or in the YAML file `repo_url` links to."""
    url = web_address(repo_url)
    if not url:
        return Manifests(problem="No repository is connected.")
    folder = clean_folder(manifest_path)
    if not safe_folder(folder) or not is_branch_name(branch):
        return Manifests(problem="That folder or branch name can't be read.")

    host = (urlsplit(url).hostname or "").lower()
    from_github = is_github(host) or host == "raw.githubusercontent.com"
    token = (auth_token or "").strip()
    if not token and allow_env_token and from_github:
        token = os.getenv("GITOPS_TOKEN", "").strip()
    if is_manifest_file_url(url):
        return _linked_file(url, token if from_github else "", http_get_fn)
    try:
        with open_repository_fn(url, branch, token or None, validator_fn=validator_fn) as files:
            return _in_repository(files, folder, branch)
    except RepositoryUnreadable as exc:
        return Manifests(problem=str(exc))


def clean_folder(manifest_path: str) -> str:
    """The folder as the repository's paths are written: "" for the top folder."""
    folder = posixpath.normpath((manifest_path or "").strip().strip("/") or ".")
    return "" if folder == "." else folder


def kustomize_folder(files: RepositoryFiles, folder: str) -> str:
    """The folder of a kustomization file that was named itself; any other folder as it is."""
    return posixpath.dirname(folder) if posixpath.basename(folder) in FILE_NAMES and folder in files.paths else folder


def _in_repository(files: RepositoryFiles, folder: str, branch: str) -> Manifests:
    folder = kustomize_folder(files, folder)
    chart = chart_at(files, folder)
    if chart and not kustomization_file(files, folder):
        found = _helm(files, *chart)
        if found.problem:
            return found
    elif folder in files.paths:
        found = _plain(files, [folder])
    elif folder not in files.folders:
        return Manifests(problem=f'There is no folder "{folder}" on branch "{branch}".{_folders_to_try(files)}')
    elif kustomization_file(files, folder):
        resources, unread = render(files, folder)
        found = Manifests(_workloads(resources, "kustomize"), "KUSTOMIZE_RENDERED", unread=unread)
    else:
        found = _plain(files, files.yaml_in(folder))
    if not found.workloads:
        found.source = None
        found.problem = (
            f'No Deployment, StatefulSet or DaemonSet was found in "{folder or "/"}" on branch "{branch}".{_folders_to_try(files, folder)}'
        )
    return found


def _folders_to_try(files: RepositoryFiles, but: Optional[str] = None) -> str:
    """The folders that can be compared, nearest to the top first: those of Kustomize and Helm, or else any with YAML."""
    paths = [p for p in files.paths if not p.startswith(".") and "/." not in p]
    of_tools = {posixpath.dirname(p) for p in paths if posixpath.basename(p) in (*FILE_NAMES, "Chart.yaml")}
    folders = of_tools or {posixpath.dirname(p) for p in paths if p.endswith(_YAML)}
    nearest = sorted((f for f in folders if f != but), key=lambda f: (f.count("/") if f else -1, f))
    if not nearest:
        return ""
    more = " and others" if len(nearest) > MAX_FOLDERS_SUGGESTED else ""
    return f" Folders with manifests: {', '.join(f or '/' for f in nearest[:MAX_FOLDERS_SUGGESTED])}{more}."


def _plain(files: RepositoryFiles, paths: list[str]) -> Manifests:
    files.load(paths)
    resources: list[Resource] = []
    unread = []
    for path in paths:
        text = files.text(path)
        try:
            if text is None:
                raise ValueError("too large")
            resources += resources_in(load_documents(text))
        except (ValueError, yaml.YAMLError):
            unread.append(f"{path}: not readable as YAML, or too large")
    return Manifests(_workloads(resources, "raw_yaml"), "LIVE_GIT_FETCH", unread=unread)


def _linked_file(url: str, github_token: str, http_get_fn: Callable[..., Any]) -> Manifests:
    headers = {"User-Agent": "ZelqoraGitOpsSentinel/1.0"}
    link = _raw_link(url)
    if github_token and urlsplit(link).hostname == "raw.githubusercontent.com":
        headers["Authorization"] = f"Bearer {github_token}"
    try:
        text = _http_text(link, headers, http_get_fn)
        resources = resources_in(load_documents(text)) if text is not None else None
    except (ValueError, yaml.YAMLError, httpx.HTTPError, OSError) as exc:
        logger.info("A linked manifest couldn't be read: %s", type(exc).__name__)
        resources = None
    if resources is None:
        return Manifests(problem="The linked file couldn't be read as YAML. For a file that isn't public, connect its repository instead.")
    workloads = _workloads(resources, "raw_yaml")
    if not workloads:
        return Manifests(problem="No Deployment, StatefulSet or DaemonSet was found in the linked file.")
    return Manifests(workloads, "LIVE_GIT_FETCH")


def _raw_link(url: str) -> str:
    """A link copied from the browser shows a web page around the file; this is the file itself."""
    parts = urlsplit(url)
    if (parts.hostname or "").lower() == "github.com":
        match = re.fullmatch(r"/([^/]+/[^/]+)/(?:blob|raw)/(.+)", parts.path)
        return f"https://raw.githubusercontent.com/{match[1]}/{match[2]}" if match else url
    if "/-/blob/" in parts.path:  # GitLab
        return parts._replace(path=parts.path.replace("/-/blob/", "/-/raw/", 1), query="", fragment="").geturl()
    return url


def _http_text(url: str, headers: dict[str, str], http_get_fn: Callable[..., Any]) -> Optional[str]:
    """Reads at most MAX_MANIFEST_BYTES through the IP-pinned sync egress client (SSRF-validated, no redirects, no proxy
    env). None when it isn't there. A test double for http_get_fn still gets the URL validated first."""
    if http_get_fn is not _ORIG_HTTPX_GET:
        validate_outbound_url(url, allow_local_ollama=False)
        resp = http_get_fn(url, headers=headers, timeout=2.5, follow_redirects=False)
        return resp.text if resp.status_code == 200 else None
    with safe_sync_http_client(url, timeout=2.5) as client, client.stream("GET", url, headers=headers) as stream:
        if stream.status_code != 200:
            return None
        content = bytearray()
        for chunk in stream.iter_bytes():
            content += chunk
            if len(content) > MAX_MANIFEST_BYTES:
                raise ValueError("Manifest stream exceeds maximum allowed size (512 KiB).")
        return content.decode("utf-8", errors="replace")


def _comparable_image(value: Any) -> str:
    """The image, or nothing when a placeholder is left in it that another tool fills in: it can't be compared then."""
    image = text_of(value)
    return "" if image.endswith(":") or any(mark in image for mark in ("${", "$(", "{{")) else image


def _workloads(resources: Iterable[Resource], engine: str) -> dict[tuple[str, str], dict[str, Any]]:
    resources = list(resources)
    scaled = set()
    for resource in resources:
        target = mapping(mapping(resource.doc.get("spec")).get("scaleTargetRef"))
        if resource.kind not in WORKLOADS and target:
            scaled.add((resource.ids[-1][0], text_of(target.get("kind")) or "Deployment", text_of(target.get("name"))))
    found = {}
    for resource in resources:
        namespace, name = resource.ids[-1]
        if resource.kind not in WORKLOADS or "{{" in name:
            continue
        spec = mapping(resource.doc.get("spec"))
        containers = map(mapping, items(mapping(mapping(spec.get("template")).get("spec")).get("containers")))
        found[(namespace, name)] = {
            "kind": resource.kind,
            # An autoscaler changes the number of copies, so the one in Git is only where it starts.
            "replicas": None if any((namespace, resource.kind, n) in scaled for _, n in resource.ids) else spec.get("replicas"),
            "containers": [(text_of(c.get("name")), _comparable_image(c.get("image"))) for c in containers],
            "render_engine": engine,
        }
    return found


def _helm(files: RepositoryFiles, folder: str, values_file: Optional[str]) -> Manifests:
    """The workloads of a chart. Their names depend on what each installation is called, see Manifests.running_in."""
    try:
        chart = HelmChart(files, folder, values_file)
        out = chart.render(chart.default_release(), "default")
        chart.names()  # the repository is closed when they are compared with those in a cluster
    except ChartUnreadable as exc:
        return Manifests(problem=str(exc))
    return Manifests(_workloads(out.resources(), "helm"), "HELM_RENDERED", unread=out.problems(), chart=chart)

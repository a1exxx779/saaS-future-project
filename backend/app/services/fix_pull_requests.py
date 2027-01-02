"""Fixes that go to a Git repository of the organization as a pull request (v5 roadmap items 11 and 23).

Where Argo CD or Flux applies a repository, a fix made only in the cluster is undone at their next sync. So a fix that
changes something a manifest sets can go to the repository instead, or as well once it ran:

- `preview_pull_request_service` looks for the app in every repository of its cluster, and shows the exact change and the text of
  the pull request for each one that declares it. Nothing is written.
- `open_pull_request_service` pushes that change, and only if it is still the one that was shown, as a new branch and opens
  the pull request. ZELQORA never changes an existing branch and never merges.
- `follow_pull_requests` runs with each report of an agent. A fix that waited for approval is then PULL_REQUEST: it ends
  when the change reached the cluster. Until then it can still be run in the cluster, or given up.

An admin switches this on for each connected repository (`pull_requests`); operators then use it.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.agent.push_agent import parse_k8s_cpu_cores, parse_k8s_memory_mb
from app.core.cluster_access import allowed_clusters
from app.core.egress import validate_outbound_url
from app.core.rbac import scoped_query
from app.core.time_utils import parse_utc_datetime
from app.db.models import ClusterDB, RemediationActionDB, UserDB
from app.services import git_repository
from app.services.audit import record_audit_event
from app.services.chart_changes import ChartFolder, folder_for_changes
from app.services.connected_repositories import ConnectedRepository, connected_repositories
from app.services.direct_collection import is_direct_cluster
from app.services.git_manifests import clean_folder, safe_folder
from app.services.git_repository import BRANCH_PREFIX, PushRefused, RepositoryFiles, RepositoryUnreadable, is_branch_name
from app.services.kustomize_render import CLAIM
from app.services.manifest_changes import CannotChange, Change, Declared, Target
from app.services.pull_request_hosts import opened_by_hand, push_options, request_for
from app.services.remediation_policy import claim_fix_status, normalize_action_name, record_incident_event
from app.services.remediation_preview import cost_facts_of
from app.services.rollback_in_git import GoingBack, going_back, images_in_git, notes_of, title_of
from app.services.secret_masking import mask_text
from app.services.self_healing import compute_scaled_memory_limit
from app.services.stale_fixes import error_is_gone, has_a_problem
from app.services.workload_owner import owner_of, workload_of, workload_revisions

logger = logging.getLogger(__name__)

PULL_REQUEST = "PULL_REQUEST"
# The fixes that change what a manifest sets. The others restart, delete or repeat something, which Git doesn't undo.
GIT_ACTIONS = frozenset({"scale_memory", "lower_requests", "grow_volume", "rollback"})
# A fix that ran can go to Git afterwards, so that it stays.
_RAN = ("COMPLETED", "UNVERIFIED", "REGRESSED")
# How the result of a fix starts that Git brought to the cluster. The result of one the agent ran starts otherwise.
_NEW_SIZE = "The volume has its new size"
_NEW_VERSION = "The app runs another version since the pull request was opened"
# How long new pods get before a change that arrived counts as working, or as not helping.
SETTLED_AFTER = timedelta(minutes=2)
NO_HELP_AFTER = timedelta(minutes=10)
GIVEN_UP_AFTER = timedelta(days=14)
# How many repositories are read at once for one fix, and until when another one is begun.
READ_TOGETHER = 2
LOOK_SECONDS = 40
_MEMORY_LIMIT = ("resources", "limits", "memory")
_NUMBERS = re.compile(r"(cpu|memory)=(\d+(?:m|Mi))")
_QUANTITY = re.compile(r"\d+(?:\.\d+)?(?:m|[kMGT]|[KMGT]i)?")


# ------------------------------------------------------------------------------------------------ what can go to Git


def clusters_with_pull_requests(db: Session, org_id: Optional[str]) -> Callable[[Optional[str]], bool]:
    """Tells for a cluster whether an admin lets ZELQORA open pull requests in a repository of it."""
    allowed = [r for r in connected_repositories(db, org_id) if r.takes_pull_requests]
    return lambda cluster_id: any(r.covers(cluster_id) for r in allowed)


def can_open(act: RemediationActionDB, cluster: Optional[ClusterDB]) -> bool:
    """Whether this fix can go to Git, given that pull requests are on."""
    if cluster is None or cluster.is_mock or is_direct_cluster(cluster) or act.pull_request_url:
        return False
    action = normalize_action_name(act.action_type or "")
    if action == "rollback" and going_back(act.rollback_change) is None:
        return False  # from an agent that doesn't report which images the versions have (before 1.23.0)
    if act.cost_facts and act.status == "REGRESSED":
        return False  # the app has a problem since it asks for less: nothing to keep
    return action in GIT_ACTIONS and act.status in ("PENDING_APPROVAL", *_RAN)


def came_from_git(act: RemediationActionDB) -> bool:
    """Whether the cluster got this fix from Git: the command it was proposed with then never ran."""
    if act.status == PULL_REQUEST:
        return bool(act.dispatched_at)
    return bool(act.pull_request_url) and (act.verification_details or "").startswith((_NEW_SIZE, _NEW_VERSION))


def pull_request_view(act: RemediationActionDB, cluster: Optional[ClusterDB], allowed: bool) -> dict[str, Any]:
    """The part of a fix's view about Git."""
    arrived = act.dispatched_at if act.status == PULL_REQUEST else None
    link = {"url": act.pull_request_url, "opened": bool(act.pull_request_opened), "arrived_at": arrived} if act.pull_request_url else None
    return {"pull_request": link, "can_open_pull_request": allowed and can_open(act, cluster)}


# --------------------------------------------------------------------------------------------------- the pull request


@dataclass(frozen=True)
class _Fix:
    """What is needed of a fix while Git is read: no database connection is held meanwhile."""

    id: str
    cluster_id: str
    action: str
    namespace: str
    target: Target
    size: Optional[str]  # the size or numbers the approver sees; None: worked out from what Git sets now
    ran: bool
    came_back: bool  # the error, after the fix ran
    cluster_name: str
    runs_now_mb: Optional[float]  # the memory limit the failing pod has
    other_clusters: bool
    asks_now: dict[str, float]  # the CPU cores and MiB the waiting pod asks for
    flux: bool  # whether the cluster has Flux
    why: str  # which reason the pull request gives
    back: Optional[GoingBack] = None  # for a rollback


@dataclass(frozen=True)
class _Changed:
    what: str
    was: str
    becomes: str


@dataclass(frozen=True)
class _Proposal:
    change: Change
    changed: list[_Changed]
    branch: str
    title: str
    body: str
    digest: str


@dataclass(frozen=True)
class _Place:
    """What a look at one connected repository found."""

    repo: ConnectedRepository
    proposal: Optional[_Proposal] = None
    problem: str = ""  # why there is no proposal
    declared: Optional[bool] = True  # whether the app is there at all; None: not known, as it couldn't be read


def _repositories_for(db: Session, org_id: str, cluster_id: str, repository_id: Optional[str] = None) -> list[ConnectedRepository]:
    """The repositories that a fix for this cluster can go to. Those that an admin chose this cluster for come first."""
    repos = [r for r in connected_repositories(db, org_id) if r.takes_pull_requests and r.covers(cluster_id)]
    if repository_id:
        repos = [r for r in repos if r.id == repository_id]
    if not repos:
        raise HTTPException(
            status_code=409,
            detail="ZELQORA may not open pull requests in a repository of this cluster. An admin allows it in the repository's settings on the GitOps Drift page.",
        )
    return sorted(repos, key=lambda r: r.all_clusters)


def _unusable(repo: ConnectedRepository) -> str:
    """What an admin has to correct before this repository can be read, or ""."""
    if not repo.token:
        return "The saved access token can't be used any more. An admin can enter a new one on the GitOps Drift page."
    if not safe_folder(repo.folder) or not is_branch_name(repo.branch):
        return "The connected folder or branch can't be read. An admin can correct it on the GitOps Drift page."
    return ""


def _look_at(files: RepositoryFiles, repo: ConnectedRepository, fix: _Fix) -> _Place:
    try:
        return _Place(repo, _proposal(files, repo, fix))
    except CannotChange as exc:
        return _Place(repo, problem=str(exc), declared=exc.declared)
    except RepositoryUnreadable as exc:
        return _Place(repo, problem=str(exc), declared=None)


def _look_in(repos: list[ConnectedRepository], fix: _Fix) -> list[_Place]:
    """Looks for the app in each of them. One that is connected with several folders is read once."""
    until = time.monotonic() + LOOK_SECONDS
    places = {repo.id: _Place(repo, problem=problem, declared=None) for repo in repos if (problem := _unusable(repo))}
    together: dict[tuple[str, str, str], list[ConnectedRepository]] = {}
    for repo in repos:
        if repo.id not in places:
            together.setdefault((repo.url, repo.branch, repo.token), []).append(repo)

    def look(same: list[ConnectedRepository]) -> list[_Place]:
        if time.monotonic() > until:
            return [_Place(repo, problem="The other repositories took too long, so this one wasn't read.", declared=None) for repo in same]
        try:
            with _read(same[0]) as files:
                return [_look_at(files, repo, fix) for repo in same]
        except RepositoryUnreadable as exc:
            return [_Place(repo, problem=str(exc), declared=None) for repo in same]

    with ThreadPoolExecutor(READ_TOGETHER) as pool:
        places |= {place.repo.id: place for found in pool.map(look, together.values()) for place in found}
    return [places[repo.id] for repo in repos]


def _name(repo: ConnectedRepository) -> str:
    return f"{re.sub(r'^[a-z]+://', '', repo.url)}, {f'folder {repo.folder}' if repo.folder else 'top folder'}"


def _why_not(places: list[_Place]) -> str:
    """Why the fix can go to none of them. Only the ones that declare the app matter, if there are any."""
    telling = [p for p in places if p.declared] or places
    if len({p.problem for p in telling}) == 1:
        return telling[0].problem
    return "\n".join(f"{_name(p.repo)}: {p.problem}" for p in telling)


def _telemetry(cluster: ClusterDB) -> dict[str, Any]:
    try:
        telemetry = json.loads(cluster.raw_telemetry_json or "{}")
    except ValueError:
        return {}
    return telemetry if isinstance(telemetry, dict) else {}


def _listed(telemetry: dict[str, Any], key: str) -> list[Any]:
    return telemetry[key] if isinstance(telemetry.get(key), list) else []


def _reported_issue(telemetry: dict[str, Any], namespace: str, pod: str) -> dict[str, Any]:
    return next(
        (
            i for i in _listed(telemetry, "issues")
            if isinstance(i, dict) and i.get("pod_name") == pod and (i.get("namespace") or "default") == namespace
        ),
        {},
    )


def _fix_of(db: Session, action_id: str, user: UserDB) -> _Fix:
    org_id = user.org_id
    act = scoped_query(db, RemediationActionDB, user).filter(RemediationActionDB.id == action_id).first()
    if act is None:
        raise HTTPException(status_code=404, detail=f"Remediation action '{action_id}' not found.")
    cluster = db.query(ClusterDB).filter(ClusterDB.id == act.cluster_id).first()
    if act.pull_request_url:
        raise HTTPException(status_code=409, detail=f"This fix has a pull request already: {act.pull_request_url}")
    if cluster is None or not can_open(act, cluster):
        raise HTTPException(status_code=409, detail="This fix can't go to Git as a pull request.")

    action, namespace, pod = normalize_action_name(act.action_type or ""), act.namespace or "default", act.pod_name or ""
    telemetry = _telemetry(cluster)
    issue = _reported_issue(telemetry, namespace, pod)
    try:
        dry_run = json.loads(act.dry_run_result or "{}")
    except ValueError:
        dry_run = {}
    if action == "grow_volume":
        target, size = Target(CLAIM, namespace, pod), act.target_size
    else:
        workload = workload_of(pod, owner_of(act))
        if workload is None:
            raise HTTPException(status_code=409, detail="It isn't known which workload this fix is for, so it can't be found in Git.")
        if action == "rollback":
            container = size = None
        elif action == "lower_requests":
            container, _, size = str(act.target_size or "").partition(":")
        else:
            container = dry_run.get("container") or issue.get("container_name") or ""
            size = dry_run.get("memory_limit") or act.target_memory_limit
        target = Target(workload[0], namespace, workload[1], container or None)
    limit = issue.get("memory_limit_mb")
    costs = cost_facts_of(act)
    asks = _mapping(costs.get("asked")) if costs else _mapping(_mapping(issue.get("requests")).get("asked"))
    back = going_back(act.rollback_change) if action == "rollback" else None
    if back and act.status == "COMPLETED":
        back = replace(back, worked=True)  # the fix ran, and with that version the error was gone
    others = db.query(ClusterDB.id).filter(ClusterDB.org_id == org_id, ClusterDB.is_mock.is_(False), ClusterDB.id != cluster.id).first()
    # Somebody limited to chosen clusters isn't shown whether there are others: there may be.
    others = others is not None or allowed_clusters(user) is not None
    return _Fix(
        id=act.id, cluster_id=cluster.id, action=action, namespace=namespace, target=target, size=size, ran=act.status in _RAN, came_back=act.status == "REGRESSED",
        cluster_name=cluster.name or cluster.id, other_clusters=others,
        # Once the fix ran this is the raised one: raising it again would be another fix.
        runs_now_mb=limit if isinstance(limit, (int, float)) and act.status not in _RAN else None,
        asks_now={k: v for k, v in asks.items() if isinstance(v, (int, float))},
        why="costs" if costs else action,
        flux=any(_mapping(n).get("namespace") == "flux-system" for n in _listed(telemetry, "namespaces")),
        back=back,
    )


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _settings(fix: _Fix, value_in_git: Any) -> dict[tuple[str, ...], str]:
    """The values this fix gives the container or the volume, by where a manifest sets them. `value_in_git` tells what it sets now."""
    if fix.action == "grow_volume":
        wanted = {("spec", "resources", "requests", "storage"): str(fix.size or "")}
    elif fix.action == "lower_requests":
        wanted = {("resources", "requests", resource): number for resource, number in _NUMBERS.findall(fix.size or "")}
    else:
        # As the agent does it: from the limit it has now. Without one in Git, from the one the failing pod has.
        now = parse_k8s_memory_mb(value_in_git(_MEMORY_LIMIT)) or fix.runs_now_mb
        wanted = {_MEMORY_LIMIT: fix.size or compute_scaled_memory_limit(now) or ""}
    if not wanted or not all(_QUANTITY.fullmatch(value) for value in wanted.values()):
        raise CannotChange(
            "It isn't known which value to set: Git sets none. "
            + ("Set it there yourself." if fix.ran else "Run the fix's dry run first, so that the agent works one out.")
        )
    return wanted


def _in_numbers(setting: tuple[str, ...], value: str) -> float:
    return parse_k8s_cpu_cores(value) if setting[-1] == "cpu" else parse_k8s_memory_mb(value)


def _what(fix: _Fix, setting: tuple[str, ...]) -> str:
    if fix.action == "grow_volume":
        return f"size of volume `{fix.target.name}`"
    return f"{'CPU' if setting[-1] == 'cpu' else 'memory'} {'limit' if setting == _MEMORY_LIMIT else 'request'}"


def _proposal(files: RepositoryFiles, repo: ConnectedRepository, fix: _Fix) -> _Proposal:
    """The change in the repository's files, and the words that go with it. Raises CannotChange."""
    folder = folder_for_changes(files, clean_folder(repo.folder))
    chart = isinstance(folder, ChartFolder)
    if fix.back:
        change, images = images_in_git(folder, fix.target, fix.back)
        changed = [_Changed(f"image of container `{name}`", now, earlier) for name, (now, earlier) in images.items()]
        return _worded(repo, fix, change, changed, None, title_of(fix.target.name, images), chart)
    declared = folder.find(fix.target)
    if chart:
        _check_it_runs(fix, declared)
    lower = fix.action == "lower_requests"
    settings, changed = {}, []
    for setting, value in _settings(fix, declared.value).items():
        now, wanted = declared.value(setting), _in_numbers(setting, value)
        if now and not _in_numbers(setting, now):
            raise CannotChange(f"Git sets the {_what(fix, setting)} to \"{now}\", which another tool fills in. Change it there.".replace("`", ""))
        if now and (_in_numbers(setting, now) <= wanted if lower else _in_numbers(setting, now) >= wanted):
            continue  # there already
        settings[setting] = value
        changed.append(_Changed(_what(fix, setting), now, value))
    if not settings:
        raise CannotChange(
            f"Git already sets {'no more than' if lower else 'at least'} what this fix would. The cluster doesn't run it yet: sync it with Argo CD or Flux."
        )
    change = folder.change(declared, settings)
    if declared.container:
        changed = [_Changed(f"{c.what} of container `{declared.container}`", c.was, c.becomes) for c in changed]
    return _worded(repo, fix, change, changed, declared.container, _title(fix, changed), chart)


def _check_it_runs(fix: _Fix, declared: Declared) -> None:
    """A chart's values can also be set where ZELQORA doesn't see it, and a change of the chart's own does nothing then."""
    in_git, runs, what = "", "", ""
    if fix.action == "scale_memory" and fix.runs_now_mb:
        in_git, runs, what = declared.value(_MEMORY_LIMIT), f"{round(fix.runs_now_mb)}Mi", "memory limit"
        same = abs(parse_k8s_memory_mb(in_git) - fix.runs_now_mb) <= 1
    elif fix.action == "lower_requests" and fix.asks_now and declared.only_container():
        resource, asked = next(iter(fix.asks_now.items()))
        in_git = declared.value(("resources", "requests", resource)) or declared.value(("resources", "limits", resource))
        runs, what = (f"{asked:g} CPUs" if resource == "cpu" else f"{round(asked)}Mi"), f"{'CPU' if resource == 'cpu' else resource} request"
        same = abs(_in_numbers(("resources", "requests", resource), in_git) - asked) <= 0.02 * asked
    else:
        same = True
    if not same:
        raise CannotChange(
            f"The app runs with a {what} of {runs}, but this chart gives it {in_git[:100] or 'none'}. Either the cluster doesn't run what is in "
            "Git yet, or the value is set somewhere else, such as in another values file or in an Argo CD Application. If it is in another "
            "values file of this chart, an admin can connect that file on the GitOps Drift page."
        )


def _worded(
    repo: ConnectedRepository, fix: _Fix, change: Change, changed: list[_Changed], container: Optional[str], title: str, chart: bool
) -> _Proposal:
    branch = f"{BRANCH_PREFIX}{fix.target.name[:60].strip('.-')}-{re.sub(r'[^a-z0-9]', '', fix.id.lower())[-8:]}"
    notes = notes_of(fix.back, change) if fix.back else []
    if fix.flux and chart:
        notes.append(_FLUX_NOTE)
    body = _body(fix, container, changed, notes)
    shown = [repo.url, repo.branch, branch, title, body, sorted(change.texts().items())]
    return _Proposal(change, changed, branch, title, body, hashlib.sha256(json.dumps(shown).encode()).hexdigest()[:32])


def _title(fix: _Fix, changed: list[_Changed]) -> str:
    if fix.action == "grow_volume":
        return f"Make volume {fix.target.name} bigger: {changed[0].becomes}"
    if fix.action == "lower_requests":
        to = " and ".join(f"{c.becomes} {'CPU' if c.what.startswith('CPU') else 'memory'}" for c in changed)
        return f"Lower what {fix.target.name} asks for to {to}"
    return f"Raise the memory limit of {fix.target.name} to {changed[0].becomes}"


# Why, and what to think of before merging. Nothing the app wrote goes into a repository: a log line can hold anything.
_WHY = {
    "scale_memory": "Container {container} used more memory than its limit, so Kubernetes killed it (OOMKilled).",
    "lower_requests": "Container {container} asks for more than any node of the cluster has, so its pod can't start.",
    "costs": "Container {container} asks for much more than it uses. What it doesn't use is paid for all the same.",
    "grow_volume": "The volume is almost full. Apps that write to it fail when it is.",
    "rollback": "The version in Git failed in the cluster.",
}
_THEN = {
    "scale_memory": "Kubernetes replaces the pods one at a time. If the app's memory only ever grows, it has a leak: a higher limit then just postpones the next crash.",
    "lower_requests": "Kubernetes replaces the pods one at a time. The new number is based on what the app used while ZELQORA measured it. Its limits stay as they are.",
    "grow_volume": "Its data stays. A volume can't be made smaller again, and a bigger one usually costs more.",
    "rollback": "Kubernetes replaces the pods one at a time. Only the image goes back: what the newer version did elsewhere stays, "
    "such as changes to a database.",
}


# https://fluxcd.io/flux/components/source/helmcharts/#reconcile-strategy
_FLUX_NOTE = (
    "Flux applies a chart from a Git repository again only when the `version` in its `Chart.yaml` goes up, unless the HelmRelease says "
    "`reconcileStrategy: Revision`. If yours doesn't, raise that version in this pull request too."
)


def _body(fix: _Fix, container: Optional[str], changed: list[_Changed], notes: list[str]) -> str:
    cluster = re.sub(r"[^\w .:/@-]", "", fix.cluster_name).strip()[:100] or "a cluster"
    kind = "volume" if fix.target.kind == CLAIM else fix.target.kind
    lines = [
        f"ZELQORA proposes this for {kind} `{fix.target.name}` in namespace `{fix.namespace}`, on cluster `{cluster}`.",
        "",
        f"**Why:** {_WHY[fix.why].format(container=f'`{container}`')}",
        "",
        "**What changes:**",
        *(f"- {c.what[0].upper()}{c.what[1:]}: {f'{c.was} to {c.becomes}' if c.was else f'{c.becomes} (it had none here)'}" for c in changed),
        "",
        f"**When it is applied:** {_THEN[fix.action]}",
    ]
    for note in notes:
        lines += ["", note]
    if fix.came_back:
        lines += [
            "",
            "This fix already ran in the cluster, and the error came back. If Argo CD, Flux or a deployment from this repository had undone "
            "it, merging this makes it stay.",
        ]
    elif fix.ran:
        lines += ["", "This fix already ran in the cluster. Merging it keeps Argo CD or Flux from undoing it."]
    return "\n".join(lines)


def _diff(old: Optional[str], new: str) -> list[dict[str, str]]:
    """The changed lines with three around them, as {"kind": "same" | "added" | "removed" | "place", "text"}."""
    kinds = {"+": "added", "-": "removed", "@": "place", " ": "same"}
    lines = list(difflib.unified_diff((old or "").splitlines(), new.splitlines(), lineterm="", n=3))[2:]
    masked = (mask_text("\n".join(line[1:] for line in lines)) or "").split("\n")
    if len(masked) != len(lines):  # a secret over several lines was masked as one
        masked = [mask_text(line[1:]) or "" for line in lines]
    return [
        # Where in the file it is; a new file starts at its first line anyway.
        {"kind": kinds[line[0]], "text": f"Line {line.split('+')[1].split(',')[0].split(' ')[0]}" if line[0] == "@" else text}
        for line, text in zip(lines, masked)
        if line[0] != "@" or old is not None
    ]


def _read(repo: ConnectedRepository) -> Any:
    return git_repository.open_repository(repo.url, repo.branch, repo.token, validator_fn=validate_outbound_url)


def _shown(place: _Place, fix: _Fix) -> dict[str, Any]:
    """One repository that declares the app: what the pull request there would change and say, or why it can't."""
    repo, proposal = place.repo, place.proposal
    where = {"repository_id": repo.id, "repository": repo.url, "folder": repo.folder, "base": repo.branch}
    if proposal is None:
        return {**where, "problem": place.problem}
    return {
        **where,
        "branch": proposal.branch,
        "title": proposal.title,
        "body": proposal.body,
        "files": [
            {"path": path, "created": old is None, "lines": _diff(old, new)} for path, (old, new) in proposal.change.files.items()
        ],
        "opened_by_hand": opened_by_hand(repo.url),
        # An admin who chose the repository's clusters has said which ones it is for.
        "check_cluster": fix.cluster_name if fix.other_clusters and repo.all_clusters else None,
        "digest": proposal.digest,
    }


def preview_pull_request_service(db: Session, *, action_id: str, user: UserDB) -> dict[str, Any]:
    """What the pull request for this fix would change and say. Nothing is written.

    `elsewhere`: the cluster's other repositories that declare the app too, so that somebody can choose. `not_read`: those of
    which it isn't known."""
    fix = _fix_of(db, action_id, user)
    repos = _repositories_for(db, user.org_id, fix.cluster_id)
    db.rollback()  # a slow Git server can take many seconds: meanwhile the connection is free for others
    places = _look_in(repos, fix)
    possible = [p for p in places if p.proposal]
    if not possible:
        raise HTTPException(status_code=409, detail=_why_not(places))
    others = [p for p in places if p.declared and p is not possible[0]]
    return {
        "action_id": fix.id,
        **_shown(possible[0], fix),
        "elsewhere": [_shown(p, fix) for p in others],
        "not_read": [{"repository": _name(p.repo), "problem": p.problem} for p in places if p.declared is None],
    }


def open_pull_request_service(
    db: Session, *, action_id: str, digest: str, user: UserDB, repository_id: Optional[str] = None, client_ip: Optional[str] = None
) -> dict[str, Any]:
    """Pushes the change that was shown (`digest`) for a repository as a new branch and opens the pull request."""
    org_id, user_id, email = user.org_id, user.id, user.email
    fix = _fix_of(db, action_id, user)
    repo, *others = _repositories_for(db, org_id, fix.cluster_id, repository_id)
    if others:
        raise HTTPException(status_code=409, detail="This cluster has several repositories. Say which one gets the pull request.")
    if problem := _unusable(repo):
        raise HTTPException(status_code=409, detail=problem)
    db.rollback()
    try:
        with _read(repo) as files:
            proposal = _proposal(files, repo, fix)
            if proposal.digest != digest:
                raise HTTPException(status_code=409, detail="The repository or the fix changed since this was shown. Look at the new change first.")
            said = files.push(
                proposal.branch, proposal.change.texts(), f"{proposal.title}\n\nProposed by ZELQORA.\n",
                push_options(repo.url, repo.branch, proposal.title, proposal.body),
            )
    except (CannotChange, RepositoryUnreadable, PushRefused) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    request = request_for(repo.url, repo.token, repo.branch, proposal.branch, proposal.title, proposal.body, said)

    act = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).first()
    if act is None:
        raise HTTPException(status_code=404, detail=f"The fix no longer exists. Its pull request does: {request.url}")
    now_iso = datetime.now(timezone.utc).isoformat()
    link = {"pull_request_url": request.url, "pull_request_opened": request.opened}
    # Whoever approved or rejected it in the meantime did so for the cluster: the pull request is there all the same.
    if not claim_fix_status(db, act, ("PENDING_APPROVAL",), {"status": PULL_REQUEST, "approved_by": email, "approved_at": now_iso, **link}):
        act.pull_request_url, act.pull_request_opened = request.url, request.opened
    record_incident_event(
        db, cluster_id=act.cluster_id, org_id=act.org_id, pod_name=act.pod_name, namespace=act.namespace or "default",
        event_type=PULL_REQUEST, details=f"{email} sent the fix to Git: {request.url}", ts=now_iso,
    )
    status = act.status
    target = f"{act.cluster_id}/{act.pod_name}"
    db.commit()
    record_audit_event(
        db, action="REMEDIATION_PULL_REQUEST", org_id=org_id, actor_id=user_id, actor_email=email, target=target, result="SUCCESS",
        ip_address=client_ip, details=f"action_id={action_id}, repository={mask_text(repo.url)}, branch={proposal.branch}, opened={request.opened}",
    )
    return {"action_id": action_id, "status": status, "branch": proposal.branch, "pull_request": {"url": request.url, "opened": request.opened}}


# ------------------------------------------------------------------------------------------------ until it is applied


def _arrived(act: RemediationActionDB, revisions: Iterable[Any], pvcs: Any) -> bool:
    """Whether the cluster runs something else than when the pull request was opened. The agent doesn't say why."""
    namespace = act.namespace or "default"
    if normalize_action_name(act.action_type or "") == "grow_volume":
        size = next((
            p.get("capacity_gb") for p in (pvcs if isinstance(pvcs, list) else [])
            if isinstance(p, dict) and (p.get("name"), p.get("namespace") or "default") == (act.pod_name, namespace)
        ), None)
        return isinstance(size, (int, float)) and size * 1024 >= parse_k8s_memory_mb(act.target_size) > 0
    workload = workload_of(act.pod_name or "", owner_of(act))
    if workload is None:
        return False
    reported = [r for r in revisions if isinstance(r, dict)]
    entry = next((
        r for r in reported
        if (str(r.get("kind") or "Deployment"), str(r.get("namespace") or "default"), str(r.get("name"))) == (workload[0], namespace, workload[1])
    ), {})
    # When this version replaced another one: a plain restart isn't one.
    log = entry.get("version_log") if isinstance(entry.get("version_log"), dict) else None
    if log is not None:
        since, asked = parse_utc_datetime(log.get("since")), parse_utc_datetime(act.approved_at)
        return since is not None and asked is not None and since >= asked
    current = workload_revisions(reported).get((workload[0], namespace, workload[1]))
    return bool(current and act.target_revision and current != act.target_revision)


def follow_pull_requests(
    db: Session, cluster_id: str, revisions: Iterable[Any], pvcs: Any, now_iso: str, issues_known: bool
) -> list[RemediationActionDB]:
    """Ends the fixes whose change arrived in the cluster, or never did. Returns them (the caller commits)."""
    now, ended = parse_utc_datetime(now_iso) or datetime.now(timezone.utc), []
    waiting = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster_id, RemediationActionDB.status == PULL_REQUEST).all()
    revisions = list(revisions or [])
    for act in waiting:
        seen = parse_utc_datetime(act.dispatched_at)
        if seen is None:
            if _arrived(act, revisions, pvcs):
                claim_fix_status(db, act, (PULL_REQUEST,), {"dispatched_at": now_iso})
            elif (asked := parse_utc_datetime(act.approved_at or act.queued_at)) and now - asked > GIVEN_UP_AFTER:
                _end(db, act, "EXPIRED", f"The change didn't reach the cluster within {GIVEN_UP_AFTER.days} days, so ZELQORA stopped waiting for it.", now_iso, ended)
            continue
        if not issues_known:
            continue
        # Nothing was broken when it was proposed to lower costs: it worked when the app has no problem with it.
        costs = bool(act.cost_facts)
        gone = not has_a_problem(db, cluster_id, act.namespace or "default", act.pod_name, owner_of(act)) if costs else error_is_gone(db, act)
        volume = normalize_action_name(act.action_type or "") == "grow_volume"
        what = _NEW_SIZE if volume else _NEW_VERSION
        if gone and now - seen >= SETTLED_AFTER:
            _end(db, act, "COMPLETED", f"{what}, and {'it has no problem' if costs else 'the error is gone'}.", now_iso, ended)
        elif not gone and now - seen >= NO_HELP_AFTER:
            _end(db, act, "UNVERIFIED", f"{what}, but {'it has a problem now' if costs else 'the error is still there'}.", now_iso, ended)
    return ended


def _end(db: Session, act: RemediationActionDB, status: str, why: str, now_iso: str, ended: list[RemediationActionDB]) -> None:
    if not claim_fix_status(db, act, (PULL_REQUEST,), {"status": status, "completed_at": now_iso, "verification_details": why}):
        return
    record_incident_event(
        db, cluster_id=act.cluster_id, org_id=act.org_id, pod_name=act.pod_name, namespace=act.namespace or "default",
        event_type={"COMPLETED": "VERIFIED"}.get(status, status), details=why, ts=now_iso,
    )
    ended.append(act)


def ended_event(act: RemediationActionDB, cluster_name: Optional[str]) -> dict[str, Any]:
    """The live event for a fix that ended this way: open pages show its new state."""
    return {
        "event": "REMEDIATION_VERIFIED", "org_id": act.org_id, "action_id": act.id, "cluster_id": act.cluster_id, "cluster_name": cluster_name,
        "pod_name": act.pod_name, "namespace": act.namespace, "action_type": act.action_type, "status": act.status,
        "verification_details": act.verification_details, "via": "pull_request",
    }

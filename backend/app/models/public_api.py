"""The answers of the public API, version 1 (docs/PUBLIC_API.md). Customers' scripts read them, so this only grows: a field or
value is never renamed, removed or given another meaning. tests/test_growth_item4a_api_keys.py holds the list."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class ApiKeyInfo(BaseModel):
    name: str
    ends_at: str
    all_clusters: bool = Field(description="True: every cluster, including ones added later.")
    cluster_ids: list[str] = Field(description="The clusters this key may read. Empty when it may read all of them.")


class Cluster(BaseModel):
    id: str
    name: str
    provider: Optional[str]
    demo: bool = Field(description="True for a demo cluster: nothing about it is real.")
    status: Literal["healthy", "warning", "critical", "offline", "unreachable", "no_report"] = Field(
        description="offline, unreachable and no_report mean that nothing is known about it now. The other figures are then from its last report."
    )
    last_report_at: Optional[str] = Field(description="When it last reported. Null for a demo cluster, and before the first report.")
    nodes: Optional[int] = Field(description="Null before the first report.")
    nodes_ready: Optional[int]
    pods: Optional[int]
    problem_count: Optional[int]
    agent_version: Optional[str]


class Problem(BaseModel):
    type: str = Field(description="As Kubernetes or ZELQORA calls it: CrashLoopBackOff, OOMKilled, Pending, JobFailed, VolumeAlmostFull, ...")
    critical: bool
    namespace: str
    name: str = Field(description="The pod, or the job, volume, Service, route or certificate that has the problem.")
    reason: Optional[str]
    message: Optional[str]
    restarts: int


class ClusterDetail(Cluster):
    problems: list[Problem] = Field(description="What failed in the last report.")


class ClusterPage(BaseModel):
    total: int
    items: list[Cluster]


class Fix(BaseModel):
    id: str
    cluster_id: str
    action: str = Field(description="What it does, in words: Restart, Raise the memory limit, ...")
    namespace: str
    name: str
    status: Literal[
        "waiting_for_approval", "approved", "sent_to_agent", "pull_request", "worked", "failed", "came_back", "unknown", "rejected",
        "expired", "simulated",
    ] = Field(description="came_back: it worked, and the problem returned. unknown: the result couldn't be confirmed.")
    undone: bool = Field(description="True when the agent took the change back.")
    reason: Optional[str]
    result: Optional[str]
    proposed_at: Optional[str]
    approved_at: Optional[str]
    ended_at: Optional[str]


class FixPage(BaseModel):
    total: int
    items: list[Fix]


class Incident(BaseModel):
    id: str
    cluster_id: str
    cluster_name: str
    type: str
    severity: Literal["critical", "warning"]
    status: Literal["open", "resolved"]
    namespace: Optional[str]
    name: Optional[str] = Field(description="What fails, usually a pod. Null for an alert about the whole cluster.")
    message: Optional[str]
    opened_at: Optional[str]
    resolved_at: Optional[str]


class IncidentDetail(Incident):
    likely_cause: Optional[str] = Field(description="What ZELQORA takes for the cause. It can be wrong. Null when it has none.")
    fixes: list[Fix] = Field(description="The newest first.")


class IncidentPage(BaseModel):
    total: int
    items: list[Incident]


class Waste(BaseModel):
    cluster_id: str
    cluster_name: str
    namespace: str
    type: Literal["cpu", "memory", "storage"]
    name: Optional[str] = Field(description="The storage claim. Null for cpu and memory, which are for the whole namespace.")
    unit: Literal["cores", "MiB", "GiB"]
    requested: float
    used: Optional[float] = Field(description="Null for storage: how much of it holds data isn't measured.")
    monthly_usd: float


class NotMeasured(BaseModel):
    cluster_name: str
    namespace: str


class Costs(BaseModel):
    estimate: Literal[True] = Field(description="Always true: worked out from list prices, not from your bill.")
    monthly_waste_usd: float = Field(description="Without the namespaces in not_measured.")
    namespaces_measured: int
    items: list[Waste]
    not_measured: list[NotMeasured] = Field(description="Nothing is known about what these use, so their waste isn't zero.")

import logging
import uuid
from typing import Optional

from sqlalchemy import Boolean, Column, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, event, false
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import relationship

from app.core.time_utils import UTCDateTime, format_utc_display, utc_now
from app.db.database import Base
from app.db.snapshot_partitions import install_default_partition_after_create


def utc_now_str():
    return format_utc_display(utc_now())


def gen_uuid(prefix: str = "id") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


class OrganizationDB(Base):
    """A tenant. Every tenant-owned row points here through a NOT NULL `org_id` foreign key.

    The id is opaque and never changes: audit-log hashes and issued tokens contain it. New organizations get
    `org-<uuid4>`; ids from before this table (`org-default`, `org-1a2b3c4d`) are kept as they were.
    """

    __tablename__ = "organizations"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    plan = Column(String, nullable=True)  # an id in app.services.plans.PLANS; NULL: no plan, no limits
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)


class UserDB(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("user"))
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    full_name = Column(String, nullable=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_users_org_id"), nullable=False, index=True)
    role = Column(String, nullable=False, default="admin")  # viewer | operator | admin
    is_active = Column(Boolean, default=True)
    oidc_issuer = Column(String, nullable=True)
    oidc_sub = Column(String, nullable=True, index=True)
    scim_external_id = Column(String, nullable=True)  # the identity provider's own id for the user (SCIM externalId)
    # The role came from a group of the identity provider and changes with it, not by hand (app.services.group_roles).
    role_from_group = Column(Boolean, nullable=False, default=False, server_default=false())
    # JSON list: the only clusters this viewer or operator may see (app.core.cluster_access). NULL: no limit.
    cluster_ids_json = Column(Text, nullable=True)
    # The roles and clusters their teams give, when a team chose clusters (app.services.group_roles). NULL: none did.
    team_access_json = Column(Text, nullable=True)
    # TOTP MFA (local accounts). Secrets are Fernet-encrypted; recovery codes are stored as SHA-256 hashes.
    mfa_enabled = Column(Boolean, nullable=False, default=False)
    mfa_secret_enc = Column(String, nullable=True)
    mfa_pending_secret_enc = Column(String, nullable=True)
    mfa_recovery_hashes = Column(Text, nullable=True)
    mfa_last_step = Column(Integer, nullable=True)
    # In every token of a session (app.services.sessions): raising it ends the sessions started before.
    session_version = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(UTCDateTime, default=utc_now)

    clusters = relationship("ClusterDB", back_populates="owner", cascade="all, delete-orphan")


class ClusterDB(Base):
    __tablename__ = "clusters"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("cluster"))
    owner_id = Column(String, ForeignKey("users.id"), nullable=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_clusters_org_id"), nullable=False, index=True)
    name = Column(String, nullable=False, index=True)
    provider = Column(String, default="Azure AKS")
    connection_mode = Column(String, default="direct")  # "mock", "agent-push", "direct"
    kubeconfig_content = Column(Text, nullable=True)
    is_mock = Column(Boolean, default=False)
    overall_status = Column(String, default="Healthy", index=True)
    total_nodes = Column(Integer, default=0)
    ready_nodes = Column(Integer, default=0)
    total_pods = Column(Integer, default=0)
    problematic_pods_count = Column(Integer, default=0)
    last_telemetry_pushed_at = Column(UTCDateTime, nullable=True)
    raw_telemetry_json = Column(Text, nullable=True)
    created_at = Column(UTCDateTime, default=utc_now)
    updated_at = Column(UTCDateTime, default=utc_now, onupdate=utc_now)

    owner = relationship("UserDB", back_populates="clusters")
    incidents = relationship("IncidentDB", back_populates="cluster", cascade="all, delete-orphan")
    token = relationship("ClusterTokenDB", back_populates="cluster", uselist=False, cascade="all, delete-orphan")


class IncidentDB(Base):
    __tablename__ = "incidents"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("inc"))
    cluster_id = Column(String, ForeignKey("clusters.id"), nullable=False, index=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_incidents_org_id"), nullable=False, index=True)
    cluster_name = Column(String, nullable=False)
    issue_type = Column(String, nullable=False)
    namespace = Column(String, nullable=True)
    pod_name = Column(String, nullable=True)
    # The pod's controller as the agent reports it ("" for none, NULL when nobody said): app.services.workload_owner.
    owner_kind = Column(String, nullable=True)
    owner_name = Column(String, nullable=True)
    severity = Column(String, default="CRITICAL")
    message = Column(Text, nullable=True)
    status = Column(String, default="ACTIVE", index=True)
    created_at = Column(UTCDateTime, default=utc_now, index=True)
    resolved_at = Column(UTCDateTime, nullable=True)

    cluster = relationship("ClusterDB", back_populates="incidents")

    __table_args__ = (Index("idx_incident_cluster_status", "cluster_id", "status"),)


class AlertDestinationDB(Base):
    """Where an organization's alerts go (roadmap item 5): a Slack/Teams/Discord channel, a signed webhook, or email.

    The target (webhook URL or recipient list) is encrypted and never returned by the API; `target_hint` is the masked
    form shown instead. A destination receives an alert when the event is in `events_json`, the alert's severity is at
    least `min_severity`, and the cluster is covered: every cluster when `all_clusters`, otherwise those in
    `cluster_ids_json` (an empty list then means none, not all).
    """

    __tablename__ = "alert_destinations"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("adst"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_alert_destinations_org_id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    channel = Column(String, nullable=False)  # slack | teams | discord | webhook | email
    target_enc = Column(Text, nullable=False)
    target_hint = Column(String, nullable=False, default="")
    signing_secret_enc = Column(Text, nullable=True)  # webhook channel only: HMAC-SHA256 key for X-Zelqora-Signature
    min_severity = Column(String, nullable=False, default="WARNING")  # INFO | WARNING | HIGH | CRITICAL
    all_clusters = Column(Boolean, nullable=False, default=True)
    cluster_ids_json = Column(Text, nullable=False, default="[]")
    events_json = Column(Text, nullable=False, default='["incident", "agent_offline"]')
    persona = Column(String, nullable=False, default="devops_witty")
    enabled = Column(Boolean, nullable=False, default=True)
    created_by = Column(String, nullable=True)
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    updated_at = Column(UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False)
    last_delivery_at = Column(UTCDateTime, nullable=True)
    last_delivery_ok = Column(Boolean, nullable=True)
    last_delivery_error = Column(String, nullable=True)


class RemediationActionDB(Base):
    __tablename__ = "remediation_actions"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("act"))
    cluster_id = Column(String, ForeignKey("clusters.id"), nullable=False, index=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_remediation_actions_org_id"), nullable=False, index=True)
    action_type = Column(String, nullable=False)
    pod_name = Column(String, nullable=False)
    namespace = Column(String, default="default")
    status = Column(String, default="PENDING", index=True)  # PENDING_APPROVAL, PENDING, DISPATCHED, COMPLETED, UNVERIFIED, REGRESSED, FAILED, REJECTED, EXPIRED, SIMULATED, PULL_REQUEST
    proposed_command = Column(Text, nullable=True)
    reason = Column(Text, nullable=True)
    target_memory_limit = Column(String, nullable=True)
    # The pod's controller as the agent reports it ("" for none, NULL when nobody said): app.services.workload_owner.
    owner_kind = Column(String, nullable=True)
    owner_name = Column(String, nullable=True)
    # The workload's version when the fix was proposed: a fix isn't run once the workload moved on.
    target_revision = Column(String, nullable=True)
    # The Deployment revision a rollback goes back to (agent 1.16.0+, app.services.version_history). Migration 032.
    rollback_to = Column(String, nullable=True)
    # What going back changes, as JSON (agent 1.23.0+, app.services.version_history.rollback_change). Migration 036.
    rollback_change = Column(Text, nullable=True)
    # The size a volume is made ("15Gi"; agent 1.20.0+): what the approver saw, and signed. Migration 034.
    # A volume's new size ("15Gi"), or what a container asks for from now on ("web:cpu=100m,memory=256Mi"). Signed.
    target_size = Column(String, nullable=True)
    # Only for a lower request proposed on the Costs page, where nothing is broken: what was measured and the estimated
    # saving, as JSON (app.services.cheaper_requests). Migration 039.
    cost_facts = Column(Text, nullable=True)
    # The pull request with this fix in the organization's repository (app.services.fix_pull_requests). `opened` is False
    # when only its branch could be pushed and the address is where somebody opens it. Migration 035.
    pull_request_url = Column(String, nullable=True)
    pull_request_opened = Column(Boolean, nullable=True)
    # Server-side dry run of a fix waiting for approval (v4 item 19): REQUESTED, SENT (to the agent), PASSED or FAILED;
    # the agent's report is kept as JSON. Migration 021.
    dry_run_status = Column(String, nullable=True)
    dry_run_requested_at = Column(UTCDateTime, nullable=True)
    dry_run_completed_at = Column(UTCDateTime, nullable=True)
    dry_run_result = Column(Text, nullable=True)
    # A runbook run (action_type "runbook", v4 item 20): the runbook and version it came from, and a copy of its steps
    # as JSON. The copy is what is approved, signed and run, even if the runbook is edited or deleted since. Migration 022.
    runbook_id = Column(String, nullable=True)
    runbook_name = Column(String, nullable=True)
    runbook_version = Column(Integer, nullable=True)
    runbook_steps = Column(Text, nullable=True)
    approved_by = Column(String, nullable=True)
    approved_at = Column(UTCDateTime, nullable=True)
    verification_details = Column(Text, nullable=True)
    rolled_back = Column(Boolean, default=False)
    queued_at = Column(UTCDateTime, default=utc_now)
    # When the agent got it; for a PULL_REQUEST, when its change was first seen in the cluster.
    dispatched_at = Column(UTCDateTime, nullable=True)
    completed_at = Column(UTCDateTime, nullable=True)

    __table_args__ = (Index("idx_remediation_cluster_status", "cluster_id", "status"),)


class GitRepositoryDB(Base):
    """A Git repository an organization connected (v5 item 23), see app.services.connected_repositories. The access token is
    encrypted and never returned by the API. The repository describes every cluster when `all_clusters`, otherwise those in
    `cluster_ids_json` (an empty list then means none, not all)."""

    __tablename__ = "git_repositories"

    id = Column(String, primary_key=True, default=lambda: gen_uuid("repo"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_git_repositories_org_id"), nullable=False, index=True)
    url = Column(String, nullable=False)  # of the repository, or of one YAML file
    branch = Column(String, nullable=False, default="main")
    branches_json = Column(Text, nullable=False, default="[]")  # the ones it had when they were last read
    folder = Column(String, nullable=False, default="")  # empty: the top folder
    token_enc = Column(Text, nullable=True)
    pull_requests = Column(Boolean, nullable=False, default=False)  # whether operators may send fixes there
    all_clusters = Column(Boolean, nullable=False, default=True)
    cluster_ids_json = Column(Text, nullable=False, default="[]")
    created_by = Column(String, nullable=True)
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    updated_at = Column(UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False)


class RunbookDB(Base):
    """A customer-defined fix (v4 item 20): an ordered list of steps from a fixed set (app.services.runbooks), never a
    command. Editing it makes a new version; a run keeps a copy of the steps it was started with. Migration 022."""

    __tablename__ = "runbooks"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("rb"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_runbooks_org_id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    steps_json = Column(Text, nullable=False)
    # The error types (fix-plan kinds) it is proposed for, as a JSON list; NULL or []: run by hand only. Migration 023.
    triggers_json = Column(Text, nullable=True)
    version = Column(Integer, nullable=False, default=1)
    created_by = Column(String, nullable=True)
    created_at = Column(UTCDateTime, default=utc_now)
    updated_by = Column(String, nullable=True)
    updated_at = Column(UTCDateTime, default=utc_now, onupdate=utc_now)

    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_runbooks_org_name"),)


class TelemetrySnapshotDB(Base):
    """A cluster's history, one row at most every TELEMETRY_SNAPSHOT_INTERVAL_SECONDS (the cluster row keeps the latest
    push). On PostgreSQL the table is partitioned by UTC day (v4 item 17, part A; app/db/snapshot_partitions.py), so
    `ts` is part of the primary key, as PostgreSQL requires of a partition key."""

    __tablename__ = "telemetry_snapshots"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("snap"))
    cluster_id = Column(String, ForeignKey("clusters.id"), nullable=False, index=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_telemetry_snapshots_org_id"), nullable=False, index=True)
    ts = Column(UTCDateTime, primary_key=True, nullable=False, index=True, default=utc_now)
    nodes = Column(Integer, default=0)
    pods_total = Column(Integer, default=0)
    issues_count = Column(Integer, default=0)
    # Share of requests used; NULL when usage wasn't measured (no metrics-server). No default: None must stay NULL.
    cpu_used = Column(Float, nullable=True)
    mem_used = Column(Float, nullable=True)

    __table_args__ = (
        Index("idx_telemetry_snap_cluster_ts", "cluster_id", "ts"),
        {"postgresql_partition_by": "RANGE (ts)"},
    )


event.listen(TelemetrySnapshotDB.__table__, "after_create", install_default_partition_after_create)


class IncidentEventDB(Base):
    __tablename__ = "incident_events"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("ievt"))
    incident_id = Column(String, ForeignKey("incidents.id"), nullable=True, index=True)
    cluster_id = Column(String, ForeignKey("clusters.id"), nullable=False, index=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_incident_events_org_id"), nullable=False, index=True)
    pod_name = Column(String, nullable=True, index=True)
    namespace = Column(String, default="default")
    event_type = Column(String, nullable=False, index=True)
    details = Column(Text, nullable=True)
    ts = Column(UTCDateTime, nullable=False, index=True, default=utc_now)


class RemediationPolicyDB(Base):
    __tablename__ = "remediation_policies"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("pol"))
    cluster_id = Column(String, ForeignKey("clusters.id"), nullable=False, unique=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_remediation_policies_org_id"), nullable=False, index=True)
    mode = Column(String, nullable=False, default="auto")  # auto | approve | off
    allowed_actions_json = Column(Text, nullable=False, default='["restart","scale_memory","rollback","delete","clear_finalizers","coredns_reload"]')
    allowed_namespaces_json = Column(Text, nullable=False, default='["*"]')
    max_actions_per_hour = Column(Integer, nullable=False, default=6)
    updated_at = Column(UTCDateTime, default=utc_now, onupdate=utc_now)


class ClusterTokenDB(Base):
    __tablename__ = "cluster_tokens"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("tok"))
    cluster_id = Column(String, ForeignKey("clusters.id"), nullable=False, unique=True, index=True)
    token_hash = Column(String, nullable=False, index=True)
    token_prefix = Column(String, nullable=True, default="")
    created_at = Column(UTCDateTime, default=utc_now)
    last_used_at = Column(UTCDateTime, nullable=True)
    is_revoked = Column(Boolean, default=False)

    cluster = relationship("ClusterDB", back_populates="token")


class IncidentMemoryDB(Base):
    __tablename__ = "incident_memories"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("mem"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_incident_memories_org_id"), nullable=False, index=True)
    cluster_id = Column(String, index=True, nullable=True)
    error_signature = Column(String, nullable=False, index=True)
    pod_name = Column(String, nullable=True)
    namespace = Column(String, default="default")
    root_cause = Column(Text, nullable=False)
    suggested_action = Column(String, nullable=False)
    kubectl_fix_cmd = Column(Text, nullable=False)
    success_count = Column(Integer, default=1)
    fail_count = Column(Integer, default=0)
    confidence_score = Column(Integer, default=95)  # 0 - 100 %
    learned_insights = Column(Text, nullable=True)
    last_applied_at = Column(UTCDateTime, default=utc_now)


class SystemSettingDB(Base):
    __tablename__ = "system_settings"

    key = Column(String, primary_key=True, index=True)
    value_json = Column(Text, nullable=False)
    updated_at = Column(UTCDateTime, default=utc_now, onupdate=utc_now)


class OrgSettingDB(Base):
    __tablename__ = "org_settings"

    org_id = Column(String, ForeignKey("organizations.id", name="fk_org_settings_org_id"), primary_key=True, index=True)
    key = Column(String, primary_key=True, index=True)
    value_json = Column(Text, nullable=False)
    updated_at = Column(UTCDateTime, default=utc_now, onupdate=utc_now)


class OrgInviteDB(Base):
    __tablename__ = "org_invites"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("inv"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_org_invites_org_id"), nullable=False, index=True)
    email = Column(String, nullable=True, index=True)
    role = Column(String, nullable=False, default="viewer")
    cluster_ids_json = Column(Text, nullable=True)  # as in UserDB, for the account that the invite creates
    token_hash = Column(String, nullable=False, unique=True, index=True)
    # The token in the link ZELQORA emailed, which only that mailbox has seen: using it proves the address.
    email_token_hash = Column(String, nullable=True, unique=True, index=True)
    created_by = Column(String, nullable=True)
    expires_at = Column(UTCDateTime, nullable=False)
    used_at = Column(UTCDateTime, nullable=True)
    created_at = Column(UTCDateTime, default=utc_now)


class NewOrgInviteDB(Base):
    """An invite from the server's operator to start a new organization (app.services.new_organizations).

    Not a kind of `org_invites`: those put somebody in the organization they belong to, and code that didn't know the
    difference would let a customer into the operator's. `org_id` is the organization the invite started: empty until it
    is used, and the invite is deleted with that organization."""

    __tablename__ = "new_org_invites"

    id = Column(String, primary_key=True, default=lambda: gen_uuid("orginv"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_new_org_invites_org_id"), nullable=True, index=True)
    org_name = Column(String, nullable=False)
    email = Column(String, nullable=False, index=True)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    # The token in the link ZELQORA emailed, as in `org_invites`.
    email_token_hash = Column(String, nullable=True, unique=True, index=True)
    created_by = Column(String, nullable=False)
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    expires_at = Column(UTCDateTime, nullable=False)
    used_at = Column(UTCDateTime, nullable=True)


class PendingSignupDB(Base):
    """A sign-up whose email address isn't confirmed yet (app.services.signup). It has no organization: the account and
    its organization are created when the link is used. Several can wait for one address; the first to confirm gets it."""

    __tablename__ = "pending_signups"

    id = Column(String, primary_key=True, default=lambda: gen_uuid("signup"))
    email = Column(String, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    full_name = Column(String, nullable=True)
    # Of either kind of invite. No foreign key: withdrawing an invite deletes it, which is checked on use.
    invite_id = Column(String, nullable=True)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    expires_at = Column(UTCDateTime, nullable=False, index=True)


class ScimTokenDB(Base):
    """A bearer token an organization's identity provider calls the SCIM API with. The token itself is shown once."""

    __tablename__ = "scim_tokens"

    id = Column(String, primary_key=True, default=lambda: gen_uuid("scim"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_scim_tokens_org_id"), nullable=False, index=True)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    token_hint = Column(String, nullable=False)  # its last 4 characters, to tell two apart
    created_by = Column(String, nullable=True)
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    last_used_at = Column(UTCDateTime, nullable=True)


class ApiKeyDB(Base):
    """A key for an organization's own scripts (app.services.api_keys): it reads the public API and changes nothing. The key
    itself is shown once."""

    __tablename__ = "api_keys"

    id = Column(String, primary_key=True, default=lambda: gen_uuid("key"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_api_keys_org_id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    key_hash = Column(String, nullable=False, unique=True, index=True)
    key_hint = Column(String, nullable=False)  # its last 4 characters, to tell two apart
    cluster_ids_json = Column(Text, nullable=True)  # JSON list: the clusters it may read. NULL: all
    created_by = Column(String, nullable=True)
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    expires_at = Column(UTCDateTime, nullable=False)
    last_used_at = Column(UTCDateTime, nullable=True)


class ScimGroupDB(Base):
    """A group of the organization's identity provider, sent through SCIM (app.services.scim_groups)."""

    __tablename__ = "scim_groups"
    __table_args__ = (UniqueConstraint("org_id", "name_key", name="uq_scim_groups_org_name"),)

    id = Column(String, primary_key=True, default=lambda: gen_uuid("group"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_scim_groups_org_id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    name_key = Column(String, nullable=False)  # the name whatever its case: two groups can't differ by that alone
    external_id = Column(String, nullable=True)
    role = Column(String, nullable=True)  # what an admin here lets its members do; NULL: the group decides nothing
    cluster_ids_json = Column(Text, nullable=True)  # JSON list: in which clusters. NULL: all. Only with a role.
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    updated_at = Column(UTCDateTime, default=utc_now, nullable=False)

    members = relationship("ScimGroupMemberDB", viewonly=True)  # the rows go with the group in the database


class ScimGroupMemberDB(Base):
    __tablename__ = "scim_group_members"

    group_id = Column(String, ForeignKey("scim_groups.id", name="fk_scim_group_members_group_id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(String, ForeignKey("users.id", name="fk_scim_group_members_user_id", ondelete="CASCADE"), primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_scim_group_members_org_id"), nullable=False, index=True)


class TeamDB(Base):
    """Members of the organization whom an admin gives a role and clusters together (app.services.teams). It works like a group of
    the identity provider, but the members are chosen here, and SCIM neither sees nor changes it."""

    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("org_id", "name_key", name="uq_teams_org_name"),)

    id = Column(String, primary_key=True, default=lambda: gen_uuid("team"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_teams_org_id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    name_key = Column(String, nullable=False)  # the name whatever its case
    role = Column(String, nullable=False)
    cluster_ids_json = Column(Text, nullable=True)  # as in ScimGroupDB
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    updated_at = Column(UTCDateTime, default=utc_now, nullable=False)


class TeamMemberDB(Base):
    __tablename__ = "team_members"

    team_id = Column(String, ForeignKey("teams.id", name="fk_team_members_team_id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(String, ForeignKey("users.id", name="fk_team_members_user_id", ondelete="CASCADE"), primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", name="fk_team_members_org_id"), nullable=False, index=True)


class RevokedTokenDB(Base):
    __tablename__ = "revoked_tokens"

    jti = Column(String, primary_key=True, index=True)
    expires_at = Column(UTCDateTime, nullable=False, index=True)
    revoked_at = Column(UTCDateTime, default=utc_now)


class IntegrationConfigDB(Base):
    __tablename__ = "integration_configs"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("intg"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_integration_configs_org_id"), nullable=False, index=True)
    provider = Column(String, nullable=False, index=True)  # slack | pagerduty | opsgenie | alertmanager
    name = Column(String, nullable=False)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    signing_secret_enc = Column(Text, nullable=True)
    created_by = Column(String, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(UTCDateTime, default=utc_now)
    last_used_at = Column(UTCDateTime, nullable=True)


class AuditLogDB(Base):
    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True, index=True, default=lambda: gen_uuid("aud"))
    # The only one that cascades: the log goes with its organization, and in no other way (app.db.audit_guard).
    org_id = Column(
        String, ForeignKey("organizations.id", name="fk_audit_logs_org_id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_id = Column(String, nullable=True, index=True)
    actor_email = Column(String, nullable=True)
    action = Column(String, nullable=False, index=True)
    target = Column(String, nullable=True)
    result = Column(String, nullable=False, default="SUCCESS")
    ip_address = Column(String, nullable=True)
    details = Column(Text, nullable=True)
    prev_hash = Column(String, nullable=False, default="GENESIS")
    entry_hash = Column(String, nullable=True, index=True)
    created_at = Column(UTCDateTime, default=utc_now, index=True)

    __table_args__ = (
        UniqueConstraint("org_id", "prev_hash", name="uq_audit_org_prev_hash"),
        # The newest entry (each append) and the entries since a checkpoint (each check) are found through it.
        Index("idx_audit_org_created", "org_id", "created_at"),
    )


class AuditChainCheckpointDB(Base):
    """An org's latest signed audit anchor, kept so the chain check re-hashes only the entries added since (v4 item 17,
    part B). Signed with the anchor key like exported anchors: someone who can write the database can delete it (the
    next check is then a full one) but can't forge it."""

    __tablename__ = "audit_chain_checkpoints"

    org_id = Column(String, ForeignKey("organizations.id", name="fk_audit_chain_checkpoints_org_id"), primary_key=True)
    anchor_json = Column(Text, nullable=False)
    # The last full check of the org's chain (re-hashing every entry): the worker runs one when it is older than
    # AUDIT_FULL_VERIFY_HOURS, so restarts don't postpone it. NULL: never.
    full_verified_at = Column(UTCDateTime, nullable=True)
    updated_at = Column(UTCDateTime, default=utc_now, onupdate=utc_now)


class AuditExportDB(Base):
    """Where an organization's audit events are sent (roadmap item 22, part A): a Splunk HTTP Event Collector or a
    signed webhook. See app.services.audit_export for how the cursor moves."""

    __tablename__ = "audit_exports"

    id = Column(String, primary_key=True, default=lambda: gen_uuid("aexp"))
    org_id = Column(String, ForeignKey("organizations.id", name="fk_audit_exports_org_id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    kind = Column(String, nullable=False)  # splunk | webhook
    url_enc = Column(Text, nullable=False)
    url_hint = Column(String, nullable=False, default="")
    secret_enc = Column(Text, nullable=False)  # the Splunk token, or the HMAC-SHA256 key for X-Zelqora-Signature
    splunk_index = Column(String, nullable=True)  # NULL: the token's default index
    enabled = Column(Boolean, nullable=False, default=True)
    created_by = Column(String, nullable=True)
    created_at = Column(UTCDateTime, default=utc_now, nullable=False)
    # The last entry the receiver accepted: its entry_hash (GENESIS: none yet) and its time.
    cursor_hash = Column(String, nullable=False, default="GENESIS")
    cursor_at = Column(UTCDateTime, nullable=True)
    last_attempt_at = Column(UTCDateTime, nullable=True)
    last_success_at = Column(UTCDateTime, nullable=True)
    last_error = Column(String, nullable=True)  # NULL once a batch is accepted
    failures = Column(Integer, nullable=False, default=0)  # in a row
    next_attempt_at = Column(UTCDateTime, nullable=True)  # set after a failure


def _install_audit_guards_after_create(target, connection, **_kw) -> None:
    # Tables made by metadata.create_all (tests, local dev) get the same DB-level guard as migration 011.
    from app.db.audit_guard import install_audit_append_only_guards

    install_audit_append_only_guards(connection)


event.listen(AuditLogDB.__table__, "after_create", _install_audit_guards_after_create)


def _decode_persisted_row(raw_json: str, default: dict) -> Optional[dict]:
    import json

    from app.core.crypto import decrypt_secret

    loaded = json.loads(raw_json)
    if not isinstance(loaded, dict):
        return None
    merged = dict(default)
    merged.update(loaded)
    if "api_key" in merged and merged["api_key"]:
        merged["api_key"] = decrypt_secret(merged["api_key"]) or ""
    return merged


def get_persisted_setting_raw(key: str) -> Optional[str]:
    """Returns the raw JSON string stored in SystemSettingDB for key, if any."""
    from app.db.database import SessionLocal, engine

    db = SessionLocal()
    try:
        try:
            row = db.query(SystemSettingDB).filter(SystemSettingDB.key == key).first()
        except OperationalError:
            db.rollback()
            Base.metadata.create_all(bind=engine, tables=[SystemSettingDB.__table__], checkfirst=True)
            row = db.query(SystemSettingDB).filter(SystemSettingDB.key == key).first()
        if row and row.value_json:
            return row.value_json
    except Exception as exc:
        logging.getLogger(__name__).warning("Persisted setting DB operation failed: %s", exc)
    finally:
        db.close()
    return None


def load_persisted_setting_with_raw(key: str, default: dict) -> tuple[dict, Optional[str]]:
    """Loads a persisted setting along with its raw JSON snapshot for multi-worker change detection."""
    raw_json = get_persisted_setting_raw(key)
    if raw_json:
        try:
            decoded = _decode_persisted_row(raw_json, default)
            if decoded is not None:
                return decoded, raw_json
        except Exception as exc:
            logging.getLogger(__name__).warning("Failed to decode persisted setting row: %s", exc)
    return dict(default), None


def load_persisted_setting(key: str, default: dict) -> dict:
    """Loads a persisted JSON dictionary setting from the database with safe fallback and decryption."""
    decoded, _ = load_persisted_setting_with_raw(key, default)
    return decoded


def sync_persisted_setting(key: str, default: dict, target: dict, last_raw: Optional[str]) -> Optional[str]:
    """Refreshes an in-memory setting dict from DB only when SystemSettingDB changed on disk (multi-worker sync)."""
    from app.db.database import SessionLocal, engine

    db = SessionLocal()
    try:
        try:
            row = db.query(SystemSettingDB).filter(SystemSettingDB.key == key).first()
        except OperationalError:
            db.rollback()
            Base.metadata.create_all(bind=engine, tables=[SystemSettingDB.__table__], checkfirst=True)
            row = db.query(SystemSettingDB).filter(SystemSettingDB.key == key).first()
        if row and row.value_json and row.value_json != last_raw:
            decoded = _decode_persisted_row(row.value_json, default)
            if decoded is not None:
                target.clear()
                target.update(decoded)
                return row.value_json
    except Exception as exc:
        logging.getLogger(__name__).warning("Persisted setting DB operation failed: %s", exc)
    finally:
        db.close()
    return last_raw


def save_persisted_setting(key: str, data: dict) -> Optional[str]:
    """Persists a JSON dictionary setting to the database with sensitive field encryption."""
    import json

    from app.core.crypto import encrypt_secret
    from app.db.database import SessionLocal, engine

    db = SessionLocal()
    try:
        to_save = dict(data)
        if "api_key" in to_save and to_save["api_key"]:
            to_save["api_key"] = encrypt_secret(to_save["api_key"])
        payload_str = json.dumps(to_save)
        try:
            row = db.query(SystemSettingDB).filter(SystemSettingDB.key == key).first()
        except OperationalError:
            db.rollback()
            Base.metadata.create_all(bind=engine, tables=[SystemSettingDB.__table__], checkfirst=True)
            row = db.query(SystemSettingDB).filter(SystemSettingDB.key == key).first()
        if row:
            row.value_json = payload_str
            row.updated_at = utc_now()
        else:
            db.add(SystemSettingDB(key=key, value_json=payload_str, updated_at=utc_now()))
        db.commit()
        return payload_str
    except Exception as exc:
        db.rollback()
        logging.getLogger(__name__).warning("Persisted setting DB operation failed: %s", exc)
    finally:
        db.close()
    return None


def load_org_setting(org_id: str, key: str, default: dict, db=None) -> Optional[dict]:
    """Loads an organization-scoped JSON setting from org_settings, returning None if absent."""
    from app.db.database import SessionLocal

    close_after = False
    try:
        if db is None:
            db = SessionLocal()
            close_after = True
        try:
            row = db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id, OrgSettingDB.key == key).first()
        except OperationalError:
            db.rollback()
            bind = db.get_bind()
            Base.metadata.create_all(bind=bind, tables=[OrgSettingDB.__table__], checkfirst=True)
            row = db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id, OrgSettingDB.key == key).first()
        if row and row.value_json:
            return _decode_persisted_row(row.value_json, default)
    except Exception as exc:
        logging.getLogger(__name__).warning("Persisted setting DB operation failed: %s", exc)
    finally:
        if close_after and db is not None:
            db.close()
    return None


def save_org_setting(org_id: str, key: str, data: dict, db=None) -> Optional[str]:
    """Persists an organization-scoped JSON setting to org_settings with sensitive field encryption."""
    import json

    from app.core.crypto import encrypt_secret
    from app.db.database import SessionLocal

    caller_supplied_db = db is not None
    close_after = False
    try:
        if db is None:
            db = SessionLocal()
            close_after = True
        to_save = dict(data)
        if "api_key" in to_save and to_save["api_key"]:
            to_save["api_key"] = encrypt_secret(to_save["api_key"])
        payload_str = json.dumps(to_save)
        try:
            row = db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id, OrgSettingDB.key == key).first()
        except OperationalError:
            db.rollback()
            bind = db.get_bind()
            Base.metadata.create_all(bind=bind, tables=[OrgSettingDB.__table__], checkfirst=True)
            row = db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id, OrgSettingDB.key == key).first()
        if row:
            row.value_json = payload_str
            row.updated_at = utc_now()
        else:
            db.add(OrgSettingDB(org_id=org_id, key=key, value_json=payload_str, updated_at=utc_now()))
        db.commit()
        return payload_str
    except Exception as exc:
        if db is not None:
            try:
                db.rollback()
            except Exception as rb_exc:
                logging.getLogger(__name__).debug("Org setting rollback failed: %s", rb_exc)
        logging.getLogger(__name__).warning("Persisted setting DB operation failed: %s", exc)
        if caller_supplied_db:
            raise
    finally:
        if close_after and db is not None:
            db.close()
    return None

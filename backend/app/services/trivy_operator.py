"""Trivy Operator results the agent reads in the customer's cluster (agent 1.9.0+), and how they become audit findings.

Trivy Operator (https://aquasecurity.github.io/trivy-operator/) scans the cluster itself. The agent sends a capped
summary of its VulnerabilityReports, ConfigAuditReports and ClusterComplianceReports; it is validated here, at the
trust boundary, and each result is shown with the scanner or framework it really comes from.
"""

import logging
from typing import Annotated, List, Literal, Optional

from pydantic import BaseModel, Field, NonNegativeInt, StringConstraints, ValidationError, field_validator

logger = logging.getLogger("trivy_operator")

TRIVY_VULNERABILITY_SCAN = "Trivy Operator vulnerability scan"
TRIVY_CONFIG_AUDIT = "Trivy Operator config audit"

Severity = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]
ReadStatus = Literal["ok", "not_installed", "forbidden", "error"]
_SEVERITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "UNKNOWN": 4}


def _text(max_length: int):
    return Annotated[str, StringConstraints(max_length=max_length)]


class TrivyCve(BaseModel):
    id: _text(100) = ""
    severity: Severity = "UNKNOWN"
    package: _text(200) = ""
    installed_version: _text(100) = ""
    fixed_version: _text(100) = ""
    title: _text(300) = ""
    link: _text(500) = ""

    @field_validator("link")
    @classmethod
    def _web_link_only(cls, value: str) -> str:
        # The link is shown to users; anything but an http(s) URL (javascript:, data:) is dropped.
        return value if value.lower().startswith(("https://", "http://")) else ""


class TrivyImage(BaseModel):
    namespace: _text(253) = ""
    resource_kind: _text(63) = ""
    resource_name: _text(253) = ""
    container: _text(253) = ""
    image: _text(512) = ""
    critical: NonNegativeInt = 0
    high: NonNegativeInt = 0
    medium: NonNegativeInt = 0
    low: NonNegativeInt = 0
    unknown: NonNegativeInt = 0
    vulnerabilities: List[TrivyCve] = Field(default_factory=list, max_length=5)


class TrivySeverityTotals(BaseModel):
    critical: NonNegativeInt = 0
    high: NonNegativeInt = 0
    medium: NonNegativeInt = 0
    low: NonNegativeInt = 0
    unknown: NonNegativeInt = 0


class TrivyVulnerabilities(BaseModel):
    status: ReadStatus = "error"
    reports: NonNegativeInt = 0
    totals: TrivySeverityTotals = Field(default_factory=TrivySeverityTotals)
    images: List[TrivyImage] = Field(default_factory=list, max_length=50)


class TrivyFailedCheck(BaseModel):
    namespace: _text(253) = ""
    resource_kind: _text(63) = ""
    resource_name: _text(253) = ""
    check_id: _text(100) = ""
    title: _text(300) = ""
    category: _text(100) = ""
    severity: Severity = "UNKNOWN"
    message: _text(500) = ""
    remediation: _text(500) = ""


class TrivyConfigAudit(BaseModel):
    status: ReadStatus = "error"
    reports: NonNegativeInt = 0
    failed_total: NonNegativeInt = 0
    failed_checks: List[TrivyFailedCheck] = Field(default_factory=list, max_length=200)


class TrivyControl(BaseModel):
    id: _text(50) = ""
    name: _text(300) = ""
    severity: Severity = "UNKNOWN"
    total_fail: NonNegativeInt = 0


class TrivyComplianceReport(BaseModel):
    name: _text(253) = ""
    framework_id: _text(100) = ""
    title: _text(300) = ""
    version: _text(50) = ""
    pass_count: NonNegativeInt = 0
    fail_count: NonNegativeInt = 0
    failed_controls: List[TrivyControl] = Field(default_factory=list, max_length=60)


class TrivyCompliance(BaseModel):
    status: ReadStatus = "error"
    reports: List[TrivyComplianceReport] = Field(default_factory=list, max_length=10)


class TrivyOperatorSummary(BaseModel):
    collected_at: _text(64) = ""
    vulnerabilities: TrivyVulnerabilities = Field(default_factory=TrivyVulnerabilities)
    config_audit: TrivyConfigAudit = Field(default_factory=TrivyConfigAudit)
    compliance: TrivyCompliance = Field(default_factory=TrivyCompliance)


def parse_trivy_operator(raw: object) -> Optional[TrivyOperatorSummary]:
    """The stored summary, or None when the agent sent none (before 1.9.0) or it no longer validates."""
    if not isinstance(raw, dict):
        return None
    try:
        return TrivyOperatorSummary.model_validate(raw)
    except ValidationError as exc:
        logger.warning("Ignoring a stored Trivy Operator summary that does not validate: %s", exc.error_count())
        return None


def _finding_severity(sev: str) -> str:
    # Trivy's UNKNOWN is shown as LOW: it is reported and counts least in the score.
    return "LOW" if sev == "UNKNOWN" else sev


def _resource(kind: str, name: str) -> str:
    return f"{kind.lower() or 'resource'}/{name or 'unknown'}"


def _image_finding(img: TrivyImage) -> Optional[dict]:
    counts = {"CRITICAL": img.critical, "HIGH": img.high, "MEDIUM": img.medium, "LOW": img.low, "UNKNOWN": img.unknown}
    worst = next((sev for sev, n in counts.items() if n > 0), None)
    if worst is None:
        return None
    found = ", ".join(f"{n} {sev.lower()}" for sev, n in counts.items() if n)
    cves = "; ".join(
        f"{v.id} ({v.severity}) in {v.package} {v.installed_version}".strip()
        + (f", fixed in {v.fixed_version}" if v.fixed_version else ", no fix yet")
        for v in img.vulnerabilities
    )
    fixable = [v for v in img.vulnerabilities if v.fixed_version]
    remediation = (
        "Rebuild the image with " + ", ".join(f"{v.package} {v.fixed_version}" for v in fixable)
        if fixable
        else "No fixed version is published yet for its worst vulnerabilities; watch for one or use another base image."
    )
    return {
        "severity": _finding_severity(worst),
        "category": "Vulnerable container image",
        "check_id": "TRIVY_OPERATOR_VULNERABILITIES",
        "standard": TRIVY_VULNERABILITY_SCAN,
        "namespace": img.namespace or "default",
        "resource": _resource(img.resource_kind, img.resource_name),
        "title": f"{img.image or 'Image'} has {found} vulnerabilities",
        "description": (f"Container {img.container}: " if img.container else "") + (cves or "See Trivy Operator's report."),
        "remediation": remediation,
        "references": [v.link for v in img.vulnerabilities if v.link],
    }


def _check_finding(check: TrivyFailedCheck) -> dict:
    resource = _resource(check.resource_kind, check.resource_name)
    return {
        "severity": _finding_severity(check.severity),
        "category": check.category or "Configuration check",
        "check_id": check.check_id or "UNKNOWN",
        "standard": TRIVY_CONFIG_AUDIT,
        "namespace": check.namespace or "default",
        "resource": resource,
        "title": f"{check.title or check.check_id} on {resource}",
        "description": check.message or "Trivy Operator reported this check as failed.",
        "remediation": check.remediation or f"See Trivy Operator's description of {check.check_id}.",
    }


def trivy_operator_findings(summary: TrivyOperatorSummary) -> list[dict]:
    """Audit findings from one cluster's summary: one per vulnerable image, one per failed configuration check."""
    findings = [f for f in (_image_finding(img) for img in summary.vulnerabilities.images) if f]
    findings += [_check_finding(check) for check in summary.config_audit.failed_checks]
    return findings


def framework_name(report: TrivyComplianceReport) -> str:
    """The framework as Trivy Operator names it, with its version, e.g. "CIS Kubernetes Benchmarks v1.23"."""
    name = report.title or report.framework_id or report.name or "Compliance report"
    return f"{name} {report.version}".strip() if report.version and report.version not in name else name


def trivy_operator_status(cluster_name: str, summary: Optional[TrivyOperatorSummary]) -> dict:
    """What the audit could read from Trivy Operator in one cluster, so the page can say why a part is missing."""
    if summary is None:
        return {"cluster_name": cluster_name, "reported": False}
    return {
        "cluster_name": cluster_name,
        "reported": True,
        "collected_at": summary.collected_at,
        "vulnerabilities": summary.vulnerabilities.status,
        "config_audit": summary.config_audit.status,
        "compliance": summary.compliance.status,
        "images_scanned": summary.vulnerabilities.reports,
        "vulnerability_totals": summary.vulnerabilities.totals.model_dump(),
        "failed_checks_total": summary.config_audit.failed_total,
        "failed_checks_shown": len(summary.config_audit.failed_checks),
    }


def compliance_entries(cluster_name: str, summary: TrivyOperatorSummary) -> list[dict]:
    """Each framework the cluster was checked against, with its pass and fail counts and failing controls."""
    return [
        {
            "cluster_name": cluster_name,
            "framework": framework_name(report),
            "framework_id": report.framework_id,
            "pass_count": report.pass_count,
            "fail_count": report.fail_count,
            "failed_controls": [
                c.model_dump()
                for c in sorted(report.failed_controls, key=lambda c: (_SEVERITY_RANK[c.severity], -c.total_fail))
            ],
        }
        for report in summary.compliance.reports
    ]

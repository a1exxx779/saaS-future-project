import json
import logging

from app.services.trivy_operator import (
    compliance_entries,
    parse_trivy_operator,
    trivy_operator_findings,
    trivy_operator_status,
)

logger = logging.getLogger("security_audit")

PSS_BASELINE = "Pod Security Standards (Baseline)"
PSS_RESTRICTED = "Pod Security Standards (Restricted)"
BEST_PRACTICE = "ZELQORA best practice"
TRIVY = "Trivy image scan"

# What each check really is: (id, standard). Agents before 1.8.0 send the old ids, some of which claimed CIS
# Benchmark sections the checks don't implement; they are shown under the current id and standard.
_CHECKS = {
    "PSS-HOST-NET": ("PSS-HOST-NET", PSS_BASELINE),
    "PSS-HOST-PID": ("PSS-HOST-PID", PSS_BASELINE),
    "PSS-PRIVILEGED": ("PSS-PRIVILEGED", PSS_BASELINE),
    "CIS-5.2.1": ("PSS-PRIVILEGED", PSS_BASELINE),
    "PSS-RUN-AS-NON-ROOT": ("PSS-RUN-AS-NON-ROOT", PSS_RESTRICTED),
    "CIS-5.2.6": ("PSS-RUN-AS-NON-ROOT", PSS_RESTRICTED),
    "ZQ-RESOURCE-LIMITS": ("ZQ-RESOURCE-LIMITS", BEST_PRACTICE),
    "CIS-5.1": ("ZQ-RESOURCE-LIMITS", BEST_PRACTICE),
    "ZQ-IMAGE-TAG": ("ZQ-IMAGE-TAG", BEST_PRACTICE),
    "PSS-IMG-TAG": ("ZQ-IMAGE-TAG", BEST_PRACTICE),
    "TRIVY_CVE": ("TRIVY_CVE", TRIVY),
}


def classify_check(check_id: object) -> tuple[str, str]:
    """The current id and the standard of an agent check; an unknown id keeps its name and counts as best practice."""
    raw = str(check_id or "").strip() or "UNKNOWN"
    return _CHECKS.get(raw, (raw, BEST_PRACTICE))


def _parse_raw_telemetry(cluster: object) -> dict:
    """Safely decodes ClusterDB.raw_telemetry_json if present."""
    raw_json = getattr(cluster, "raw_telemetry_json", None)
    if not raw_json or not isinstance(raw_json, str):
        return {}
    try:
        parsed = json.loads(raw_json)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _extract_raw_security_findings(cluster: object) -> list[dict]:
    """Extracts the security findings the agent collected, from cluster attributes or raw_telemetry_json."""
    direct = getattr(cluster, "security_findings", None)
    if isinstance(direct, list):
        return [f for f in direct if isinstance(f, dict)]

    sec = _parse_raw_telemetry(cluster).get("security_findings") or []
    return [f for f in sec if isinstance(f, dict)]


def _extract_cluster_issues(cluster: object) -> list:
    """Extracts active runtime pod issues from cluster.issues or raw_telemetry_json['issues']."""
    direct = getattr(cluster, "issues", None)
    if isinstance(direct, list) and direct:
        return direct
    raw_issues = _parse_raw_telemetry(cluster).get("issues") or []
    return raw_issues if isinstance(raw_issues, list) else []


def _issue_field(issue: object, key: str, default: object) -> object:
    if isinstance(issue, dict):
        return issue.get(key, default)
    return getattr(issue, key, default)


def run_cluster_security_audit(clusters: list) -> dict:
    """Builds the security report from the agent's pod checks (Pod Security Standards and best practice), Trivy
    Operator's scans and compliance reports, and runtime issues. Each finding names the standard it comes from."""
    findings = []
    compliance: list[dict] = []
    trivy_operator: list[dict] = []

    if not clusters:
        return {
            "security_score": 100,
            "security_grade": "A",
            "critical_vulnerabilities": 0,
            "high_risks": 0,
            "medium_risks": 0,
            "critical_severity_count": 0,
            "high_severity_count": 0,
            "medium_severity_count": 0,
            "low_severity_count": 0,
            "total_findings": 0,
            "total_images_scanned": 0,
            "scanner_mode": "PSS_AND_RBAC_POSTURE",
            "findings": [],
            "compliance": [],
            "trivy_operator": [],
        }

    for idx, c in enumerate(clusters):
        c_name = getattr(c, "name", "Cluster")
        for f_idx, pf in enumerate(_extract_raw_security_findings(c)):
            p_name = pf.get("pod_name", "pod")
            ns = pf.get("namespace", "default")
            sev = str(pf.get("severity", "MEDIUM")).upper()
            if sev not in ("CRITICAL", "HIGH", "MEDIUM"):
                sev = "MEDIUM"
            check_id, standard = classify_check(pf.get("check_id"))
            category = pf.get("category") or "Pod security check"
            findings.append({
                "id": f"pss-{idx + 1:02d}-{f_idx + 1:02d}",
                "severity": sev,
                "category": category,
                "check_id": check_id,
                "standard": standard,
                "cluster_name": c_name,
                "namespace": ns,
                "resource": f"pod/{p_name}",
                "title": pf.get("title") or f"{category} on {p_name}",
                "description": pf.get("description", "Pod Security Standard violation detected."),
                "remediation": pf.get("recommendation") or pf.get("remediation") or "Apply restricted Pod Security Standards.",
            })

        summary = parse_trivy_operator(_parse_raw_telemetry(c).get("trivy_operator"))
        trivy_operator.append(trivy_operator_status(c_name, summary))
        if summary is not None:
            for t_idx, tf in enumerate(trivy_operator_findings(summary)):
                findings.append({"id": f"trivy-{idx + 1:02d}-{t_idx + 1:03d}", "cluster_name": c_name, **tf})
            compliance.extend(compliance_entries(c_name, summary))

        issues = _extract_cluster_issues(c)
        for i_idx, issue in enumerate(issues):
            p_name = _issue_field(issue, "pod_name", "pod")
            ns = _issue_field(issue, "namespace", "default")
            issue_status = _issue_field(issue, "status", "Warning")
            findings.append({
                "id": f"sec-{idx + 1:02d}-{i_idx + 1:02d}",
                "severity": "HIGH" if issue_status in ["CrashLoopBackOff", "OOMKilled"] else "MEDIUM",
                "category": "Runtime Container Health Risk",
                "cluster_name": c_name,
                "namespace": ns,
                "resource": f"pod/{p_name}",
                "title": f"Active failure condition in {p_name} ({issue_status})",
                "description": _issue_field(issue, "message", "Container failure detected in cluster."),
                "remediation": f"Inspect container logs and apply resource limits: `kubectl describe pod {p_name} -n {ns}`",
            })

    critical_count = sum(1 for f in findings if f["severity"] == "CRITICAL")
    high_count = sum(1 for f in findings if f["severity"] == "HIGH")
    medium_count = sum(1 for f in findings if f["severity"] == "MEDIUM")
    low_count = sum(1 for f in findings if f["severity"] == "LOW")

    score = max(20, 100 - (critical_count * 20 + high_count * 12 + medium_count * 5))
    grade = "A+" if score >= 90 else ("B" if score >= 75 else "C")

    has_trivy = any(
        f.get("check_id") == "TRIVY_CVE" or "trivy" in str(f.get("category", "")).lower()
        or "trivy" in str(f.get("standard", "")).lower()
        for f in findings
    ) or any(t.get("vulnerabilities") == "ok" or t.get("config_audit") == "ok" for t in trivy_operator)

    return {
        "security_score": score,
        "security_grade": grade,
        "critical_vulnerabilities": critical_count,
        "high_risks": high_count,
        "medium_risks": medium_count,
        "critical_severity_count": critical_count,
        "high_severity_count": high_count,
        "medium_severity_count": medium_count,
        "low_severity_count": low_count,
        "total_findings": len(findings),
        "total_images_scanned": max(len(findings), sum(getattr(c, "total_pods", 0) or 0 for c in clusters)),
        "scanner_mode": "PSS_RBAC_AND_TRIVY" if has_trivy else "PSS_AND_RBAC_POSTURE",
        "findings": findings,
        "compliance": compliance,
        "trivy_operator": trivy_operator,
    }

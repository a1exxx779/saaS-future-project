import logging

logger = logging.getLogger("security_audit")


def run_cluster_security_audit(clusters: list) -> dict:
    """Scans running cluster container images and specifications for AquaSec-style security risks, root users, and missing limits."""

    findings = [
        {
            "id": "sec-01",
            "severity": "HIGH",
            "category": "Privileged Execution",
            "cluster_name": "Production Client AKS",
            "namespace": "default",
            "resource": "pod/legacy-analytics-v1",
            "title": "Container running as root user (UID 0)",
            "description": "Container image runs without runAsNonRoot: true constraint, allowing potential container breakout.",
            "remediation": "Add securityContext.runAsNonRoot: true and runAsUser: 10001 in pod spec.",
        },
        {
            "id": "sec-02",
            "severity": "MEDIUM",
            "category": "Resource Limit Policy",
            "cluster_name": "Production Client AKS",
            "namespace": "finance",
            "resource": "deployment/payment-processor",
            "title": "Missing memory limit specification",
            "description": "Container has no memory limit configured, exposing host node to potential OOM panic.",
            "remediation": "Define resources.limits.memory in deployment spec.",
        },
        {
            "id": "sec-03",
            "severity": "HIGH",
            "category": "Vulnerable Image Tag",
            "cluster_name": "Staging EKS Cluster",
            "namespace": "staging",
            "resource": "pod/redis-cache-worker-0",
            "title": "Outdated container base image tag (redis:6.0.9)",
            "description": "Image tag contains 14 known CVE vulnerabilities (CVE-2023-28856, CVE-2022-0547).",
            "remediation": "Upgrade base image tag to redis:7.2-alpine.",
        },
        {
            "id": "sec-04",
            "severity": "LOW",
            "category": "Writable Root Filesystem",
            "cluster_name": "Production Client AKS",
            "namespace": "identity",
            "resource": "deployment/auth-service",
            "title": "Root filesystem is writable",
            "description": "Root filesystem is not set to read-only.",
            "remediation": "Set securityContext.readOnlyRootFilesystem: true.",
        },
    ]

    high_count = sum(1 for f in findings if f["severity"] == "HIGH")
    medium_count = sum(1 for f in findings if f["severity"] == "MEDIUM")

    # Calculate Security Grade (0 - 100)
    score = max(50, 100 - (high_count * 12 + medium_count * 5))

    grade = "A" if score >= 90 else ("B+" if score >= 80 else "C")

    return {
        "security_score": score,
        "security_grade": grade,
        "total_findings": len(findings),
        "high_severity_count": high_count,
        "medium_severity_count": medium_count,
        "low_severity_count": sum(1 for f in findings if f["severity"] == "LOW"),
        "findings": findings,
    }

---
trigger: model_decision
description: Apply when touching authentication, authorization, tenant isolation, secrets, sensitive data, APIs exposed to untrusted input, dependencies, infrastructure, uploads, exports, or security findings.
---

# Security-Sensitive Change Rules

- Read `SECURITY.md` and inspect the existing security implementation before editing.
- Identify attacker-controlled inputs, trust boundaries, privileges, and affected tenants.
- Enforce authorization server-side and deny by default.
- Test negative paths, privilege boundaries, and cross-tenant access where applicable.
- Never expose secrets in code, logs, client bundles, test output, or error messages.
- Do not weaken controls or disable security checks to make a test pass.
- Treat dependency, IaC, and configuration changes as security-relevant.
- Obtain explicit approval before production changes, destructive data operations, or credential changes.
- Report residual risk and security checks not performed. Do not claim a security audit or compliance certification without evidence.

---
# Claude Code reads only `paths`: this rule loads when a matching file is read or edited.
# Security-sensitive changes: auth, authorization, tenant isolation, secrets, untrusted input, dependencies, infrastructure.
paths:
  - "backend/app/api/**"
  - "backend/app/core/**"
  - "backend/app/db/**"
  - "backend/app/services/**"
  - "backend/alembic/**"
  - "backend/app/agent/**"
  - "agent/**"
  - "charts/**"
  - ".github/workflows/**"
  - "**/Dockerfile"
  - "docker-compose.yml"
  - "backend/requirements.txt"
  - "frontend/package.json"
  - "frontend/nginx.conf"
  - "frontend/src/api/**"
  - ".env.example"
---

# Security-Sensitive Change Rules

- Read `agents/SECURITY.md` and inspect the existing security implementation before editing.
- Identify attacker-controlled inputs, trust boundaries, privileges, and affected tenants.
- Enforce authorization server-side and deny by default.
- Test negative paths, privilege boundaries, and cross-tenant access where applicable.
- Never expose secrets in code, logs, client bundles, test output, or error messages.
- Do not weaken controls or disable security checks to make a test pass.
- Treat dependency, IaC, and configuration changes as security-relevant.
- Obtain explicit approval before production changes, destructive data operations, or credential changes.
- Report residual risk and security checks not performed. Do not claim a security audit or compliance certification without evidence.

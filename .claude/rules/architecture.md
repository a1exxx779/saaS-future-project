---
# Claude Code reads only `paths`: this rule loads when a matching file is read or edited.
# Architecture changes: module boundaries, shared abstractions, APIs, data flow, dependencies. Not for isolated local fixes.
paths:
  - "backend/app/**/*.py"
  - "backend/alembic/**"
  - "frontend/src/**"
  - "agent/**"
  - "charts/**"
  - "docker-compose.yml"
---

# Architecture Change Review

- First map the current implementation and its real dependency direction.
- Identify affected modules, public contracts, data flow, ownership, and consumers.
- Prefer local changes that preserve established boundaries.
- Avoid introducing a new abstraction or dependency unless it removes demonstrated complexity or enables a required capability.
- Consider backward compatibility, deployment order, data migration, failure modes, and rollback.
- For API or schema changes, inspect all known consumers and versioning conventions.
- Document material decisions and trade-offs in `agents/PROJECT_CONTEXT.md`.
- Never describe a proposed design as existing architecture until implemented and verified.

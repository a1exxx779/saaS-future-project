---
trigger: model_decision
description: Apply when changing system architecture, module boundaries, shared abstractions, APIs, data flow, dependencies, or cross-cutting components. Do not use for isolated local fixes.
---

# Architecture Change Review

- First map the current implementation and its real dependency direction.
- Identify affected modules, public contracts, data flow, ownership, and consumers.
- Prefer local changes that preserve established boundaries.
- Avoid introducing a new abstraction or dependency unless it removes demonstrated complexity or enables a required capability.
- Consider backward compatibility, deployment order, data migration, failure modes, and rollback.
- For API or schema changes, inspect all known consumers and versioning conventions.
- Document material decisions and trade-offs in `PROJECT_CONTEXT.md`.
- Never describe a proposed design as existing architecture until implemented and verified.

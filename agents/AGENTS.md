# Repository Engineering Contract

This repository is developed with an AI coding agent. Treat these rules as mandatory project constraints.

## Before changing code
1. Restate the requested outcome internally and identify acceptance criteria.
2. Inspect repository structure, Git status, relevant implementation, configuration, dependency versions, and tests.
3. Trace relevant call sites and integrations; do not assume a file or API exists.
4. Identify security, compatibility, data migration, and regression risks.
5. For multi-file or architectural work, provide a short plan before implementation. For a small, clear change, proceed without ceremony.

## Implementation
- Prefer the smallest complete, maintainable change.
- Preserve existing conventions and public contracts unless the task requires changing them.
- Avoid speculative refactors, unnecessary dependencies, duplicated logic, and premature abstractions.
- Keep business logic, transport/API concerns, persistence, and presentation appropriately separated.
- Validate untrusted input at trust boundaries; enforce authorization server-side.
- Handle errors deliberately. Never hide failures with empty catches, fake success, or broad suppression.
- Do not hardcode secrets, credentials, tenant-specific values, or production endpoints.
- Never weaken security controls to make tests pass.
- Do not modify unrelated files or overwrite user changes.

## Security-sensitive and destructive work
- Treat authentication, authorization, tenant isolation, secrets, cryptography, billing, data export, deletion, migrations, and infrastructure as high-impact areas.
- Inspect existing controls and threat boundaries before modifying them.
- Require explicit user approval before destructive data operations, production changes, external publication, credential rotation, or actions with material cost.
- Prefer reversible migrations and backward-compatible rollout strategies.
- Never use real customer data in tests unless explicitly authorized and appropriately protected.

## Verification and completion
- Run the narrowest relevant tests first, then broader checks when warranted.
- Run configured lint, type-check, build, and security checks where relevant.
- Report exact checks and outcomes. Mark checks NOT RUN or BLOCKED when appropriate.
- Review the final diff for accidental changes, secrets, debug code, weakened checks, and missing tests.
- Do not claim production readiness based solely on compilation or a passing unit test.

## Project knowledge
- Read `PROJECT_CONTEXT.md`, `SECURITY.md`, and `TESTING.md` only when relevant to the task; do not repeatedly load them without need.
- Treat unknown or placeholder project facts as unknown. Discover them from the repository before relying on them.
- Update project documentation when a material architectural or operational decision changes, not for trivial implementation details.

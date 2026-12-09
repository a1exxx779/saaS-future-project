# ZELQORA

Kubernetes fleet reliability platform: a FastAPI backend, a React/Vite frontend, and an outbound-only agent that runs in customers' clusters, reports telemetry and applies approved fixes. Verified project facts (stack, modules, commands, tenancy, known debt) are in `agents/PROJECT_CONTEXT.md`.

## Always apply
@agents/AGENTS.md
@agents/WORKFLOW.md

## Read when relevant (not loaded automatically)
- `agents/PROJECT_CONTEXT.md`: architecture, module map, verified development commands, tenant isolation, technical debt. Read before relying on any project fact; facts marked Unknown or "owner to confirm" are not established.
- `agents/SECURITY.md`: security requirements, for auth, tenancy, secrets, untrusted input, dependencies or infrastructure.
- `agents/TESTING.md`: test selection and how to report checks.

Rules in `.claude/rules/` load on their own when a matching file is read or edited (architecture, security, testing, Kubernetes operations). Skills in `.claude/skills/` load when used: `zelqora-code-review`, `debug-root-cause`, `implement-feature`.

## Most-used commands
- Backend lint and tests: `python -m ruff check backend/` and `python -m pytest backend/tests`
- Frontend: `npm run --prefix frontend lint`, `npm run --prefix frontend typecheck`, `npm run --prefix frontend test`, `npm run build:frontend`
- Full list, including E2E and security checks: `agents/PROJECT_CONTEXT.md` (Development commands).

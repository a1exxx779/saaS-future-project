# Workflow

How changes move from a request to `main` in this repository. Engineering rules are in `AGENTS.md`; commands and project facts in `PROJECT_CONTEXT.md`.

## Branches and pull requests
- The roadmap is GitHub issue #163 ("v5 item N"), from the December 2026 audit. It follows #75 ("v4 item N"). Work is done **one pull request per roadmap item**; a large item may be split into parts (for example item 23 part A and part B), each its own PR.
- Branch from an up-to-date `main`. Never commit directly to `main`.
- Name the item in the PR title and body (for example "v4 item 23, part B") and say what changed, why, how it was verified, and anything a user or operator must do (for example update the agent).
- **The owner merges. Never merge a pull request**, including your own, and never close one without being asked.
- Pushing a branch and opening a PR for the item you were asked to work on is part of the task. Anything else that publishes or changes shared state (releases, deleting branches, editing issues, re-running deploys) needs the owner's go-ahead.
- Release PRs are created by release-please (`.github/workflows/release-please.yml`) and handled by the owner.

## Commits
- Conventional commit messages: `type(scope): summary`, for example `fix(agent): …`, `feat(remediation): …`, `chore: …`. The body explains why.
- Add the attribution trailer your tool's instructions specify.
- Don't commit `.vscode/` (it is untracked on purpose): stage with `git add -A -- . ':!.vscode'`.
- Many files use CRLF line endings. Keep each file's existing line endings when editing; don't reformat whole files.

## Before you call a change done
1. Run the focused tests for what changed, then the broader checks listed in `PROJECT_CONTEXT.md` (Development commands) that the change touches.
2. Frontend changes: no new inline `style={{…}}`. `node frontend/scripts/check-inline-styles.mjs` is the CI gate; after removing inline styles, lower the baseline with `--update`. No colour literals either: use the tokens in `frontend/src/styles/tokens.css` (`node frontend/scripts/check-hardcoded-colors.mjs` is the gate).
3. Agent changes: edit `backend/app/agent/push_agent.py`, its only source, and bump `AGENT_VERSION` when behaviour changes (see `.claude/rules/kubernetes-operations.md`).
4. E2E (`npx playwright test --config=e2e/playwright.config.js`) needs the backend on 127.0.0.1:8000 and Vite on 127.0.0.1:3000; restart the backend after backend changes (it runs without reload).
5. Report every check as PASS, FAIL, NOT RUN or BLOCKED (see `TESTING.md`).
6. After pushing, watch the PR's CI. A failure is investigated to its cause, not retried or weakened.

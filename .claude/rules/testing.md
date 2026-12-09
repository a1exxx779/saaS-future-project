---
# Claude Code reads only `paths`: this rule loads when a matching file is read or edited.
# Tests, bug fixes, behavior or dependency changes, and preparing a change for completion.
paths:
  - "backend/**/*.py"
  - "frontend/src/**"
  - "agent/**"
  - "e2e/**"
  - "scripts/**"
  - "frontend/package.json"
  - "backend/requirements.txt"
---

# Validation Rules

- Inspect the existing test framework and project scripts before choosing commands.
- Add regression tests for fixed bugs and tests for new behavior.
- Include relevant negative, boundary, and failure-path cases.
- Run focused checks first; expand to broader suites based on impact.
- Report only checks actually executed and their real outcomes.
- Do not delete, skip, weaken, or rewrite assertions merely to make tests pass.
- If a check cannot run, state the exact blocker and leave it marked unverified.

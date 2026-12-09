---
trigger: model_decision
description: Apply when adding or changing tests, fixing bugs, modifying behavior, changing dependencies, or preparing a change for completion.
---

# Validation Rules

- Inspect the existing test framework and project scripts before choosing commands.
- Add regression tests for fixed bugs and tests for new behavior.
- Include relevant negative, boundary, and failure-path cases.
- Run focused checks first; expand to broader suites based on impact.
- Report only checks actually executed and their real outcomes.
- Do not delete, skip, weaken, or rewrite assertions merely to make tests pass.
- If a check cannot run, state the exact blocker and leave it marked unverified.

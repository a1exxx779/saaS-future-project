---
name: debug-root-cause
description: Investigates and fixes a reproducible bug, exception, failing test, performance regression, or unexpected runtime behavior. Do not use for implementing a new feature without a defect to diagnose.
---

# Root-Cause Debugging

1. Capture the exact symptom, error, reproduction steps, environment, and expected behavior.
2. Inspect the stack trace, logs, recent relevant changes, configuration, and affected code paths.
3. Reproduce the issue when practical. If it cannot be reproduced, state the limitation.
4. Form a small set of hypotheses ranked by evidence. Do not randomly edit multiple components.
5. Gather evidence to confirm or eliminate the leading hypothesis.
6. Identify the root cause, not merely the visible symptom.
7. Implement the smallest reliable correction.
8. Add a regression test that fails before the fix where practical.
9. Rerun the reproduction and relevant test/build checks.
10. Report root cause, fix, evidence, validation, and residual uncertainty.

Never suppress the error, weaken validation, or change unrelated behavior merely to obtain a clean run.

---
name: zelqora-code-review
description: Performs a critical review of a diff, pull request, or implementation for correctness, security, regressions, maintainability, and test gaps. Do not use as a substitute for implementing a requested feature.
---

# Engineering Code Review

Review the actual diff and relevant surrounding code. Do not review imagined code or infer behavior without evidence.

Prioritize findings in this order:
1. Critical security or data-integrity defects.
2. Functional correctness and regressions.
3. Authorization and tenant-isolation failures.
4. Reliability, concurrency, and error handling.
5. Performance problems with a credible impact.
6. Maintainability and consistency.
7. Missing or inadequate tests.

For each finding provide:
- Severity: Critical / High / Medium / Low.
- File and line reference when available.
- Concrete failure scenario.
- Why the behavior is incorrect or risky.
- A practical remediation.

Do not report speculative concerns as confirmed defects. Label uncertainty and explain what evidence is missing.

Finish with:
- Findings, ordered by severity.
- Tests/checks inspected or executed.
- Areas not reviewed or not verified.

If no findings are identified, say so without claiming the code is bug-free or secure.

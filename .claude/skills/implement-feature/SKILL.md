---
name: implement-feature
description: Implements a product feature from requirements through code, tests, and verification. Use for new features or meaningful enhancements spanning one or more modules. Do not use for a one-line fix or code review only.
---

# Feature Implementation

## 1. Establish scope
- Identify the user outcome and explicit acceptance criteria.
- Inspect repository instructions, project context when relevant, existing implementation, dependencies, and tests.
- Separate confirmed requirements from assumptions.
- Ask one focused question if ambiguity affects security, data integrity, architecture, cost, or externally visible behavior.

## 2. Plan proportionally
For multi-file work, provide a concise plan listing:
- Intended behavior.
- Affected modules/files.
- Data/API changes.
- Security and compatibility considerations.
- Tests and validation.

Do not create a lengthy plan for a trivial change.

## 3. Implement
- Follow existing patterns and make the smallest complete change.
- Validate untrusted input and enforce authorization at the correct server-side boundary.
- Preserve existing contracts unless explicitly changing them.
- Avoid unnecessary dependencies and unrelated refactors.
- Do not use mocks or placeholders in production paths unless explicitly required.

## 4. Verify
- Add/update tests for acceptance criteria and relevant edge cases.
- Run focused tests, then appropriate lint/type/build/integration checks.
- Inspect the final diff for unrelated edits, secrets, debug code, and weakened controls.
- Fix issues found and rerun affected checks.

## 5. Report
Summarize behavior implemented, important files changed, checks and outcomes, assumptions, and remaining risks. Never claim unexecuted validation.

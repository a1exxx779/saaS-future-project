# Testing and Verification Policy

## Discover the actual toolchain

Before running commands, inspect the package manifest, lockfiles, task runner, CI workflows, test configuration, and contributor documentation. Do not assume commands or tools exist.

Record verified commands here:

- Unit tests: Unknown
- Integration tests: Unknown
- End-to-end tests: Unknown
- Lint: Unknown
- Type check: Unknown
- Build: Unknown
- Dependency/security scan: Unknown

## Test selection

1. Identify behavior changed and its acceptance criteria.
2. Run focused tests for the changed module.
3. Add or update tests for new behavior, regressions, edge cases, and failure paths.
4. For authorization or tenant-scoped behavior, test denied access and cross-tenant access.
5. Run broader suites and build checks when impact warrants them.

## Test quality

- Tests must verify observable behavior, not merely implementation details.
- Include invalid input, boundary conditions, error handling, and permission failures.
- Avoid flaky timing assumptions and shared mutable test state.
- Use isolated test data and deterministic fixtures.
- Do not use production secrets or customer data.
- Do not weaken assertions or delete tests to obtain a green run.
- Frontend coverage has floors (`test.coverage.thresholds` in `frontend/vite.config.js`). Don't lower one to get a green run: add the missing tests. Raise a floor when coverage has risen for good (keep it about a point under, since coverage moves a few tenths between runs).

## Tests by hand

`docs/MANUAL_TESTS.md` has the steps to try each capability on a real cluster. When a change adds a capability, or changes a button, a waiting time or what a fix does, change its test there too.

## Reporting

For each check, report one of:

- PASS — executed and passed.
- FAIL — executed and failed; include the relevant failure.
- NOT RUN — not executed.
- BLOCKED — unable to execute; explain the blocker.

A successful build does not prove runtime correctness. A passing unit test suite does not prove integration, security, or production readiness.

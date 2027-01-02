# Security Engineering Requirements

These are baseline engineering requirements. Apply controls proportionally to the actual product architecture and threat model; do not claim a control exists until verified.

## Trust boundaries and tenancy
- Identify trust boundaries between browser/client, API, workers, storage, integrations, and infrastructure.
- Enforce tenant authorization on the server for every tenant-scoped read and write.
- Derive tenant identity from a trusted authenticated context, not an untrusted request field alone.
- Test cross-tenant access attempts, including object identifiers, nested resources, exports, background jobs, caches, and search.
- A member can be limited to some clusters of their organization. Enforce it like tenancy, and test a limited member on every new route, cache, export, live update and background answer (`agents/PROJECT_CONTEXT.md`, Tenant isolation).
- A role holds for some clusters only when it comes from a team: an operator can be a viewer elsewhere. A route that changes something must ask `require_role("operator")`, which hides the other clusters; a check of `user.role` alone is not enough.
- An organization's API keys only read, and only `/api/public/v1`. Never let a key approve, start or change anything, and never accept one on another route.
- Avoid leaking tenant existence or sensitive metadata through errors, timing, logs, or analytics.

## Customer cluster access (ZELQORA)
- ZELQORA is a hosted service. A customer's real cluster connects through the agent, which only makes outbound calls and is read-only unless the customer chooses otherwise. The hosted service must not need inbound access to customer clusters.
- The agent never reads Secrets. To see when a certificate expires it opens the addresses in the status of the cluster's Ingresses and Gateways (`open_address` in `push_agent.py`): a TLS handshake only, never to a loopback or link-local address, and customers can turn it off (`checkAddressCertificates`). Keep it that narrow.
- Do not add features that make the hosted service store cluster credentials or call customer API servers. Kubeconfig connections exist for demos, local development and self-hosted trials only, behind `KUBECONFIG_CLUSTERS_ENABLED` (off outside development); keep every path that accepts or uses a kubeconfig behind that check.
- Delete credentials as soon as they are no longer needed: a cluster's stored kubeconfig is deleted when its agent takes over, and with the cluster.
- Actions sent to the agent are signed and checked against the agent's reported permissions before they are queued. The Ed25519 signing key (`ACTION_SIGNING_PRIVATE_KEY`) must never be stored in the database or sent to clients: a copy of the database must not be enough to make an agent change a cluster. Don't reintroduce a signature keyed on anything the database holds (such as the token hash).

## Identity and access
- Centralize authorization decisions and apply least privilege.
- Deny by default when authorization is missing or ambiguous.
- Validate authentication and session handling against the chosen identity provider's current documentation.
- Protect privileged actions with appropriate re-authentication, MFA, audit logging, and separation of duties where required.
- Never log passwords, tokens, session cookies, private keys, recovery codes, or secrets.

## Input, APIs, and browser security
- Validate input at server-side trust boundaries using the project's established validation approach.
- Use parameterized database operations and context-appropriate output encoding.
- Apply CSRF protections where cookie-based authentication makes them relevant.
- Configure CORS narrowly; do not use permissive wildcard policies with credentials.
- Defend against SSRF, injection, path traversal, unsafe deserialization, file-upload abuse, and resource exhaustion where applicable.
- Apply rate limits and request size/time limits to sensitive or expensive endpoints.

## Secrets and cryptography
- Never commit secrets or place them in frontend bundles.
- Use approved secret storage and rotation mechanisms.
- Prefer maintained, standard cryptographic libraries and protocols; do not design custom cryptography.
- Verify TLS and certificate-validation behavior; do not disable verification to bypass errors.
- Use modern password hashing through established libraries if the application manages passwords.

## Data protection and auditability
- Minimize collection, retention, and exposure of sensitive data.
- Define access controls and retention for logs, telemetry, backups, exports, and support tooling.
- Audit security-relevant events without recording credentials or unnecessary sensitive payloads.
- Treat security findings and customer telemetry as potentially sensitive data.
- Ensure deletion, export, and retention behavior is consistent across primary storage, replicas, caches, and backups where applicable.

## Dependencies and infrastructure
- Verify dependency provenance, maintenance status, versions, and known vulnerabilities before adding or upgrading critical packages.
- Use least-privilege service identities and narrowly scoped network access.
- Keep development, staging, and production credentials and resources separated.
- Review IaC changes for public exposure, privilege escalation, destructive replacement, and unintended cost.

## Security verification
For security-sensitive changes, add negative tests and abuse-case tests, not only happy-path tests.
Record what was checked, what was not checked, and any residual risk.
Never claim a penetration test, audit, certification, or compliance status that did not occur.

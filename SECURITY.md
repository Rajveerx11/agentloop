# Security policy

Security fixes target the current `main` branch. Report suspected vulnerabilities privately through [GitHub private vulnerability reporting](https://github.com/Rajveerx11/agentloop/security/advisories/new). Include the revision, platform, impact and a minimal sanitized reproduction. Do not send secrets or real session data. Do not post sensitive details in issues or pull requests.

## Trust boundaries

- This is a single-user local tool. Keep databases and backups private: SQLite is not encrypted. Hashed identifiers are not anonymous. Use a dedicated database per project.
- Install hooks only from a reviewed checkout. Verify the exact command in your client. Never bypass client trust. The hook processes user inputs locally; normal model requests and injected advice can still reach the selected provider.
- Only import trusted, redacted evidence. Approval is manual by default; auto-apply is optional. Evaluation records are not signed attestations.
- Treat generated code as untrusted. Never run model output directly on the host. The limited Linux grader is not a guarantee against hostile programs or kernel issues. Do not expose it as a public execution service.
- If a tip causes harm, roll it back, disable automatic activation and inspect the audit history. If a credential is exposed, revoke it before discussing the incident.

See [daily setup and removal](docs/daily-workflow.md) and [architecture](docs/architecture.md).

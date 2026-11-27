# Repository guidance

1. Read the root [README.md](README.md) before substantive changes. Follow its directory links and read the applicable local READMEs before editing.
2. Follow the documented dependency direction and local coding conventions. Reuse existing functions, contracts, and patterns before adding alternatives. Keep dependencies and abstractions proportionate to the change.
3. Preserve working behavior, public interfaces, and historical market or research data unless the task explicitly changes them. Preserve compatibility with existing partitions and raw references.
4. Update relevant tests when behavior changes. Run the targeted tests and the offline regression suite. Use temporary directories for tests and an isolated data root for live checks. Report any behavior that remains unverified.
5. Update the affected READMEs when architecture, functionality, interfaces, or conventions change. Keep [APP_OVERVIEW.md](APP_OVERVIEW.md) aligned with implemented behavior and distinguish fixture evidence from live evidence.
6. Use [MVP_PLAN.md](MVP_PLAN.md) for scope and acceptance criteria. Update the plan only when requested. Keep generated data, logs, databases, and environment files out of Git.

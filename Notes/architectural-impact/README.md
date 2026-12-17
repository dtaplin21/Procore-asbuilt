## Architectural Impact

Put system-level documentation here:
- Cross-cutting impacts (auth, logging, DB, jobs, integrations)
- Tradeoffs and alternatives considered
- Dependency graph changes
- Scalability/performance implications

Use [`Notes/TEMPLATE_FEATURE_DOC.md`](../TEMPLATE_FEATURE_DOC.md) as a starting point and keep this folder focused on *architecture and tradeoffs*.

**Maintenance:** When you add a doc here, list it in this README. See [`Notes/DOC_MAINTENANCE.md`](../DOC_MAINTENANCE.md).

### Current docs

| File | Topic |
|------|--------|
| [`offline-field-sync-decisions.md`](./offline-field-sync-decisions.md) | Locked decisions: append-only markups, revision mismatch, offline auth, High `registered_devices` |
| [`error-handling-decisions.md`](./error-handling-decisions.md) | Cross-cutting error-model decisions, tradeoffs, security notes |
| [`construction-data-security.md`](./construction-data-security.md) | Audit and order of work for construction drawings, inspection files, findings, and Procore access |

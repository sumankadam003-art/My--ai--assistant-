# Neha Toolbox

Toolbox adds a validated tool catalogue to Neha's existing capability, planning,
authorization, and central execution pipeline. It does not replace those systems.

## Package layout

Each tool has its own directory under `src/toolbox/packages/`:

```text
packages/
  date_today/
    manifest.json
    date_today.py
  calculator/
    manifest.json
    calculator.py
```

A manifest declares a stable tool ID, description, input/output schemas,
execution target, permissions, risk, approval requirement, and handler reference.

## Integrated execution boundary

- `ToolboxRegistry` discovers and validates manifests. It never imports handlers.
- `UnifiedCapabilityRegistry` exposes validated Toolbox metadata to discovery.
- `ActionBrain` can plan only IDs in the trusted catalogue and validates arguments.
- `CentralAuthorizationService` enforces owner identity, permissions, and approval.
- `CentralExecutionEngine` checks the declared execution target before dispatch.
- `ToolboxRuntime` validates input and output schemas and executes only handlers
  explicitly registered in the application-owned allowlist.

The manifest's `handler` value is never dynamically imported or evaluated.
Adding a new executable handler requires a deliberate code change to the
application allowlist and corresponding tests. Unknown or third-party handler
references remain non-executable.

Low-risk tools may execute without a separate approval receipt only after the
chat plan itself has received explicit owner confirmation. Medium, high, and
critical risk tools require a central one-time approval receipt. Permissions
are checked against Neha's existing owner permission policy.

## Current first-party tools

- `utility.calculator`: bounded arithmetic evaluator; no Python eval/exec.
- `system.date_today`: returns the backend runtime's local ISO date and timezone.

These tools run through the same planner, owner authorization, execution engine,
and execution journal as the rest of Neha. Android actions retain their existing
handoff and verification rules.

## Adding a tool

1. Add a package directory and a schema-version-1 `manifest.json`.
2. Add implementation code and focused unit tests.
3. Review its permissions, risk, approval policy, input/output schemas, and
   execution target.
4. Add its exact handler reference to the application-owned allowlist in
   `src/toolbox/runtime.py`.
5. Add integration tests for planning, authorization, target enforcement,
   runtime output validation, and failure behavior.

Never install unknown handler code directly into the backend process. Python
modules run with backend privileges; a manifest validation check is not a
sandbox or isolation boundary.

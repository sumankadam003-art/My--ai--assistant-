# Neha Toolbox (foundation)

Toolbox is an additive catalogue for owner-installed tool packages. It does not
replace the existing CapabilityRegistry, ActionBrain, authorization service,
or CentralExecutionEngine.

## Package layout

Each tool lives in its own directory under `src/toolbox/packages/`:

```text
packages/
  date_today/
    manifest.json
    <module>.py
  calculator/
    manifest.json
    <module>.py
```

A manifest is the tool's profile: stable ID, description, input/output schemas,
execution target, permissions, risk, approval requirement, and handler
reference. IDs must be unique.

## Current boundary

This foundation only discovers and validates JSON profiles. It deliberately
does **not** import or execute `handler.py`. A manifest is untrusted metadata,
not permission to run code. The next integration stage must route approved
profiles through Neha's existing authorization and execution path and define
how trusted handlers are installed.

Do not install third-party or unknown handler code in the backend process.
Python modules execute with the backend's privileges; a future third-party
tool system needs an actual isolation boundary, not just a manifest check.

## Add a profile

1. Create a new directory under `packages/`.
2. Add a `manifest.json` using the schema-version-1 profile format.
3. Add the handler implementation for later trusted integration.
4. Reload Toolbox and inspect both registered profiles and validation errors.

Toolbox currently does not make a profile executable or expose it to the chat
planner. Existing Neha actions remain unchanged.

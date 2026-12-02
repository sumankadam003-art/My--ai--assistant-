# Neha App Connector Framework

## Purpose

Neha uses one stable connector contract for different apps. Adding a supported
app should require a new adapter and its tests, not changes to Neha's reasoning,
memory, or shared permission system.

## Architecture

- **Neha core** decides what the owner requested; it does not contain app-specific UI logic.
- **AppConnectorRegistry** stores explicitly registered, trusted adapters.
- **AppCapability** declares each operation, its permissions, and whether owner approval is required.
- **AppConnector** defines connect, disconnect, connection-state, capability discovery, and execution.
- **ConnectorExecution** is a typed result. A connector may report `completed` only with `verification="verified"`.
- **Permission checker** must explicitly authorize every declared permission. Missing or failing permission checks deny execution.

## Add a new app

1. Create a separate adapter module for the app.
2. Give it a stable lowercase `app_id` and readable `display_name`.
3. Declare only capabilities the adapter truly supports.
4. Implement connection state and action execution.
5. Return a verified completion only after independently reading back evidence that the requested action succeeded.
6. Register the adapter from trusted application startup code.
7. Add unit tests for connection failure, unsupported actions, permission denial, approval, execution errors, and verification.
8. Test on a physical device before enabling unattended actions.

Example capability IDs should be namespaced, such as `lords_mobile.read_shield`,
`youtube.search`, or `calendar.create_event`. The examples are naming
illustrations, not implemented integrations.

## Security rules

- No arbitrary plugin-file imports or AI-generated code execution.
- No app credential scraping, private APIs, client injection, or app-file modification.
- Permission checks fail closed.
- Actions requiring approval cannot run without owner approval.
- A tap, click, or successful API response is not proof of the resulting state.
- Each adapter must report unavailable or unverified states honestly.
- Disconnecting an app prevents further actions through the registry.

## Current implementation boundary

The generic Python connector contract and its registry are implemented and
unit-tested with a fake connector. The existing Lords Mobile renewal coordinator
still has its own game-specific adapter protocol and has not yet been migrated
to this common contract. There is no real Android accessibility adapter,
foreground service, screen reader, or in-game action implementation yet.
Therefore this framework is **not yet ready for real app control** and must not
be relied on for shield protection.

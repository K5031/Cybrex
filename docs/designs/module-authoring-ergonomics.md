# Module authoring ergonomics

**Status: Implemented.** The user approved a small checker, a public
tool-authoring path, and runnable starter modules.

## Purpose

Make a first module easy to validate without launching the assistant, while
keeping the neutral runtime and module-owned protocol vocabulary intact.

## Design

- `kayden module check PACKAGE [--options JSON] [--verbose]` loads one installed entry-point
  factory, constructs it, and validates its declarations with the same runtime
  composition rules used at startup. It does not attach, activate, or run tasks.
  Missing external requirements are represented by inert declarations, and the
  result states that real provider matching remains unchecked. Provider
  constructors may still have effects; authors should keep them light. The
  checker calls `stop()` after validation. An optional
  `--config PATH` mode constructs enabled modules and validates real bindings
  without activation. It may be slow when constructors load models or hardware.
- `kayden.tools.tool(...)` is the public, optional builder for one
  model-callable tool. It accepts one function schema and handler, derives the
  model-visible name from the schema, and creates an ordinary `Contribution`.
  Modules still offer the published `ToolProvider` protocol. Existing direct
  `Contribution` authoring stays valid. Passive definitions remain in
  `kayden.protocols.tools`; the neutral runtime gains no tool branch.
- An installable example distribution contains one request provider, one tool,
  and one generic frontend control. Each uses ordinary entry points and public
  runtime/protocol APIs. Its README gives check and configuration commands;
  CI installs the distribution and checks all three entry points.

## Constraints and trade-offs

The isolated checker cannot prove that a real composition has compatible
providers or valid bindings; startup still validates those. It must never call
`attach`, `activate`, `tasks`, or provider operations. It checks model tool
schema shape where the published tool protocol requires one, without claiming
to validate arbitrary JSON Schema semantics. The tool builder is an optional
public application convenience, separate from passive protocol definitions
and the neutral `kayden_runtime`.

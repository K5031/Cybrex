# Frontend API and contributions

**Status:** Implemented, with a deliberately narrow contribution model.

## Purpose

Frontends should be replaceable without knowing application-runtime internals.
At the same time, a module should be able to expose an ordinary user control,
such as microphone mute, without adding a feature-specific method to every
frontend interface.

These are separate contracts:

- The optional `FrontendInterface` helper declares the conversation requirement
  and a main-thread task that runs `run(api)`.
- `FrontendAPI` carries local widget commands/events; inter-module communication
  uses the module-owned conversation data protocol.
- `ControlContribution` is an optional local builder for a generic data
  Contribution under the module-owned controls protocol.

## Frontend API

Commands travel from a frontend through a runtime-owned connection. They cover
message submission, interruption, model and module selection, input capture, contributed-control
invocation, and permission resolution.

Conversation commands are data requests to the selected workflow; updates return
through declared protocol-event subscriptions. Module changes,
control invocation, and permission replies are handled by host services.

Events travel through the connection to the frontend. They carry identity and
configuration, restored and live conversation content, status, tool activity,
capture state, contributed controls, and permission requests.

The API is transport-neutral in shape but currently in-process. A frontend may
subscribe one event listener. Events published before subscription are queued
and replayed once, allowing configuration and transcript restoration before a
platform event loop starts. The workflow owns a local data publisher; it never
receives the connection or a callback. Only an active host-launched
attachment can open a user connection through its port.

```text
Qt / TUI / Tauri
    | typed commands
    v
 FrontendAPI
    ^
    | typed events
host and selected conversation workflow
```

This boundary is intended to make a future separate-process or remote frontend
possible without exposing the application object graph, but no network protocol
or compatibility-version scheme exists yet.

## Control contributions

A contributing module offers Controls and returns generic Contribution values
from `contributions()`. The optional local builder's `registration()` constructs
these registrations. Each contribution declares:

- a namespaced ID and human-readable label;
- a generic kind: button, toggle, or selection;
- a placement hint: header, composer, or menu;
- current value, enabled state, icon hint, and selection options;
- an invocation callback owned by the provider;
- optional operation metadata for permission policy.

The common communication runtime registers contributions by module owner,
rejects duplicate IDs or unsupported values, publishes presentation-only
descriptors, and retains the callbacks privately. A frontend renders only the
generic controls it understands. On interaction it sends `InvokeControl`; the
application forwards its generation-bearing discovery address, the runtime
authorizes/routes the invocation, and the application republishes control state.
An explicitly stale address cannot select a replacement owner with the same ID.
Control invocation and module replacement share a safety gate, so a contributing
module cannot be stopped while its callback is running.

The provider owns the authoritative state. A frontend must not maintain a
separate mute/model/etc. truth beyond temporary display state.

Control contributions are not frontend modules. The communication runtime is
their registry and frontends are currently their presentation consumers.
Modules inspect only contribution kinds on declared resolved requirements, and
receive descriptors/addresses rather than provider callbacks.
Additional contribution types may be introduced only for a concrete
cross-module need, with their own typed contract; this is not intended to become
an untyped universal UI description language.

## Module switching

Module discovery and switching are runtime functionality exposed through generic
frontend commands and events, not Qt-only behavior. The runtime publishes a
catalog of configured instances and installed packages. A frontend
chooses how to present it and submits a complete selection update; the runtime validates,
prepares, swaps, persists, and republishes configuration.

## Invariants

- Frontends communicate through typed commands and events, not runtime internals.
- Frontends never receive provider callbacks or module instances.
- Contribution IDs are namespaced and unique among active providers.
- A contribution descriptor contains data only; execution remains runtime-side.
- Provider modules own control state and behavior.
- Permission checks occur before a contributed callback runs.
- Removing or swapping a provider removes its controls in the activated snapshot
  and refreshes the attached frontend.
- Unsupported optional controls may be omitted by a less capable frontend; core
  conversation behavior must remain usable.

## Trade-offs and limits

A small generic vocabulary keeps frontends independent, but cannot express an
arbitrary custom interface such as a rich memory editor or 3D visualization.
Those should not be forced into `ControlContribution`; a concrete need should
first define a constrained contribution contract.

The API currently supports one attached event subscriber, and lifecycle still
assumes an in-process frontend. Multi-client state synchronization and remote
transports remain future work. Workflow communication already uses
the common data-protocol router; configuration/permission presentation remains
in the application embedding. The routing foundation and lifecycle limits are
described in [Module communication architecture](module-communication.md).

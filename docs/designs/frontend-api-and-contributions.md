# Presentation and control contributions

**Status: Implemented.** The earlier host-owned frontend API is removed.

## Purpose and boundary

Qt, TUI, and Tauri are ordinary modules. Each declares requirements,
subscriptions, host-service permissions, and a main-thread task using the same
components as other modules. They require the module-defined Conversation and
Controls protocols, subscribe to conversation updates and composition changes,
and use their owner-scoped ports to call, discover, and invoke. The runtime does
not recognize a frontend module category or create frontend connections.

The bundled frontends share internal conversion code in
`support/conversation_attachments.py`. It translates presentation commands to
validated port calls and data events to
local widget events. Its `WidgetSession` is a private, in-process event replay
buffer for a platform widget loop; it is not a module communication channel and
the host never holds it. A third-party module can implement the same protocols
without using the helper.

The Conversation provider owns the presentation snapshot, transcript replay,
model and capture status, and permission replies. It publishes updates through
its protocol. A composition subscription reconnects a running UI task after
the Conversation provider is replaced. Module catalog and selection use generic,
declaration-gated host services available to any module; the host does not
inspect widget commands. A later separate configuration provider could replace
those services without changing the ordinary frontend module model.

## Control contributions

Any module may offer Controls and register generic control contributions. The
optional `ControlContribution` builder declares a namespaced ID, label, button,
toggle or selection kind, placement, current value, enabled state, and handler.
The runtime publishes data-only descriptors and generation-bearing addresses;
handlers remain private to their provider. A consumer discovers them through a
declared Controls requirement and invokes the exact address through its port.
The runtime checks policy before calling the handler. The provider owns state;
consumers refresh descriptors after invocation. An address from a replaced
provider is rejected rather than silently retargeted.

`Port.invoke_user_action` is the same user-origin contribution ingress for any
configured user-input module, including a terminal or voice module. It cannot
be called during preparation, and discovery/ownership validation and permission
checks occur at the execution boundary. The current in-process trust model
cannot prove that a Python module received a real user gesture. Untrusted
third-party code requires process isolation; the broker is cooperative policy
enforcement, not a sandbox.

## Invariants and limits

- A frontend receives no provider objects or callbacks.
- Conversation commands and updates cross the same validated router as other
  modules; local widget DTOs are optional adapters.
- The host contains no frontend-specific command switch, connection registry,
  lifecycle hook, or `frontend_api_version` gate.
- Swaps clean up owner-scoped routes and contributions and notify dynamic
  subscribers.
- An unavailable permission prompt provider denies requests that require asking.
- Only one main-thread event-loop task may run in a composition. Remote and
  simultaneous multi-client frontends need additional work.

The common control vocabulary intentionally cannot represent arbitrary custom
interfaces. Add a concrete protocol or contribution kind when a real use case
requires one.

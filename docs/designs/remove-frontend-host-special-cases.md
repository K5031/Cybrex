# Remove frontend-specific host wiring

**Status: Implemented.** The target and migration below record the reviewed
design; the implementation notes describe the resulting boundary.

## Purpose and former coupling

The neutral `kayden_runtime` host knows no assistant capabilities, but Kayden's
application host still knows frontend commands and owns `FrontendAPI`
connections. `application/host.py` branches on permission replies, control
invocation, and module selection; it also publishes control snapshots and
implements `open_connection`, `close_connection`, `identity`, `catalog`, and
`has_connections` host services. The conversation module depends on several of
those services. This is an application-specific wiring path outside ordinary
protocol routing, even though frontend modules themselves are replaceable.

## Target boundary

There is no architectural frontend category. Qt, TUI, and Tauri use exactly
the same `Offer`, `Requirement`, `Contribution`, `Subscription`, `Task`, and
owner-scoped port mechanisms available to every module. A module may request a
main-thread task or receive events under the same rules as any other module.
No `frontend_api_version`, frontend-only lifecycle hook, frontend-only port
method, `open_connection` host service, or host-created `FrontendAPI` remains.
Private widget adapters are ordinary implementation details, not a second
module communication API.

A UI module declares its requirements and subscriptions, calls selected
providers through its port, and receives validated protocol events. Other
modules may consume the same protocols without becoming frontends. The
conversation module owns its conversation state and presentation snapshot.
Generic runtime mechanisms own module lifecycle, contribution discovery,
authorization, and routing; no assistant protocol name or frontend class is
added to `kayden_runtime`.

The application-specific operations formerly mixed into the host now have
explicit owners:

| Operation | Implemented owner |
| --- | --- |
| Submit, interrupt, model selection, transcript restoration | Conversation provider and its declared requirements/events |
| Control discovery and refresh | Conversation discovers contributions through its Controls requirement and publishes a presentation update; the UI attachment refreshes after invocation; contributing modules retain state |
| Module catalog and selection | Generic declaration-gated host services for the configured composition manager |
| Permission prompt display and reply | Conversation provider offers the generic runtime prompt protocol |
| Assistant name | Generic `setting` host service read by Conversation |

The permission path is a trust boundary: a model cannot set `origin=user` in a
protocol payload to alter policy. `Port.invoke_user_action` constructs the
invocation context within the runtime for a contribution invocation. It is
available to any module using the same requirement and port machinery, including
voice or terminal input. The router validates the live owner and exact
contribution address/arguments, then checks policy at execution. In-process
modules are trusted Python code, so the runtime cannot verify a physical user
gesture or prevent a malicious module from calling that method; true isolation
is outside this design. Prompt absence, detachment, and shutdown deny pending
approvals.

## Incremental migration

1. Make each UI module use its port for the existing typed widget interactions.
   Preserve startup replay and close behavior using ordinary provider snapshots
   and subscriptions. Any widget adapter remains private to its module.
2. Move conversation snapshot/connect behavior to its module-defined protocol
   path. On provider replacement, the frontend reconnects through its declared
   requirement after the composition change. Keep the bounded transcript and
   current model/capture presentation behavior.
3. Route controls through declared discovery/invocation, preserving owner
   generations, permission checks, and authoritative refresh. Expose catalog
   and selection through a separate application module or protocol provider,
   rather than `Runtime._open_connection` command dispatch.
4. Keep the permission broker's trusted ask callback, but route it to the
   configured prompt provider through a declared contract. Reuse a generic
   trusted external-input boundary for user-origin operations. Remove frontend
   command/event imports and connection state from the application host once
   UI, controls, configuration, and prompts no longer depend on them.
5. Test Qt, TUI, and Tauri command/event behavior, replacement and detachment,
   stale control addresses, permissions, and a composition with no UI module.
   Also test a non-UI module consuming the same presentation protocol and a
   non-UI input module using the same trusted ingress path. Retain the
   standalone non-AI runtime acceptance test.

Do not treat a partial migration as completion: moving `FrontendAPI` to another
folder while retaining the host command switch would preserve the same coupling.
Protocol identities and payloads may need an explicit versioned change if their
public operations change. Existing configuration IDs, credentials, memory data,
and user-facing behavior must be preserved.

## Trade-off

The former host-created connection was simple and centralized UI coordination.
Removing it gives all modules the same composition rules, but requires more
explicit protocol state/reconnection behavior. A small trusted host boundary
remains necessary for user-origin authorization; it is generic rather than
frontend or assistant specific.

## Implementation notes

The Kayden application host is a thin bootstrap subclass of the neutral
runtime. `kayden_runtime` owns generic lifecycle, policy, and governance
contracts (`PermissionPrompt` and `Diagnostics`). The Conversation module offers
those contracts and publishes presentation data through its own Conversation
protocol. Qt, TUI, and Tauri declare the same kind of requirements,
subscriptions, tasks, and host-service permissions as other modules. Their
optional `WidgetSession` is constructed within the attachment task solely to
buffer local widget events and commands.

The reviewed proposal suggested a separate configuration provider for catalog
and selection. The incremental implementation retained `catalog`,
`apply_composition`, `setting`, and `refresh_contributions` as generic,
declaration-gated host services. They are available to any module with the
corresponding declaration, and the host never checks for a frontend category.
This preserves configuration persistence without adding another module or
protocol. Moving configuration into an ordinary provider remains possible.

The single main-thread task rule and in-process trusted-module security model
remain. A module can render no UI at all and still consume presentation events
or invoke controls through the same contracts.

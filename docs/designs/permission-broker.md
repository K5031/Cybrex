# Permission broker

**Status:** Implemented as cooperative policy enforcement, not sandboxing.

The broker is implemented in `kayden_runtime.permissions`. Python-protocol
requests and contributions use system origin with requester identity in the
execution context. The generic `Port.invoke_user_action` entrypoint supplies
user origin for that exact contribution invocation only; nested calls do not
inherit consent.
Embeddings may supply a headless ask responder without installing a frontend.

## Purpose

The model may propose an operation, but the runtime decides whether it is allowed
to execute. The same authorization boundary also applies to user-facing controls
so Kayden does not develop separate policy paths for model and frontend actions.

The broker separates:

- **operation definition:** stable ID, label, effects, default decision, preview;
- **policy:** allow, ask, or deny for an exact operation ID;
- **invocation context:** trusted origin and whether consent was explicit;
- **arguments:** the exact proposed target and values.

Effects classify behavior for explanation and future policy. They do not choose
the decision by themselves.

## Authorization flow

```text
operation + arguments + runtime-assigned context
                       |
                       v
                permission broker
                /       |       \
             allow     ask      deny
               |        |         |
               | prompt provider  +--> reject
               |        |
               +--- authorized ---> execute
```

Rules in configuration override an operation's declared default. With `ask`, the
runtime creates a request containing a deep copy of the arguments and calls an
optional provider of its generic `PermissionPrompt` contract. The provider
returns allow-once or deny. If no provider is available, `ask` denies.

The runtime assigns invocation origin; protocol payloads cannot claim user
origin. A trusted in-process module can use the generic user-action port method,
so this is cooperative policy enforcement rather than proof of a user gesture.
`origin="user"` and `explicit=True` describe the interaction but do not grant a
universal bypass. A normal mute click can have an allow-by-default operation,
while a dangerous click may still ask.

## Enforcement points

The ordinary tool-service module forwards contributed tool invocations to the
port, which authorizes immediately before the private execution callback.
Contributions supply argument-specific operation metadata and previews; existing
tool helpers default to a generic `tool.<name>` operation.

Contributed controls are authorized by the generic router immediately
before invoking the provider callback. This keeps frontend presentation separate
from authorization.

Capability offers can also declare operation policies. The composition router
passes the operation and exact positional/keyword arguments to the same host
broker before calling the handler. These ordinary requests have system origin;
user controls receive user origin at the generic port entrypoint. Model-driven
tools remain ordinary system-origin requests; model identity does not grant a
different policy. Merely requiring a capability does not bypass operation policy.

Filesystem write operations can provide a diff or text preview so the permission
dialog shows the proposed change rather than only its arguments. Approval applies
to that one invocation; it does not authorize another path or later operation.

Long-term-memory forgetting is classified as `memory.delete` but intentionally
defaults to allow. Classification and policy remain independent.

## Invariants

- Operation IDs are namespaced and policy rules match exact IDs.
- Only the runtime creates trusted invocation context.
- Authorization occurs at the actual execution boundary.
- An `ask` decision without an available prompt provider denies.
- Arguments shown to an asker are copied before presentation.
- A denial prevents the provider callback or tool execution.
- Previews are provider-generated descriptions, not evidence that an operation
  is safe.
- User origin alone never implies authorization for all downstream effects.

## Security boundary and trade-offs

The broker governs operations that voluntarily pass through it. Kayden modules
currently execute as unrestricted Python in the same process, so a malicious or
careless module can bypass the broker and access the operating system directly.
Operation metadata can also lie.

That is acceptable for trusted built-in modules and useful as a consistent user
policy layer, but it is not sufficient for an untrusted marketplace. Third-party
code will eventually require a separate sandbox or restricted host process. The
permission broker should remain the user-intent layer even after such an
enforcement layer exists.

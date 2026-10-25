# Capability-based module composition

**Status:** Core composition and the default workflow migration are implemented.
This document preserves the reviewed proposal as a historical design record;
[Runtime and modules](runtime-and-modules.md) and
[Module communication](module-communication.md) describe the actual API,
upgrade requirements, and current limits. The migration is complete; temporary
category/configuration adapters discussed below have since been removed.
The examples below retain the original proposal's illustrative names.

## Purpose and scope

Modules declare the capabilities they provide and require. The runtime resolves
those declarations, routes communication, enforces policy, and owns lifecycle.
There are no mandatory categories such as core, memory, or frontend. One module
may implement several capabilities, contribute optional functionality, and
consume other capabilities.

Kayden ships a default composition that behaves like today's assistant. Its
conversation workflow is an ordinary replaceable module. This deliberately
revisits V1's decision to keep the conversation sequence inside a fixed
`ApplicationRuntime`. The sections below record the migration as originally
proposed, rather than serving as a current implementation reference.

The runtime assembles compatible functionality; shared contracts and workflow
code still define what that functionality means and when it runs.

## What changes from V1

| Current implementation | Proposed responsibility |
| --- | --- |
| Registry indexes one instance or adapter per fixed category | Registry indexes independently configured module instances |
| `CapabilitySpec` names categories and their special composition rules | Capability contracts describe operations and compatible versions |
| Required core/memory/etc. set | Each consumer declares required and optional dependencies |
| One global handler per request type | Routes bind a consumer's requirement to a selected provider |
| `ApplicationRuntime` owns turn order and compaction | Default workflow owns that behavior through mediated requests |
| Runtime-owned `ToolRuntime` aggregates tools and checks policy | Ordinary tool-service module aggregates contributions; runtime owns policy |
| Special input worker and frontend attachment handling | Modules own tasks through common lifecycle and host services |
| Category-specific UI switching | Generic module/requirement catalog and composition changes |

## Modules and contracts

Every module has a stable package ID and an instance ID selected in
configuration. The instance ID distinguishes two configured instances of the
same package; the runtime assigns a separate opaque owner generation on each
activation. Neither ID grants authority.

Modules share a small lifecycle protocol and declaration format. Category
inheritance is unnecessary; a `KaydenModule` convenience base may supply defaults
without deciding what a module can do. Existing Python `Module` entrypoints can
remain. A package with multiple files still implements its entrypoint in
`main.py`; category-shaped directories may remain organizational during the
migration and carry no runtime meaning.

A capability contract groups typed request/result or stream operations. It has
a namespaced ID, a major compatibility version, and explicit operation types.
For example, `CoreInference` can group stream and interruption operations. A
provider registers handlers for those operations and must implement every
required operation. The runtime does not infer handlers from names.

Contracts can be supplied by extension packages. Consumers and providers import
the same contract definition from a shared contract package, without importing
each other's implementations. A matching ID alone is insufficient when loaded
definitions or major versions disagree; activation fails. First implementation
supports an exact shared major version, not automatic schema conversion or
dependency installation.

Conceptually, a declaration looks like:

```python
spec = ModuleSpec(
    id="example.action",
    reception="static",
    requires={
        "inference": Requirement(CoreInference),
        "tools": Requirement(ToolExecution, optional=True),
    },
    provides={TurnExecution: turn_handlers},
    reads={ToolContribution},
)
```

The consumer uses a local requirement name, not a provider ID:

```python
events = port.request(CoreStreamRequest(messages=(...)), via="inference")
```

`requires` governs dependency satisfaction and eligible routing. Runtime access
policy may further restrict that eligibility; operation permission checks still
apply to each invocation. A consumer never receives a provider instance,
registry, bound provider method, or unrestricted port.

## Resolution and cardinality

Only explicitly enabled modules participate. Installing a package does not
activate it or change the composition. Discovery reads declarations without
importing heavy optional implementations where possible.

Each requirement declares its contract and one of these cardinalities:

- **One:** exactly one selected provider must satisfy it.
- **Optional one:** zero or one; zero is visible as unavailable to the consumer.
- **Many:** a declared minimum and all matching, permitted providers, unless
  configuration explicitly selects a subset. Zero is allowed when the minimum
  is zero.

The resolver applies explicit bindings first. Without a binding, a one-provider
requirement resolves automatically only when exactly one compatible, permitted
provider exists. Ambiguity rejects the proposed composition with the consumer,
requirement, and candidates listed. There is no load-order priority or implicit
fallback. An invalid explicit binding is an error, even for an optional
requirement.

Multiple providers may offer the same capability and request types. They are
distinguished by their instance and capability registrations. Only ambiguity
within a consumer binding is rejected. Many-provider requests use an explicit
`request_all(..., via=...)` operation returning results keyed by provider identity;
ordinary `request()` never silently broadcasts. Initial delivery is sequential
in stable instance-ID order, with success/error outcomes per provider. Streams
remain separate and lazy; they are not implicitly interleaved or concatenated.

Capability offers may expose contract-defined attributes, and requirements may
declare matching constraints. This replaces category-specific compatibility
branches. Existing reported/self-counted usage compatibility must become a
declared constraint, with consumers that must use the same inference provider
bound consistently in the default composition. The runtime evaluates generic
constraints; it contains no checks for a particular core or context module.

## Requests, contributions, and events

These remain separate communication mechanisms:

- Requests execute known contract operations through resolved requirements.
- Contributions advertise discoverable tools, controls, or other typed data.
- Events notify all eligible dynamic subscribers without requesting a result.

Providing or inspecting contributions does not make a module dynamic. Static
modules may provide requests and contributions, issue requests, inspect declared
contributions, and emit events. Only dynamic modules receive unsolicited event
or contribution-change subscriptions. These rules do not determine threading,
start order, or lifecycle.

`port.contributions(ToolContribution)` continues to return only descriptors of
an explicitly permitted type. A contribution query may return an empty set;
it is not a required capability unless a consumer declares that requirement.
Dynamic consumers can register for changes and receive a versioned snapshot
followed by ordered updates, avoiding a query/subscribe race.

Actionable contributions have typed invocation contracts associated explicitly
with their contribution type. The runtime resolves the contribution ID to its
owner, validates arguments, checks policy, and invokes the private handler. A
generic invocation envelope can carry the ID and typed payload; arbitrary
method names, callbacks, or dictionary evaluation are not exposed to consumers.
Tools and controls remain the first contracts. Consumers still need to understand
the descriptor's meaning; discovery does not generate new consumer behavior.

Contribution addresses are unique within an active composition: the runtime
combines the configured instance ID with the provider's namespaced local ID.
Two instances of one package therefore do not collide merely by declaring the
same local contribution. Duplicate local IDs within an owner are rejected.
Duplicate model-visible tool names are rejected within a tool service's exposed
catalog.
Independent catalogs may reuse a name if their contribution IDs differ and no
consumer receives an ambiguous catalog. Requests, contributions, and event
subscriptions are all attached to individual module owners, including when
several modules happen to implement the same capability.

## Default Kayden composition

The default workflow owns input queuing, interruption, turn ordering, prompt
assembly, memory recording, compaction timing, and presentation updates. Its
requirements cover turn execution, memory, context policy, and optional capture
and output capabilities, plus inference for consolidation and model selection.
It accesses them exclusively through its runtime port.
Swapping the workflow can change that behavior without changing runtime code.

The action implementation owns inference/tool iteration; a tool-service module
owns tool-catalog aggregation; memory owns stored state and compaction commit
semantics; the context policy owns budgets. Each exposes ordinary capability
operations. Provider state stays with its owner. Multi-output delivery is an
explicit many-provider requirement of the workflow, replacing `_MultiModule`.

The existing frontend API can remain a compatibility facade during migration.
Its conversation commands route to a conversation capability, while module
management and permission resolution route to runtime-owned services. Frontends
never receive the workflow instance. Later frontend migrations must preserve
streaming order, transcript restoration, generic controls, and permission diffs.

The runtime owns registrations, identity, access checks, the permission broker,
configuration, and host scheduling. Those are explicit host services, not
privileged core/memory/frontend modules. The default workflow cannot bypass
them or perform module shutdown itself.

## Startup, cycles, and host tasks

Declare handlers before executing dependencies. The resolver validates the
complete composition and stages all bindings before any module starts routed
work. `prepare(port)` may allocate local resources and register owned tasks, but
cannot invoke peers or emit live events. Failure cleans up prepared resources
and leaves the previous composition unchanged.

Mutual capability dependencies are allowed when declarations can satisfy them.
There is no rule to start a frontend before a workflow or vice versa: all routes
are published together, then activation enables their tasks. Activation hooks
must return promptly; blocking work belongs in registered tasks. Startup cannot
require a peer to complete its own activation hook first.

Owned tasks declare generic execution needs such as a worker or the main host
thread. Qt can request the main thread without the runtime recognizing a
frontend category. A composition with incompatible main-thread event-loop tasks
fails validation. The initial host supports one main-loop task; supporting two
different GUI frameworks simultaneously is deferred.

The launch configuration identifies which task attachments keep the command
running. The default CLI exits and stops the composition when its selected UI
attachment closes, matching current behavior. A persistent background host is a
separate opt-in design. Startup is not based on a dependency topological order;
cyclic synchronous calls at execution time are still an error in module behavior.

## Hot swapping and resource ownership

Resolution builds an immutable composition snapshot: owners, offers, consumer
bindings, request routes, contributions, and subscriptions. A change validates
the entire proposed snapshot before publication. Removing a provider needed by
an unchanged consumer fails unless the same transaction supplies a replacement
or removes the consumer. Optional and many bindings are recomputed; incompatible
replacements and newly ambiguous bindings fail before publication.

Keep V1's conservative safe-boundary model for the first migration. The runtime
provides a generic activity scope which the workflow holds for a complete turn
and its streams. Routed callbacks and contribution invocations also participate.
An outermost scope holds a consistent composition generation for its complete
call chain; nested requests do not reacquire a non-reentrant lock. Swaps pause
new work and wait for existing scopes, including streams, to complete or cancel.
Short control activities can coexist with a turn in the same generation, so mute
remains responsive while the model runs. This gate protects publication; it does
not hold a routing lock across callbacks or serialize every user interaction.
Control-plane operations such as permission replies and cancellation remain
available during that wait; handlers cannot synchronously swap their own active
composition and deadlock the scope.

Long-running producer and UI loops do not hold an activity scope indefinitely.
They register cancellable owned tasks and checkpoint/pause their short routed
work at a swap boundary. A module that cannot quiesce keeps its resources alive;
a timeout aborts the change before publication, rather than treating a timed-out
join as completed shutdown. An attached main-loop module can declare a detach
requirement through generic lifecycle metadata.
If staging or quiescence fails, resume paused active work and dispose only the
candidate resources; do not leave the original composition suspended.

After publication, removed owners lose port authority, the runtime delivers
contribution/binding changes to declared dynamic subscribers, and stops displaced
tasks and resources. Static consumers observe current bindings when they next
request them. Stop and disposal are idempotent and cleanup errors are logged;
published state is not rolled back to partially stopped owners. A post-activation
task failure marks its owner unavailable and reports which consumers are affected;
it does not silently bind another provider or replay a side-effecting request.

Unchanged modules keep their owner identity and ports. Replacing a module does
not automatically transfer its data: continuity keeps its existing SQLite
store, while a different backend must explicitly support migration. Workflow
replacement waits for an idle boundary and does not discard queued input; the
initial policy rejects replacement while its queue or capture work is pending.
Per-owner concurrent leases remain deferred until a concrete need cannot use
these coarse boundaries.

## Configuration and migration

The new configuration contains enabled instances and explicit bindings, rather
than a fixed set of category keys. For example, this excerpt illustrates a
consumer-specific selection:

```toml
[[modules]]
id = "model"
package = "kayden.chatgpt"

[[modules]]
id = "action"
package = "kayden.native_action"

[bindings.action]
inference = "model"
```

Package IDs map to declarations and factories in a discovery catalog; they are
not guessed from category names. The first catalog includes built-in packages.
Third-party package entrypoints can extend it later through the same declaration
format without a marketplace installer in this change.

Migrate incrementally, with each checkpoint keeping the default assistant usable:

1. Preserve the working V1 implementation as its own commit before changing it.
2. Add category-independent declarations, instances, resolution, and per-consumer
   routes with tests using unrelated capabilities and multi-capability modules.
3. Adapt built-ins behind typed capability operations. Move tool aggregation out
   of special runtime composition and preserve existing operation permission IDs.
4. Extract the existing turn and compaction behavior into the default workflow;
   add common owned-task, activity, and main-thread host contracts as needed.
5. Connect existing frontends through the facade, migrate input/output ownership,
   and publish a generic composition catalog for module selection.
6. Add a legacy configuration adapter that supplies the default workflow,
   tool service, and explicit bindings from current category selections. Preserve
   settings, identity, credentials, database paths, and permission overrides.
   Do not rewrite the user's configuration until a successful explicit save.
7. Remove category-based registry requirements and peer adapters after every
   built-in uses the common contracts. Keep documented legacy config reading
   for the migration window; it must not become a parallel runtime architecture.

Configuration adaptation is needed at the first checkpoint that runs migrated
modules, not postponed until older configurations cease to start. Legacy UI
selection commands remain translated until their generic replacements ship.
Exact new Python API names are settled during implementation within these
reviewed boundaries.

## Invariants and validation

- Runtime orchestration contains no branches keyed to core, frontend, memory,
  input, or other application categories.
- A module can provide several capabilities without multiple category bases.
- Compatible extension contracts require no runtime forwarding methods.
- Missing, incompatible, denied, or ambiguous required bindings reject activation.
- Static/dynamic concerns unsolicited reception only.
- A module receives contract data and mediated ports, never peer instances.
- Requirements do not bypass runtime access policy or operation permissions.
- Approval remains tied to the exact operation arguments; declarations are not
  a sandbox for unrestricted Python code.
- Swaps publish one complete generation and cannot stop an active provider.
- Failed preparation preserves the active composition and the user's data.

Validation must cover one/optional/many resolution, multiple implementations of
the same contract, a module providing several contracts, shared extension
contracts, explicit binding failures, static subscription rejection, cyclic
declarations, staged cleanup, busy stream swaps, stale ports, owner cleanup,
main-thread scheduling, and denied invocations through contributions. Default
composition regression tests must preserve text/voice behavior, interruption,
permission prompts/diffs, tool progress, UI attachment, compaction budgets, and
continuity history. A small custom workflow should prove replaceability without
introducing a second full application.

## Trade-offs and deferred work

Composition failures become more expressive and potentially harder to diagnose;
errors must name the instance, requirement, contract, and matching candidates.
A bundled default composition and explicit bindings keep normal startup simple.
Module authors must still agree on capability semantics; automatic wiring cannot
make unrelated schemas interoperable.

This design adds one generic module system, not a configurable graph editor or
a universal UI language. Marketplace installation, remote/process transports,
sandboxing, automatic contract-version adapters, arbitrary state transfer, and
unrestricted concurrent request graphs remain separate work.

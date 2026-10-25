# Module communication architecture

**Status: Implemented.** The sole resolver, router and lifecycle implementation
is in `packages/runtime/src/kayden_runtime/`. All bundled modules use structural
Python data protocols; there is no temporary nominal communication path or
application-package runtime re-export. See
[Python protocol boundary](runtime-package-boundary.md) for the complete profile.

## Declarations and routing

Modules own their vocabulary. A passive Python protocol declares an exact name,
explicit version, complete request/stream signatures, events and contribution
kinds/actions. One name identifies one normalized definition per composition.
Conflicting definitions reject staging, including optional/unbound declarations.
Class names, import paths and explanatory prose do not affect matching.

Modules may offer and require several protocols. They can author equivalent
declarations independently or optionally reuse definitions. Shared application
Python classes/API libraries are never required for interoperability. Official
and third-party definitions receive identical treatment.

An Offer registers private handlers for the complete declared operation set and
optional per-operation policies. A Requirement selects one, optional-one or many
providers, with optional exact attributes and an operation allowlist. Explicit
bindings select configured instance IDs; ambiguous single-provider requirements
fail rather than selecting by load order.

```python
requirements = {"weather": Requirement(MyWeatherProtocol)}
reading = port.call("weather", "forecast", city="London")
```

Ports expose declared routes, never providers. `port.service(alias)` is a
convenience client for these same calls. `request_all` returns provider-keyed
Outcome values in stable instance-ID order; each success/error/stream remains
independent. Ordinary call rejects a many-provider requirement.

## Validated data and streams

Public request fields are keyword-only. Arguments, defaults, results, errors,
items, terminals, descriptors and events are bounded, copied and validated
against normalized Python types. Private implementations can retain DTOs and
internal calling conventions, converting explicitly at their own boundaries.
Callbacks, devices, provider references and arbitrary objects cannot travel as
payloads. Explicit Data permits bounded plain-data trees for extensible formats;
it does not permit arbitrary Python objects. Binary bytes are ordinary data.

Cancellation is host state through CancellationToken/current_context, not an
application callback argument. Streams preserve ordered pull-based delivery,
same-thread consumption/cleanup, validated terminal results and activity scopes.
Consumers must close abandoned streams. Providers must cooperate with cancellation;
uncooperative Python is not killed underneath active work.

## Events and contribution discovery

A protocol declares named Event payloads. Providers publish only their offered
events; dynamic consumers return DataSubscription(via, event, handler) referring
to declared requirements. Delivery includes source/protocol/event/sequence/data,
not application event classes. Events are transient and ordered per producer.
Listener failures mark the owner unavailable rather than silently rebinding it.

A named Contributions surface specifies descriptor data and private action
signatures. A provider offers that protocol and returns generic Contribution
registrations. Consumers discover addresses through resolved requirements:

```python
addresses = port.discover("providers", "actions")
result = port.invoke("providers", addresses[0], "execute", arguments={})
```

Addresses carry configured instance/local ID, protocol/kind and owner generation.
Invocation rechecks visibility/generation, validates arguments and applies policy
at the same execution boundary as requests. Stale addresses fail rather than
selecting a replacement. Duplicate local IDs within an owner reject staging.
Model-visible tool-name uniqueness is enforced by the ordinary tool catalog,
not by a host branch recognizing tools.

Dynamic consumers may register DiscoverySubscription(via, kind, handler). They
receive initial and ordered revisioned full ContributionSnapshots. Static modules
may provide, call, emit and discover, but cannot receive unsolicited subscriptions.
Reception mode does not control scheduling, lifecycle or swap eligibility.
CompositionSubscription(handler) receives generic host publication changes;
application events use protocol subscriptions instead.

## Ownership, permissions and lifecycle

Configuration instance IDs are independent of protocol names. Opaque owner
generations scope ports, routes, subscriptions and contributions. Unchanged
owners survive restaging; displaced ports lose authority. Preparation ports can
inspect staged descriptors but cannot execute requests, invoke actions, publish
events or use host services.

Activity scopes protect complete call chains and streams. The default workflow
holds a scope for a complete turn. Publication pauses new activity and waits for
safe boundaries without holding a routing lock across callbacks. Cancellation
and permission replies remain responsive. Synchronous swaps within active work
are rejected; unmanaged work can still cause a timeout. No concurrent request
leases or new routing threads were added.

The host broker authorizes exact frozen arguments immediately before handlers
execute. Normal requests, including model-driven tools, have system origin. The
trusted application's user-control entrypoint assigns user origin to that exact
invocation only; nested calls do not inherit approval. User origin is no blanket
bypass. Cooperative policy is not a sandbox for unrestricted same-process Python.

The standalone host has no application protocol catalogue. The application
embedding handles configuration, trusted attachment connections and permission
presentation outside that package. Workflow commands/events are data protocols;
no connection or publisher object crosses between modules. The standalone
non-AI installed-wheel acceptance proof remains required.

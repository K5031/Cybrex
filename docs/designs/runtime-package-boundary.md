# Runtime package and Python protocol boundary

**Status: Implemented, including the bundled application migration.** The
standalone runtime and all bundled inter-module surfaces use structural Python
data protocols. The temporary nominal request/event/contribution paths and
application-package runtime re-exports have been removed.

## Purpose and current baseline

Runtime owns universal communication machinery; protocol authors own vocabulary.
Anyone may define and publish a protocol without an executable module, installed
provider or active instance. A module may independently define, implement,
provide or require several protocols. None is a predefined runtime category.

The existing resolver, ports, activity scopes, owner generations, permissions,
tasks and safe-boundary swaps remain the foundation. Bundled application
protocols live in passive `kayden/protocols/` files. Independently authored
equivalent declarations remain valid. Optional private DTO and provider helpers
remain application-side. Host/frontend and assistant-default
dependencies remain in the application embedding, not `kayden_runtime`.

This revision supersedes JSON-Schema-first declarations and the earlier shared
API-package proposals. Definitions are authored in Python; equivalent public
contracts are compared structurally after normalization. Shared application
classes, API wheels, an external schema language and a schema-validator service
are not required. Data still crosses runtime-mediated ports, not peer objects.

## 1. Ownership, packaging and deferred Marketplace work

- Anyone can author a standalone protocol specification, Python declarations and
  conformance tests. They need no module factory, task or lifecycle registration.
  Modules can bundle independent equivalent declarations or optionally reuse a
  shared definition. Installation/publication does not activate a provider.
- `kayden-runtime` / `kayden_runtime` owns generic declaration helpers,
  introspection, normalization, value checks, routing, permissions and lifecycle.
  It has no application protocol catalogue or application dependency. The initial
  Python profile uses the standard library; no JSON Schema dependency is needed.
- `kayden` remains the default application bundle, with bootstrap, resources,
  flat implementations and passive bundled protocol specifications.
  Existing factory IDs and implementation locations need not change here.
- Official and third-party protocols have exactly the same validation, matching,
  permission and lifecycle treatment. Names, publishers and official status give
  no activation, selection, authorization or scheduling privilege.

Globally registered protocol names and publisher ownership belong to future
Marketplace development. Publisher verification, licensing, release metadata,
documentation hosting and distribution mechanisms are deferred. So are discovery,
downloads, caching and Marketplace version pinning. This design does not invent
those systems or turn local name uniqueness into proof of global ownership.

Python declarations can be bundled locally now. A normalized definition is plain
host data, not an application class identity; its eventual publication/export
format is not specified here. A future Protocol Library must not need to activate
an executable module merely to describe a protocol.

## 2. Identity, uniqueness and versioning

A **protocol name** is an exact, nonempty, case-sensitive public string, independent of
Python class name, Python import path, module package, configured instance ID,
owner generation and consumer-local requirement alias. Namespacing is an authoring
convention to avoid collisions; it grants no runtime ownership privilege.

For every protocol referenced by a prospective composition, normalize its entire
public definition. All declarations under one name must be equivalent, including
its explicit version. Any conflict rejects staging, even if an optional route or
explicit binding would avoid it. No partial definitions are merged, no provider
wins by load order, and an extra public operation under the same name is a
conflicting definition. Multiple modules may provide or require the same complete
protocol. This is a validation map in the existing composition snapshot, not a
new persistent protocol registry or service.

A consumer requiring only some operations still declares the complete protocol.
Its requirement can restrict allowed operation names separately; that access
restriction and module reception mode are not part of the protocol's identity.

### The versioning consequence

A declaration has an explicit nonempty `version` string, compared exactly. A name
selects **one** definition/version in an active composition, not a family from
which runtime negotiates different revisions. There are no implicit version
ranges or semver inference. Module release versions remain unrelated.

To run incompatible revisions side by side, give them distinct complete names,
for example `example.temperature.v1` and `example.temperature.v2`. The suffix is
an explicit author convention; runtime treats both as opaque names, not as a
family with special resolution. An adapter can require one name and provide the
other. Merely attaching versions `1` and `2` to the same name does not allow them
to coexist.

An application can upgrade all relevant modules atomically to a new definition
and version under a stable name when no old definition remains in the prospective
composition. Version-qualified names are needed when coexistence is required.
Semantic changes that types cannot reveal still require an explicit version
change; coexistence additionally requires a distinct name. Fixing explanatory
text does not require a version change.

The prospective snapshot is checked before publication. Old active declarations
and a prepared replacement do not become two simultaneously published definitions;
existing safe-boundary publication and owner revocation perform the transition.

## 3. Standard Python declaration surface

Use one generic declaration API over Python's standard typing constructs.
The helpers below are implemented and exported by `kayden_runtime`.
A generic decorator supplies protocol name/version; `typing.Protocol` and typed
methods describe public operations. Provider implementations need not inherit
from those classes. Methods in declaration classes are not executed as handlers.

```python
from typing import Protocol, TypedDict
from kayden_runtime import protocol, request

class Reading(TypedDict):
    temperature: float

@protocol(name="example.temperature.v1", version="1")
class Temperature(Protocol):
    """Read an office temperature in degrees Celsius."""

    @request
    def read(self, *, location: str) -> Reading: ...
```

A consumer can independently author this, with different Python names:

```python
from typing import Protocol, TypedDict
from kayden_runtime import protocol, request

class LocalResult(TypedDict):
    temperature: float

@protocol(name="example.temperature.v1", version="1")
class MyReader(Protocol):
    """A differently worded explanation of the same public agreement."""

    @request
    def read(self, *, location: str) -> LocalResult: ...
```

These normalize identically: class objects, record names, module paths and prose
are irrelevant. A module registers a private `read` handler with an offer referring
to its declaration. Another declares a requirement referring to its own declaration.
The existing resolver binds the consumer alias to a selected provider instance.
Neither side imports the other's implementation or application Python types.

Module declarations continue to contain offers, requirements/cardinality,
attributes, contribution registrations, subscriptions and owned tasks. Generic
helper objects are host machinery, not mandatory application SDKs. Their in-memory
metadata is normalized and frozen when registrations are constructed, then checked
for consistency at staging. Rebuild registrations after editing a declaration;
mutating its Python class cannot change an already registered route.

### Requests, streams, events and contributions

- `@request` exports a method's keyword-only parameters as request fields and its
  return annotation as the result type. `None` is a declared result, not a missing
  annotation. An optional `errors=ErrorRecord` names a typed application-error
  payload; omission permits host errors only, not arbitrary application values.
- `@stream` exports the same request shape and an annotated `Iterator[Item]` or
  `Generator[Item, None, Result]`. The former means a null terminal result; the
  latter declares a terminal result. They normalize alike when Item and Result
  agree. Consumer-to-generator `send` values are not supported.
- `Event[Payload]` marks a named event on a protocol. Only an owner's provided
  events can be emitted; declared requirements determine eligible subscriptions.
- `Contributions[Descriptor, Actions]` marks a named contribution kind. Descriptor
  is a supported data type; Actions is a shape-only `typing.Protocol` containing
  request/stream methods. It describes invocation, not a callback object supplied
  to peers. Nested action shapes need no separate global protocol name.

The last two are generic type markers supplied by runtime, not application event
classes. For example, a separate complete protocol can declare a `watch` stream,
`changed: Event[Reading]`, and `actions: Contributions[ActionInfo, Calibration]`.
Every field and action shape is included in that protocol's complete definition.

Use keyword-only public parameters for the first profile, with supported data
values as defaults when wanted. Reject variadic, positional-only, unannotated or
async public signatures rather than guessing their compatibility. Existing
positional calling conventions are translated in module-local boundary code;
private handlers may keep their own internal calling conventions. They must be
registered explicitly for every operation, not discovered on another module.
Public properties become declared read-only request methods, retaining existing
names where possible. No public callable/class/device object is a payload type.

## 4. Normalization and supported Python type profile

[Python annotations are not automatically enforced](https://docs.python.org/3.10/library/typing.html).
`isinstance`, subclass checks or `@runtime_checkable` alone cannot establish this
contract. Use [signature introspection](https://docs.python.org/3.10/library/inspect.html#inspect.signature)
and resolved typing metadata (`get_type_hints`, `get_origin`, `get_args`), not
source text, repr strings, object hashes, function bodies or class identity.

### Initial supported types

- `None`, `bool`, `int`, finite `float`, `str`, immutable `bytes`.
- Explicit `Data` for extensible external formats, such as provider message
  bodies, tool schemas and usage metadata. This is a deliberately broad data
  annotation, not `Any`: the entire value must still be a bounded tree of the
  supported primitives, string-keyed dicts, lists and tuples. Objects, callbacks,
  cycles and non-finite numbers are rejected before copying. Use precise records
  for known structure; runtime does not interpret a provider's schema format.
- `list[T]`, `dict[str, T]`, fixed tuples and homogeneous `tuple[T, ...]`, recursively
  using supported types. Equivalent `typing.List`/`Dict`/`Tuple` aliases normalize
  the same way; mutable lists and tuples remain different types.
- `TypedDict` as a closed record: field names, recursively normalized field types
  and required/optional status. Record class names and field declaration order
  are ignored. `total=False` works on the project's Python baseline; supported
  `Required`/`NotRequired` wrappers, where available, normalize to the same field
  flags. Unknown fields are rejected at the value boundary.
- `Literal` of `None`, bool, int, str or bytes, and finite unions including
  `Optional` and `T | None`. Normalize equivalent union spellings/order and
  duplicate arms; normalize Literal members as sorted, type-tagged values.
  Float literals are not in this profile. Never equate `True`, `1` and `1.0`
  through ordinary Python equality in types, constraints or default values.
- `Annotated[T, Range(...)]` for inclusive numeric bounds and
  `Annotated[T, Length(...)]` for string/bytes/container length bounds. These are
  small generic metadata records, not a new external constraint language. Bounds,
  lengths and applicability are validated; contradictory bounds or duplicate
  constraint kinds reject staging. `Annotated[T, Doc(...)]` is explanatory only.

The metadata helpers are universal runtime primitives. Operational metadata is
normalized by kind and values, independent of declaration ordering. Unknown
`Annotated` metadata rejects staging; it is never silently discarded as prose.
An explicit Doc marker distinguishes non-operational explanations from constraints.

Reject `Any`, unparameterized containers, unresolved forward references, recursive
record/type graphs, TypeVars, arbitrary custom classes, NewType, Enums and
application-defined executable validators in this first profile. Do not pretend
to compare all of Python's type system. TypedDict records travel as plain dicts;
private dataclasses and arrays are converted explicitly by their modules. Ordinary
resolved aliases to supported types are transparent. Unsupported constructs fail
with a declaration path and actionable error, not fallback to nominal matching.

Support is bounded to constructs available on the installed supported Python
version; newer syntax is not implicitly required on older supported versions.
Annotation resolution can execute Python: load only trusted local declarations,
just as current module imports are trusted. This is not a safe parser for arbitrary
downloaded Python. No Marketplace download/evaluation workflow is introduced.

### The normalized definition and comparison

For a protocol name, the complete normalized public definition consists of:

- explicit version and a generic normalization-profile revision;
- all public operation/event/contribution names and their kinds;
- parameter names, supported parameter kinds, types, requiredness and normalized
  default values; result/item/terminal/application-error types;
- event payloads, contribution descriptors/actions and all supported constraints.

Flatten supported inherited declarations; reject ambiguous/conflicting public
members or undeclared public attributes rather than choosing an MRO winner.
Ignore the receiver parameter, local Python symbol names, module paths, source
locations, comments, formatting, docstrings, declaration-helper description
metadata and Doc metadata.
Ignore private implementation members, method bodies and handler-local annotations.
Do not ignore a real operation, event or payload field named `description`, its
type, or a Literal value merely because it contains explanatory-looking text.

Use one deterministic normal form with sorted member, keyword-parameter and
record names, explicit type/scalar tags and normalized supported aliases/unions.
Keyword-parameter and record declaration order do not affect these public calls.
Defaults are frozen
supported data, included in comparison and copied per invocation; no arbitrary
factories are called. A function's default value is operational, not documentation.
Resolve forward references in each declaration's own trusted namespace, retaining
Annotated metadata. Canonicalize TypedDict requiredness using resolved metadata,
including on Python versions/postponed annotations where raw key sets alone can
be insufficient. Freeze definitions after staging; mutating a Python class cannot
silently alter active routes.

Equality is exact equality of these normal forms. This is deliberately not a
schema-inclusion solver or Python subtyping engine: int/float, wider unions,
optional fields, added methods, different defaults and different constraints can
change the contract and must be detected. Semantically equivalent arbitrary
formulations are not automatically proved equal. No shared application class
identity is consulted at any point.

Composition collects all offered and required definitions by **name alone** and
rejects any unequal normal form before resolving routes. Then reuse cardinality,
exact attribute constraints, explicit bindings and deterministic many-provider
ordering. One/optional ambiguity and dangling/incompatible explicit bindings fail
as today. Optional absence is allowed only without a conflicting definition.
Diagnostics show name, differing public path and declaring instances.

## 5. Data exchange, cancellation and authority

A public call carries copied, validated data matching the normalized signature,
not a declaration class or peer instance. Keyword-only request fields form a
plain dict; defaults are filled from the frozen contract before authorization.
Results, stream items, events, descriptors and application-error payloads use
plain supported values. There is no required JSON encoding step or application
object reconstruction at the receiving side.

Validate input before authorization/execution and output before delivery. Check
actual container elements and record fields, not just their outer Python type.
Use strict primitives: bool is not int; float requires a finite float rather than
silently coercing int. Authors can explicitly use a union if both are valid.
Enforce host-configured data size/depth, collection/byte and queue limits. Reject
cyclic data, unknown record fields and unsupported objects; never pickle or duck
call arbitrary payload methods. Type hints do not enforce these checks themselves.

Use existing scoped ports and snapshots. Host metadata carries caller identity,
operation/call ID and owner generation outside application data. Generic contexts,
ports and stream handles are host facilities, never provider references. Private
handlers receive the generic execution context outside declared application
parameters. Application errors use their declared data types; host failures use
generic error records rather than raw Python exception objects. No silent retries,
provider fallback, semantic coercion or automatic repair.

### Streams and cancellation

Keep same-thread iterator consumption/close, ordered pull-based backpressure and
activity scopes. Validate items before delivery and capture a declared generator
terminal result; Iterator streams must terminate with None. Host stream handles
expose successful terminal data only after exhaustion. Success, application error,
host error and cancellation are mutually exclusive terminal outcomes.

Cancellation remains host state, not a Python callback in a request payload.
Callers signal their own calls; providers receive a generic token. Nested calls
inherit cancellation, not user approval. Thread-safe signals can interrupt
cooperative blocked work, but iterator close/cleanup stays on its consuming thread.
Discard late results after cancellation. Uncooperative Python cannot be killed
safely: keep its scope alive and report the existing swap/shutdown timeout rather
than closing active resources. Approval replies remain responsive during waits.

### Events and contributions

Route named surfaces through resolved protocol requirements and current owner
generations. Emission, subscription, descriptor inspection and invocation must
be declared. Dynamic modules receive unsolicited events/contribution snapshots;
static modules may provide, emit and inspect but not subscribe. Retain ordered
in-process transient events, source identity and revisioned full contribution
snapshots; do not add durable replay or cross-producer global ordering.

Keep contribution instance/local addresses and owner-generation tokens. Descriptors
are data; callbacks stay private. Invocation rechecks visibility and generation
then follows the same typed-data, permission, cancellation and streaming path.
Stale addresses fail instead of silently addressing a replacement. Duplicate
local IDs reject staging; application name conflicts remain consumer-owned checks.
No host ToolContribution/ControlContribution branch or application event union.

### Audio and other binary payloads

Python-first data permits bounded immutable bytes directly in a typed record,
alongside sample rate/channel/encoding metadata. No JSON sample arrays, separate
attachment subsystem or external codec framework is necessary. Modules convert
private arrays to/from bytes using their agreed protocol specification. Host
checks bytes/types/length limits, not audio meanings or sample consistency.
Strings do not implicitly open files or devices. No shared memory or arbitrary
object handles cross the boundary; future IPC encoding is out of scope.

Permissions bind exact frozen metadata and bytes (or a digest-bound byte summary
for display) to the authorized invocation. Generic byte handling must work for
non-audio protocols too. Existing application-specific JSON formats, such as tool
schemas used by a model, may remain payload data; they do not become the host's
protocol definition language or require a JSON Schema engine in runtime.

## 6. Explicit adapter and the uniqueness rule

Use two complete read-only protocols: `example.temperature.v1`, version `1`,
returns Celsius; `example.temperature.v2`, version `2`, returns Kelvin. Their
public method/record shapes can otherwise be identical. They remain different
protocols because their names differ. Reusing one name with differing versions
would reject the composition before any adapter could run.

An ordinary `example.celsius_adapter` module provides the complete v1 definition,
requires v2 as alias `source`, calls `source.read` through its port and returns
`{"temperature": kelvin - 273.15}`. It uses no adapter base class or special host
registration. It implements every operation in the provided read-only protocol;
it must not advertise a conflicting partial definition of a richer protocol.

```toml
[[modules]]
id = "sensor"
package = "example.kelvin_sensor"

[[modules]]
id = "translate"
package = "example.celsius_adapter"

[[modules]]
id = "monitor"
package = "example.monitor"

[bindings.translate]
source = "sensor"

[bindings.monitor]
weather = "translate"
```

Directly binding the unchanged v1 monitor to the v2 sensor fails. These explicit
bindings return 20.0 Celsius for a reading of 293.15 Kelvin. Cancellation passes
through the nested request; each execution boundary still authorizes its own
operation. No user's consent is automatically transferred downstream. Runtime
never searches for, installs, prioritizes or chains adapters.

The richer stream/event/contribution fixtures use additional complete protocols;
a sensor may provide both. An adapter advertising only the read protocol cannot
satisfy a consumer requiring one of those other protocols.

## 7. Proof gate before broad implementation migration

These proof fixtures now run under the existing routing/lifecycle machinery.
`tests/test_python_protocols.py` and `tests/test_protocol_composition.py` cover the
cases below; `tests/protocol_fixtures/` contains independently authored modules.
`scripts/check_runtime_wheel.py` installs the runtime wheel alone into a clean
target and executes the non-AI proof under isolated Python with application
imports blocked. No live model, GUI, microphone or network-provider test is implied.

The original proof checkpoint passed 348 tests and 30 subtests on local Python
3.12, including 53 protocol-specific tests. Migration adds application-specific
regressions in `tests/test_bundled_protocols.py`: independent provider replacement,
callback/object rejection, bounded Data, stale controls and nested stream cleanup.
CI targets the suite and runtime-wheel proof on Python 3.10–3.15: routine
changes test the oldest/latest versions, with all supported minor versions
checked weekly and on manual dispatch. Wheel builds use normal PEP 517 isolation
so declared build requirements (including setuptools) are installed independently
of the test environment. Build tools are not runtime-wheel dependencies. Protocol
introspection uses `inspect.get_annotations` on Python 3.10–3.13 and
`annotationlib`'s forward-reference format on Python 3.14+, including signature
inspection. Deferred event/contribution annotations are not read from raw class
dictionaries. Private unresolved annotations are filtered before public type
resolution; unresolved public fields and inherited conflicts still reject.
Regression tests cover both stringized and deferred declarations, and Qt API
wiring is tested with optional Qt imports explicitly blocked.

Compatibility verification after this fix: the full suite passes locally on
Python 3.12 (397 passed, one deferred-only skip, 37 subtests) and Python 3.14
(398 passed, 37 subtests). Python 3.15 was not installed at that checkpoint.
After the user upgraded the local environment to Python 3.15.1, the full suite
passed 436 tests and 38 subtests with no skips. The isolated runtime wheel build
and standalone non-AI wheel proof also passed on that interpreter.
Optional Qt, voice and local-model dependencies are outside the base test matrix;
no blanket Python 3.15 compatibility claim is made for those extras. Live GUI,
microphone and network-provider checks remain separate from offline regressions.

Release workflows are independent: `publish-runtime.yml` accepts published
`runtime-v<version>` releases and `publish.yml` accepts `v<version>` releases,
each checked against its own project metadata. Runtime publishing installs no
application package, runs the protocol/composition tests and isolated non-AI
wheel proof, and uses its own PyPI Trusted Publisher with publish-job-only OIDC
permission. The required runtime version must be published before an application
release; unchanged runtime versions are not republished with application releases.

Final migration verification on Python 3.12: **358 tests and 33 subtests pass**.
Both wheel/sdist distributions build and pass metadata checks. Installing the
runtime wheel alone passes the isolated non-AI proof; installing both wheels
without source-package imports passes conversation/tool execution and SQLite
consolidation smoke checks. Personal configuration, credentials, prompts and
databases were not modified by this migration.

| Proof | Required evidence |
| --- | --- |
| Independent definitions | Provider and consumer packages author different Python Protocol/TypedDict classes with equivalent declarations. Import guards forbid peer implementations/shared application API packages; plain data requests succeed. |
| Documentation independence | Formatting, comments, docstrings, descriptions, Doc metadata and Python class/module renaming do not change compatibility. A payload field named description remains significant. |
| Operational changes | Alter an operation, parameter/default, field type/requiredness, return/item/error type, Literal or Range/Length constraint; the normalized difference is detected. Unknown annotations/constraints fail explicitly. |
| Name uniqueness | Equivalent declarations under one name coexist across providers/consumers. Different versions, extra methods, missing surfaces or conflicting constraints under that name reject the whole prospective composition, regardless of bindings. |
| Replacement | Swap between two independently declared compatible providers without consumer edits. Retain aliases/IDs, return the new reading, revoke stale ports and preserve active state on failed staging. |
| Explicit adapter | Reject direct v1-to-v2 binding; then verify the explicitly composed adapter above. Check that two revisions under one unqualified name still reject. |
| Streams/cancellation | Independently declare a feed protocol. Check item/terminal types, order, malformed values, close, nested cancellation, cooperative blocked work, uncooperative timeout and swapping while a stream holds its scope. |
| Events/contributions | Independently declare event and contribution shapes. Check dynamic/static restrictions, descriptor validation, discovery revisions, ordinary/stream invocation permissions, duplicate IDs and stale-generation rejection/cleanup. |
| Binary data | Exchange bytes in a record and stream, verifying length limits, mutation isolation and cleanup. Demonstrate private PCM array conversion without host audio imports or branches. |
| Standalone non-AI host | Install the runtime wheel alone, without application packages or schema libraries. Block assistant/UI imports; run building-monitor requests, streams, events, contributions and swapping. Inspect dependencies as well as imports. |

Include supported Python-version/postponed-annotation cases, equivalent typing
aliases and union ordering, unsupported/recursive types, missing handlers,
cardinality/ambiguity, explicit optional-binding errors, size/depth limits and
input/result/error validation. Protocol conformance tests separately check units,
side effects and ordering. Python reflection cannot prove those meanings.

## 8. Small incremental migration and preservation

All four checkpoints below are implemented. Protocol names, factory IDs,
configuration identities/bindings/options, credential locations and memory
storage were preserved. No personal configuration or stored data was rewritten.
The old central application contracts and generic runtime re-export files are
removed. `packages/kayden/src/kayden/application/host.py` is the application's presentation/configuration
embedding of the neutral host, not another router or lifecycle engine.

1. Add Python declaration normalization and name-conflict checks to existing
   staging, with the supported type/constraint profile and diagnostic tests.
   Do not build a second resolver or migrate application protocols yet.
2. Add typed-data validation to existing calls/streams/events/contributions and
   cooperative cancellation contexts. Extract the neutral runtime package, moving
   assistant/bootstrap and concrete UI host branches to application-side boundary
   code or the optional ordinary UI bridge. Run the entire proof gate from wheels;
   stop for review before broad application migration.
3. Migrate connected public surfaces incrementally, beginning with a small
   tool/control path, then the remaining conversation/inference/memory/voice
   boundaries. Keep private classes, use local data conversion, and remove legacy
   type-identity paths when their callers finish. Temporary paths use the same
   host/safe boundary and are not a permanent compatibility architecture.
4. Remove superseded central definitions and temporary facilities. Re-run
   standalone and default-application regressions. Update implemented-status
   documents only when behavior actually changes. Local development/CI installs
   unpublished runtime components explicitly; no mandatory protocol API packages.

Keep current instance/implicit-ID rules, configuration aliases/bindings/comments,
factory IDs, permission operation IDs/defaults, credentials, prompts, memory
paths/schema and compaction/retention behavior. Any needed local composition
change is explicit and backed up. Retain final-boundary permissions, deny without
an approval responder, host-assigned origin/consent, lifecycle cleanup and safe
publication. Queue management outside active calls; do not add request leases,
new execution threads or sandbox claims. Default text/voice, UI controls/progress/
diffs, model/module selection, interruption, restoration and shutdown must retain
regression coverage.

## Technical conflicts resolved and trade-offs

- **Name versus version:** the old `(name, version)` routing identity allowed two
  definitions under one name. The new rule uses name alone for uniqueness; only
  distinct names support simultaneous incompatible revisions. Version remains
  explicit but is not a second uniqueness key or a negotiation subsystem.
- **Complete versus partial definitions:** old matching accepted required subsets
  and extra provider surfaces. Now all declarations of one name describe the same
  full contract; per-consumer access restrictions stay outside its definition.
- **Python nominal versus structural types:** separately defined classes are not
  generally interchangeable through isinstance/subclass checks. Supported types
  normalize to public data shapes, not class names/identities. Arbitrary Python
  typing compatibility is intentionally not promised.
- **Annotations versus enforcement:** Python hints do not validate values or encode
  every constraint. A bounded standard-library normalizer/value checker plus
  explicit generic constraint metadata is required; unsupported constructs fail
  instead of being ignored. There is no general-purpose schema/translation engine.
- **Definitions versus transport:** authoring Python contracts does not authorize
  passing live application objects, callbacks or private state between modules.
  Conversion and bounded copies remain necessary, especially for audio arrays.
- **Docs versus semantics:** non-operational prose is excluded. Undetectable semantic
  changes still require author-managed versions and conformance tests. No automatic
  semantic equivalence or authenticity claim follows from a matching declaration.

### Application boundary after migration

| Vocabulary | Bundled specification owner |
| --- | --- |
| `kayden.inference` | `protocols/inference.py` |
| `kayden.memory` | `protocols/memory.py` |
| `kayden.context` | `protocols/context.py` |
| `kayden.tools`, `kayden.tool_provider` | `protocols/tools.py` |
| `kayden.turn` | `protocols/turn.py` |
| conversation, controls, capture and output | `protocols/conversation.py` |

These locations are optional reuse conveniences, not mandatory imports for a
consumer/provider. Importing a passive definition does not load a model, SQLite
store or GUI. The independent
assistant fixture implements the complete inference agreement without importing
any application module or application class.

Known public envelopes use typed records and explicit operation signatures;
provider-defined extensible fields use bounded Data. Optional DTOs and helpers in
`kayden/application/` and `kayden/support/` are application conveniences, never
required payload types.
Property reads are now ordinary read-only requests, and cancellation predicates
stay inside modules/host contexts rather than public request arguments.

Tools/controls register ordinary data Contributions under provided protocols.
The tool catalog discovers and invokes through its declared many-provider
requirement. It—not the runtime—rejects duplicate model-visible tool names.
Controls keep generation-bearing discovery addresses in their data descriptors;
explicit stale addresses reject rather than addressing a replacement.
Permission checks remain at the final private action boundary. Ordinary routed
calls have system origin; trusted application control entrypoints assign user
origin only to that invocation, without transferring approval to nested calls.
Authorization arguments retain the generic `{args, kwargs}` envelope.

Presentation DTOs and the optional `WidgetSession` helper are local to each
attachment. Workflow commands are data requests and workflow updates are
protocol events; a workflow never receives a connection object or publication
callback. Module configuration uses declaration-gated generic host services.
The permission broker calls an optional provider of its generic prompt contract;
the runtime has no frontend connection registry or frontend module category.

The cost is a deliberately limited Python profile, generic validation/copying and
explicit version/name discipline. Marketplace publication/distribution, namespace
verification, remote IPC, automatic adapters, sandboxing and background servers
remain deferred. Existing third-party code using the removed nominal APIs must
migrate explicitly; there is no permanent legacy adapter path.

## Current public API and limits

`kayden_runtime` is the single module-authoring import surface for the neutral
communication machinery. Its top-level exports include declarations,
contributions, subscriptions, tasks, cancellation, operation policy definitions,
and generic governance contracts. Bundled executable modules import these from
the top level; deeper runtime files implement the API and are not required
module-authoring imports. Protocol specifications remain independently owned
and are imported from their publishers only when a module chooses to speak
that protocol. This does not introduce a separate SDK package or a central
assistant protocol catalogue.

- `Offer(Declaration, handlers)` and `Requirement(IndependentDeclaration)` compile
  separate Python declarations into structural contracts. `Requirement.operations`
  optionally restricts top-level request operations without changing the protocol.
- `DataSubscription(via, event, handler)` and
  `DiscoverySubscription(via, kind, handler)` use existing subscription hooks.
  `port.publish(protocol_name, event, payload)`, `port.discover(via, kind)` and
  `port.invoke(via, discovered_address, operation, **kwargs)` route through owned
  ports. Discovery addresses include a generation and must not be persisted as
  authorization for a future instance.
- `Contribution(Declaration, kind, local_id, descriptor, handlers, policies=...)`
  registers private actions. The usual operation policies are checked by the
  neutral host's same broker, without assuming model origin.
- `port.cancellable(CancellationToken())`, `current_context().cancellation`,
  stream `cancel`/`close` and `result` provide cooperative control. The neutral
  `Runtime` accepts optional `Limits` and a trusted embedding `ask` responder;
  no responder means ask is denied.
- Data has bounded depth, nodes and bytes; dispatch is synchronous/pull-based,
  not a new queued transport. Third-party nominal classes, general type variance,
  recursive types, async protocols and arbitrary validators remain unsupported.
  These fail explicitly rather than acquiring guessed compatibility.
- No nominal request/event/contribution route, unvalidated property-read path or
  application-package runtime re-export remains. `CompositionSubscription` is a
  generic host-publication hook; application events use DataSubscription.

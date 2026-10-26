# Runtime and modules

**Status:** Capability-based composition is the sole runtime architecture.

## Purpose

Kayden's host manages independently configured module instances. It resolves
declared requirements, routes requests, owns permission checks and task lifetime,
and publishes composition changes. It does not require a fixed set of frontend,
core, memory, or other application categories.

The bundled conversation workflow supplies the usual assistant behavior. It is
an ordinary module, and a custom composition can replace it or run without it.

## Module contract and layout

The repository contains one Python distribution at its root.
Its `src/` tree contains both the neutral `kayden_runtime/` namespace and the
application `kayden/` namespace. Shared integration tests, design documentation
and `pytest.ini` remain at the repository root alongside the single installable
project. See [One Kayden distribution](unified-kayden-distribution.md).
Source checkouts still resolve local GGUF models from repository-root `models/`;
installed wheels retain the existing user-data model directory.

A module declares requirements and returns capability offers, contributions,
subscriptions, and owned tasks. A module may provide several capabilities.
`KaydenModule` supplies optional defaults; inheritance is not required.
`Requirement`, `Offer`, `Contribution` and `Task` are supplied by `kayden_runtime`.
Python protocols normalize to frozen generic Capability data. Bundled
application specifications live in passive `kayden/protocols/` files, not a
platform catalogue. Independent equivalent declarations do not require shared
application classes, and third parties may publish their own vocabulary.

A single-file module exports its factory directly. A module needing several files
uses `main.py` for its `Module` entrypoint and `__init__.py` to export it.
Supporting filenames remain module-owned. Every built-in module lives directly
under `modules/`, with no intermediate core, memory, frontend, or other category
folders. Names distinguish implementations that would otherwise collide, such as
`terminal_input` and `terminal_output`, or `cloud_context` and `local_context`.
Canonical package IDs follow these names (`kayden.chatgpt`, `kayden.continuity`,
and so on). Configuration uses canonical IDs, not category-qualified aliases.

Bundled and third-party modules register factories through the same
`kayden.modules` Python package entry-point group. Bundled registrations belong
to the application's distribution metadata in `pyproject.toml`, not runtime
source. Discovery reads installed entry points without importing providers or
installing anything automatically. Duplicate package IDs reject discovery;
there is no built-in fallback or priority. Raw source checkouts require an
editable installation to publish their metadata.

Bundled modules declare their own offers, requirements, contributions,
subscriptions, and tasks. Repeated data conversion uses optional functions in
`kayden/support/`; no bundled module imports a sibling executable module or
inherits an assistant role class. The generic host never tests module
inheritance. See [Remove assistant category base classes](remove-assistant-category-bases.md)
and [Module source dependency boundary](module-source-dependencies.md).

Shared implementation utilities live in `kayden/support/`: `audio.py` contains
audio-backend/device helpers and `logging.py` contains application logging setup.
`speech.py` contains shared text preparation for the optional speech backends.
This is an optional application-side library, not a module category or runtime
service. Its package initializer does not load utilities or optional backends;
audio dependencies remain lazily imported when used. The neutral runtime
does not depend on it. Protocols live in `kayden/protocols/`, while module state
and implementation remain module-owned. The former root audio/logger import
paths are removed.

## Composition and configuration

The configuration lists module instances, package identities, options, and
optional consumer-specific bindings. `id` is optional: when omitted, the exact
package name is the instance ID. Explicit IDs support multiple instances and
stable role labels. Every effective ID must be unique, including disabled entries;
collisions are rejected without order-dependent suffixes. An explicit but invalid
ID is an error, not a request to fall back to the package name.

Compact syntax accepts `modules = ["example.a", { package = "example.b",
options = { value = 1 } }]`. A string is shorthand for a package-only entry;
strings and inline tables may be mixed. Existing `[[modules]]` tables remain
supported by the same loader, not a separate composition implementation. Reading
does not rewrite either form. UI saves preserve surrounding comments and options;
only changed compact entries are expanded when an ID or enabled flag is needed.
The module picker lists installed packages but marks alternatives as unverified;
composition validates a choice at Apply time without constructing every installed
provider just to display the picker. A switch never reuses the old package's
constructor options. If an instance has options, change its package and options
together in `config.toml` and restart.

The loader normalizes these IDs internally without rewriting the config. When
the UI saves a package change for an implicitly named instance, it writes the old
effective ID explicitly before replacing its package. Bindings and contribution
addresses therefore keep working after restart. Enabling/disabling an unchanged
package does not need to add an ID. For dotted IDs, TOML binding keys must be
quoted, such as `[bindings."kayden.native_action"]`.

Requirements express one, optional-one, or many providers, with optional matching
attributes. Exactly one compatible provider resolves automatically for a
single-provider requirement. Several candidates require an explicit binding.
Missing required, incompatible, or ambiguous bindings reject activation.
Many-provider calls explicitly return provider-keyed outcomes.

The default composition contains a UI, conversation workflow, action strategy,
inference provider, context policy, continuity memory, tool service, and tool
contributors. Voice input and outputs are additional independent instances.

Only instance-based TOML (compact arrays or `[[modules]]`) is accepted. Older category-based configs
must be converted before loading; startup rejects them with an actionable error
instead of silently supplying a workflow or maintaining a second configuration
manager. Credentials, system prompts, and memory databases are independent of
this format and must not be reset during conversion.

## Ownership and behavior

`src/kayden_runtime/host.py` owns neutral lifecycle and composition
changes. Its `composition.py` owns resolution, owner-scoped ports, validated Python
protocol routing, contributions and subscriptions. `src/kayden/application/host.py`
is a thin bootstrap subclass with no frontend connections. Generic,
declaration-gated host services provide settings and composition management to
any module. Permission prompts use an optional generic governance provider.
Application-specific configuration remains outside the standalone
runtime. The [Python protocol migration](runtime-package-boundary.md) is complete:
all bundled public surfaces exchange validated data on the same router.

Application bootstrapping, configuration loading and presentation embedding live
under `kayden/application/`. The former `kayden/runtime/` application folder and
hardcoded catalogue are removed; the neutral runtime remains `kayden_runtime`.
This is a naming/discovery cleanup, not another router or module category.

The conversation workflow under `modules/conversation/` owns queuing,
turn ordering, interruption, prompt assembly, transcript recording, compaction,
and presentation events. It uses contract clients, not provider objects.
Its local client names requests and keyword arguments explicitly; only memory
records and streams need workflow-local DTO conversion. Bundled inference
providers reject unknown constructor options. Usage travels as stream events,
without a second provider-local usage field or a provider-kind category tag.

The native action module owns inference/tool iteration. The ordinary
`modules/tools_service/main.py` module aggregates discovered tool contributions.
Continuous input declares a worker task that reads its own device and submits
through the conversation contract. Qt, TUI, and Tauri declare main-thread tasks,
requirements, and subscriptions using the same components as other modules.
Their optional widget sessions are local to those tasks; workflow commands and
events cross the module boundary as protocol data, never connection objects.

The CLI starts the generic host and runs its main-thread attachment. Closing
that attachment shuts down the composition. A composition can also be embedded
using `Runtime` without a GUI or conversation workflow.

## Startup and replacement

1. Construct enabled instances and collect their declarations.
2. Validate the complete graph and explicit bindings.
3. Attach preparation ports, validate prospective contribution catalogs, and
   collect tasks. Preparation ports cannot invoke peers or host operations.
4. Publish all routes before activation hooks and workers start.
5. Run at most one main-thread event-loop task.

Mutual capability requirements can resolve together; activation must not block
waiting for another module's activation hook.

A swap prepares a prospective snapshot, waits for active calls and streams to
reach a safe boundary, checks detach constraints, and publishes the entire
replacement. Unchanged instances keep their owners and ports. Old ports become
invalid, old resources are stopped, and dynamic subscribers receive changes.

A workflow cannot be replaced while it has queued/dequeued input or capture
work. Dictation rejects replacement during recording. A running main-thread
attachment must close before its provider is replaced.

Shutdown cancels cooperative work, denies pending confirmations, and waits for
routed work before stopping providers. A timeout leaves active resources alive
instead of closing them under an executing request. Module stop methods and
task cancellation callbacks remain responsible for cooperative cleanup.

## Invariants and limits

- The host does not branch on application module categories.
- Requirements and capability operations are validated at the port boundary.
- Module instances, callbacks, and private state are not given to consumers.
- Requests and streams keep their composition generation alive.
- Static/dynamic describes unsolicited reception, independently of lifecycle.
- Requests with policy metadata and contributed operations are authorized before
  execution. This remains cooperative policy, not a Python sandbox.
- Failed preparation preserves active modules. Failures after publication mark
  the affected owner unavailable; the host does not restore stopped providers.

Streams must be consumed or explicitly closed on the requesting thread.
Unmanaged third-party background work remains the provider's responsibility.
The host supports one main-thread event loop and in-process contracts.

## Single-runtime boundary

`Runtime` and `Composition` are the only execution and routing implementations.
The former category registry, request router, tool-runtime wrapper, application
embedding entrypoint, and legacy frontend callback adapter are removed. Embedded
callers construct `Runtime` with module instances and communicate through ports,
just like the CLI composition.

The conversation workflow owns only conversation behavior. It cannot construct
an alternate router, own other modules, switch providers, or authorize operations;
those are host responsibilities. The tool service consumes contributions and
does not own contributing providers. Interface helpers export capability offers,
not a second request-handler registration scheme.

This deliberately breaks the old embedding and configuration APIs to avoid
maintaining two architectures. Regression tests exercise the surviving host,
including swapping, shutdown, input/output, permissions, and consolidation.
Existing database migrations remain: preserving user data is not an alternate
runtime architecture.

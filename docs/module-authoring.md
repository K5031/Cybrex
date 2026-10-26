# Writing a Kayden module

Kayden modules are ordinary Python objects assembled by a neutral runtime. A
module can provide a protocol, require one, contribute a tool or control,
receive events, or own a worker. It does not need to inherit a category class.
Start with one request; add other mechanisms only when your module needs them.

Use **`kayden_runtime` as the single module-authoring API** for offers,
requirements, contributions, subscriptions, tasks, cancellation, and operation
policies. Import published protocol declarations from their owners, such as
`kayden.protocols.conversation`, only when your module chooses to implement or
consume that protocol. Protocol definitions are vocabulary, not another runtime
API. Bundled modules do not import `kayden_runtime` implementation submodules.

## The vocabulary

| Term | What it means |
| --- | --- |
| Protocol | A named, versioned agreement on operations and payloads. Its meaning belongs to its authors, not the runtime. |
| Capability | The runtime's normalized representation of a protocol declaration. |
| Offer | One module's complete set of handlers for a protocol. |
| Requirement | A protocol another module needs, under a local alias. |
| Binding | An explicit provider choice when a single-provider requirement has several compatible candidates. |
| Port | The owner-scoped way to call, publish, discover, or invoke through the runtime. It does not expose provider objects. |
| Contribution | A discoverable descriptor plus actions, such as a tool or UI control. |
| Subscription | A declaration to receive events or contribution updates. |
| Task | A worker or event loop owned and stopped with its module. |
| Static / dynamic | Whether a module can receive unsolicited subscriptions. Static modules can still call, offer, emit, and contribute. |
| Owner generation | The active identity of an installed instance. Old ports and contribution addresses become invalid after its replacement. |

The runtime compares the **exact protocol name, version, and normalized
operational definition**. Similar names or payload shapes do not imply
compatibility. Comments, descriptions, formatting, and Python class identity
do not participate. Modules may import a shared declaration or independently
author an equivalent one. Changing an operation or its signature requires a
new protocol version; a translation between incompatible protocols is an
ordinary module that requires one and offers the other.
Boundary payloads are validated data: scalars, bytes, typed records, and
bounded plain-data containers. Do not send callbacks, devices, or provider
objects through a protocol.

## First module: a request provider

Put this in `src/hello_module/main.py`:

```python
from typing import Protocol

from kayden_runtime import Offer, protocol, request


@protocol(name="example.greeting", version="1")
class Greeting(Protocol):
    @request
    def greet(self, *, name: str) -> str: ...


class Module:
    def offers(self):
        return (Offer(Greeting, {"greet": self.greet}),)

    def greet(self, *, name: str) -> str:
        return f"Hello, {name}."
```

`Greeting` is the agreement; `Module.greet` is its implementation.
`offers()` returns an `Offer` that maps **every** declared operation to a
handler. The runtime rejects an incomplete offer. Add
`from .main import Module` to `src/hello_module/__init__.py`.

Kayden's bundled protocol specifications live in `kayden/protocols/`, separate
from executable modules in `kayden/modules/`. You may import a published
specification or author an equivalent declaration locally. Do not import an
unrelated executable module package to get its types or registration helpers;
that creates an installation dependency even when all calls use runtime ports.
The `kayden/support/` conversion functions used by bundled modules are
implementation code, not another module-authoring API. Build offers,
contributions, subscriptions, and tasks using the runtime primitives below.

A consumer declares the same protocol under an alias and calls through its
port. This standalone check needs `kayden` installed, but imports only its
neutral `kayden_runtime` API:

```python
from kayden_runtime import Requirement, Runtime
from hello_module.main import Greeting, Module


class Caller:
    requirements = {"greeting": Requirement(Greeting)}


with Runtime({"provider": Module(), "caller": Caller()}) as runtime:
    port = runtime.communication.port("caller")
    assert port.call("greeting", "greet", name="Ada") == "Hello, Ada."
```

`Caller` knows only the protocol; the standalone setup imports `Module` to
assemble the example. A deployed consumer does not need that import.
In a real module, implement `attach(self, port)` to keep its own port for
later calls; `KaydenModule` supplies this and other optional defaults. The
runtime resolves requirements before activation. It rejects missing providers,
incompatible definitions, and ambiguous single-provider matches.

## Install and configure it

Register the factory in your package's `pyproject.toml`:

```toml
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "hello-kayden-module"
version = "0.1.0"
dependencies = ["kayden>=0.1.0"]

[project.entry-points."kayden.modules"]
"example.hello_provider" = "hello_module:Module"

[tool.setuptools.packages.find]
where = ["src"]
```

The **package ID** `example.hello_provider` identifies the installable module
factory. The **protocol name** `example.greeting` identifies its communication
agreement. They serve different purposes and need not match. Install the
package, then add `"example.hello_provider"` to the `modules` array in
Kayden's config. The package ID becomes the instance ID unless you set `id`
explicitly. Loading a provider alone does not make it an AI tool or draw a UI;
some configured consumer must require or discover what it provides. For local
development, reinstall an editable package after changing its entry-point
metadata.

### Advertise replacement compatibility

An optional manifest lets the Modules picker inspect your package without
importing it or running its constructor. Generate it from your declarations:

```bash
kayden module manifest example.hello_provider --output src/hello_module/module.toml
```

Generation **does run the constructor**, then inspects `offers()` and
`requirements` and calls `stop()`. Use `--options '{"setting": "value"}'` when
needed. No offered operation, lifecycle activation hook, or task is executed.
Generation bypasses the existing manifest check so it can repair stale metadata.
It emits operational fields; optional descriptions can be added afterwards.

For a package entry point such as `hello_module:Module`, include `module.toml`
alongside `__init__.py`. For a single file entry point such as
`hello_module.weather:Module` pointing to `weather.py`, use
`weather.module.toml` alongside that file. Include these resources in your wheel:

```toml
[tool.setuptools.package-data]
"*" = ["module.toml", "*.module.toml"]
```

The manifest identifies the **package**, and records its provided and required
protocol names, versions, structural fingerprints, attributes, and requirement
restrictions. Generate fingerprints rather than maintaining them by hand.
The Python loader locates manifests from the installed entry point without
executing parent packages. Regular filesystem installs and ordinary `src`
editable installs are supported; custom import loaders and binary execution
bridges are not implemented.

After constructing a package, loading and `kayden module check` reject a manifest
that differs from its actual declarations, before handing it to the runtime for
composition/activation. Regenerate the file when those declarations change.
In schema 1 these declarations must be stable across constructor options; a
package whose options change its protocol shape should omit the manifest until
it can advertise a stable contract. Descriptions do not affect compatibility.
Directly supplied objects in `Runtime({...})` have no package metadata; custom
loaders can use `describe_module`, `normalize_module_manifest`,
`validate_module_manifest`, and `replacement_compatibility` from
`kayden_runtime` to apply the same checks.

A suggested replacement preserves offered protocols and attributes. It may
still fail composition validation because of its own dependencies, bindings,
contributions, or lifecycle. Matching requirements does not make modules with
no offers interchangeable, and matching offers does not prove identical task
behavior or contributions. A manifest grants no permissions. Missing manifests
leave explicit configuration available but exclude automatic suggestions.

### Check an installed module

Run `kayden module check example.hello_provider` after installing its entry
point. The checker constructs that one module, validates its offers,
requirements, contributions, subscriptions, and basic tool schema shape, then
calls `stop()`. It does not attach or activate the module or start its tasks.
Use `--options '{"setting": "value"}'` for constructor options. It supplies
inert declarations for external requirements, so an isolated pass does **not**
prove that a real composition has compatible providers.

To validate actual provider matching and bindings without starting tasks, run
`kayden module check example.hello_provider --config path/to/config.toml`.
This constructs every enabled module in that config; model or hardware
constructors may be slow or have effects. It still does not activate modules.
Add `--verbose` to show the original traceback for a failed check.
The [installable starter examples](../examples/modules/README.md) include a
request provider, an AI tool, and a frontend control.

### Make a model-callable tool

A request provider is not automatically an AI tool. To expose one, use the
published `ToolProvider` protocol and its optional `tool()` builder. This
example uses no bundled `kayden.support` code:

```python
from kayden_runtime import Offer
from kayden.tools import ToolProvider, tool


class Module:
    def offers(self):
        return (Offer(ToolProvider, {}),)

    def contributions(self):
        return (tool(
            "example.greeting.hello",
            {
                "type": "function", "function": {
                    "name": "hello", "description": "Greet a person by name.",
                    "parameters": {"type": "object", "properties": {
                        "name": {"type": "string"}}, "required": ["name"],
                        "additionalProperties": False},
                },
            },
            self.execute,
        ),)

    def execute(self, arguments):
        name = arguments.get("name")
        if not isinstance(name, str):
            raise ValueError("name must be text")
        return f"Hello, {name}."
```

Install the module, enable it alongside `kayden.tools_service` and a tool-aware
action module, and use the same entry-point registration shown above. The
contribution ID is namespaced, while the schema's function name is what the
model sees. The runtime validates the contribution and routes its actions;
`ToolCatalog` collects them and rejects duplicate model-visible names. The
builder turns expected `ValueError`, `TypeError`, and `KeyError` failures into
declared application errors. Supply `operation=OperationDefinition(...)` when
the action needs a specific permission policy. Direct `Contribution` authoring
remains available for unusual cases.

## Choose the communication mechanism

| Need | Declare | Use |
| --- | --- | --- |
| One result | `@request` | `port.call(alias, operation, **arguments)` |
| Ordered results over time | `@stream` | `port.call(...)`, then consume and close the returned stream |
| Unsolicited notification | `Event[Payload]` | Provider publishes; dynamic consumer subscribes |
| Discoverable functionality | `Contributions[Descriptor, Actions]` | Consumer discovers addresses and invokes an action |

A request returning `None` is a simple one-way sink. A module that emits events
is a source. These are patterns, not special runtime module types.

### Streams and cancellation

Use a `Generator[item, None, terminal]` annotation for a stream. The provider
cooperates with cancellation; the consumer closes a stream it does not finish:

```python
from contextlib import closing
from typing import Generator, Protocol
from kayden_runtime import (
    KaydenModule, Offer, Requirement, Runtime, current_context, protocol, stream,
)


@protocol(name="example.sequence", version="1")
class Sequence(Protocol):
    @stream
    def numbers(self, *, count: int) -> Generator[int, None, int]: ...


class Module(KaydenModule):
    def offers(self):
        return (Offer(Sequence, {"numbers": self.numbers}),)

    def numbers(self, *, count: int):
        for value in range(count):
            current_context().cancellation.check()
            yield value
        return count


class Reader(KaydenModule):
    requirements = {"sequence": Requirement(Sequence)}

    def read(self):
        with closing(self._port.call("sequence", "numbers", count=3)) as result:
            assert list(result) == [0, 1, 2]
            assert result.result == 3


with Runtime({"sequence": Module(), "reader": Reader()}) as runtime:
    runtime.modules["reader"].read()
```

The final `return` is the validated terminal value. A stream is an active
request for its whole lifetime; consume and close it on the requesting thread
before swapping providers.

### Events and subscriptions

Declare an event on a protocol, publish from its provider, and subscribe
through a declared requirement:

```python
from typing import Protocol
from kayden_runtime import (
    DataSubscription, Event, KaydenModule, Offer, Requirement, Runtime, protocol,
)


@protocol(name="example.thermometer", version="1")
class Thermometer(Protocol):
    changed: Event[float]


class Sensor(KaydenModule):
    def offers(self):
        return (Offer(Thermometer, {}),)

    def update(self, temperature: float):
        self._port.publish("example.thermometer", "changed", temperature)


class Listener:
    communication_mode = "dynamic"
    requirements = {"sensor": Requirement(Thermometer)}

    def subscriptions(self):
        return (DataSubscription("sensor", "changed", self.on_change),)

    def on_change(self, envelope):
        print(envelope["payload"])


with Runtime({"sensor": Sensor(), "listener": Listener()}) as runtime:
    runtime.modules["sensor"].update(21.5)

```

The event envelope also identifies its source. Static modules cannot receive
unsolicited subscriptions, but may still publish events they offer. An event
is a notification, not a request expecting a result.

### Contributions

A contribution exposes a descriptor and private actions under a declared
protocol. Consumers discover only descriptors and runtime-issued addresses;
they invoke actions through the port, never through a provider object:

```python
from typing import Protocol, TypedDict
from kayden_runtime import (
    Contribution, Contributions, KaydenModule, Offer, Requirement,
    Runtime, protocol, request,
)


class ActionInfo(TypedDict):
    label: str


class ActionOps(Protocol):
    @request
    def run(self, *, value: str) -> str: ...


@protocol(name="example.actions", version="1")
class Actions(Protocol):
    actions: Contributions[ActionInfo, ActionOps]


class Provider(KaydenModule):
    def offers(self):
        return (Offer(Actions, {}),)

    def contributions(self):
        return (Contribution(
            Actions, "actions", "example.echo", {"label": "Echo"},
            {"run": lambda value: value},
        ),)


class Caller(KaydenModule):
    requirements = {"providers": Requirement(Actions)}

    def echo(self, text: str) -> str:
        address, = self._port.discover("providers", "actions")
        return self._port.invoke("providers", address, "run", value=text)


with Runtime({"provider": Provider(), "caller": Caller()}) as runtime:
    assert runtime.modules["caller"].echo("hello") == "hello"
```

`providers` is a declared requirement, `actions` a contribution kind in its
protocol, and `run` an action declared for that kind. If the provider is
swapped, its old addresses become invalid. A dynamic consumer can use
`DiscoverySubscription` to receive an initial snapshot and later updates.

Kayden's bundled tools and controls use this same contribution routing. A
module can provide several protocols and contributions at once.

## Lifecycle and permissions

`attach(port)` receives a scoped port while composition is prepared. Optional
`validate(port)` can inspect staged declarations, but must not call peers.
`tasks()` is collected during preparation. After routes publish, `activate()`
runs and task workers start. Return `Task(run, stop=...)` for owned workers;
at most one active task may request
`main_thread=True`. On replacement or shutdown, cooperate with `cancel()` and
task stop callbacks, then release resources in `stop()`. `can_detach()` may
delay replacement while a module has active work. Do not keep references to
another module or launch unmanaged workers that outlive your instance.

The host checks declared payload types and per-operation policy at the point
of execution. Import `OperationDefinition` and `OperationPreview` from
`kayden_runtime` and use `Offer(..., policies={"operation": OperationDefinition(...)})`
or contribution action policies when an operation needs a specific permission.
Validate application arguments in the handler as well. This broker controls
cooperative calls; it is not a sandbox for arbitrary Python code.

## Common composition failures

- **Missing or ambiguous provider:** Configure a compatible provider or an
  explicit binding; the runtime does not choose by load order.
- **Conflicting protocol:** The same name must have one equivalent normalized
  definition within a composition. Publish an intentional new version when an
  operation or payload changes.
- **Incomplete offer:** Provide a handler for every request and stream operation.
- **Static subscription:** Set `communication_mode = "dynamic"` on a module
  that receives unsolicited events or contribution snapshots.
- **Duplicate tool name:** The assistant tool catalog rejects two model-visible
  tools with the same name, even when their contribution IDs differ.
- **Provider failure:** Undeclared Python exceptions become an opaque
  `ProviderError` at the communication boundary. The host logs the original
  traceback with provider, operation, and call ID for local debugging; raise a
  declared `ApplicationError` for expected user-facing failures.

For the underlying rules, see [module communication](designs/module-communication.md)
and [runtime lifecycle](designs/runtime-and-modules.md). The
[protocol composition tests](../tests/test_protocol_composition.py) exercise independently authored protocols,
stream cancellation, event delivery, contribution discovery, and swapping.

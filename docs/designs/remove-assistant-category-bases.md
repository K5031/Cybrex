# Remove assistant category base classes

**Status: Implemented.** Bundled module entrypoints no longer inherit
assistant role classes; `conversation/components.py` has been removed.

## Purpose

The neutral runtime accepted ordinary module objects, but nearly every
bundled assistant module inherited an input, output, frontend, inference,
context, memory, tool, or action class from `conversation/components.py`.
Those classes carried the fixed-category architecture into the bundled
authoring path and made unrelated providers import conversation helpers.

Bundled modules now demonstrate the same composition model offered to
third-party modules: declare protocols, offers, requirements, contributions,
subscriptions, and tasks directly. The runtime and protocol definitions do not
change.

## Module shape

Each module keeps its own `Module` entrypoint and behavior. It may inherit the
universal `KaydenModule` defaults or implement those hooks directly. It does
not inherit an assistant role class. A simple assistant tool offers the
tool-provider protocol and returns its contributions:

```python
from kayden_runtime import KaydenModule, offer
from kayden.protocols.tools import ToolProvider
from kayden.support.tool_registration import tool_contributions

class Module(KaydenModule):
    def offers(self):
        return (offer(ToolProvider, self),)

    def contributions(self):
        return tool_contributions(__name__, self.schemas(), self.execute)
```

Registration functions take explicit callbacks for boundary conversion. A
one-operation module may use `Offer` and `Contribution` directly.

Assistant-specific conversion is now in optional `kayden/support/` functions,
with passive specifications in `kayden/protocols/`. None was moved into
`kayden_runtime`. Boundary payloads remain validated data.

## Migration and invariants

Tool modules use `support/tool_registration.py`; other bundled modules use
small support functions. Memory's passive value types are in
`protocols/memory_types.py`. Test fixtures use direct declarations too. The
role base classes and `components.py` were removed after their imports were
migrated. A subsequent [source dependency cleanup](module-source-dependencies.md)
separated protocols and helpers from executable modules.

Protocol names and normalized definitions, config identities, tool names,
permission decisions, frontend behavior, memory data, and hot-swap semantics
remain unchanged. Removing `components.py` is an import-compatibility change
for external code that inherited its classes; it does not migrate stored data.

## Trade-off

Module entrypoints contain more explicit wiring. Optional functions remove
repeated conversion logic but do not supply module identities, lifecycle, or
category inheritance. Future protocols can define their own helpers without
changing the runtime.

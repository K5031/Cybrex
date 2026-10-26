# Module source dependency boundary

**Status: Implemented for bundled sources.** Separate installation wheels
remain future work.

## Purpose

Runtime-mediated calls prevent a module from holding another active module's
object. They do not make modules source-independent. Several bundled modules
previously imported Python code from a sibling module folder. For example,
the OpenAI provider imported `chatgpt.registration`, local context imported
`cloud_context.registration`, and tool providers imported
`tools_service.registration`. Removing assistant role inheritance alone did
not remove these dependencies.

## Layout and boundary

Keep bundled protocol specifications separate from executable modules:

```text
packages/kayden/src/kayden/
  protocols/     # passive, named specifications and public payload types
  modules/       # executable providers and consumers
  support/       # optional reusable application helpers, no active modules
```

The `protocols/` folder publishes Kayden's bundled conventions, such as
`kayden.inference` and `kayden.memory`. It is **not** a runtime catalogue or a
list of allowed capabilities. Third-party authors may publish protocols from
their own packages, and modules may independently declare equivalent protocols.
The runtime imports no `kayden.protocols` code and treats every specification
the same. A shared Python import is a convenience for bundled modules, never a
condition for interoperability.

An independently installable module must not need to import another executable
module package merely to load. Its entrypoint, internal types, and registration
code belong to its own package. It may depend on `kayden_runtime`, ordinary
third-party libraries, and explicitly chosen specification or utility packages.
Such dependencies must be declared in package metadata; removing an unrelated
module implementation must not prevent this module from importing. A future
separate distribution for the bundled specifications is possible, but this
change does not require one.

Interoperability still requires a common protocol meaning. A module can define
its own complete Python declaration using the published protocol name, version,
operations, and payload types. Runtime normalization checks compatibility; the
modules need not import the same Python class. A separately published protocol
specification may be reused for convenience, but it is not an executable module
or a required runtime catalogue. Official and third-party specifications receive
identical treatment.

Module authors build offers, contributions, tasks, and subscriptions through
the top-level `kayden_runtime` API. The bundled modules currently share some
conversion code in `kayden/support/`; it is implementation code, not a second
author-facing API. No separate SDK facade or helper layer is required.

Only passive protocol declarations and public payload shapes belong in
`protocols/`; it does not own handlers, adapters, credentials, widgets, or
lifecycles. Conversion code for a module's private types can live with that
module. Reused conversion code for bundled modules lives in
`kayden/support/`; they have no module lifecycle or provider dependency. Local
presentation DTOs belong to `kayden/application/`, while the optional
`WidgetSession` helper belongs to `kayden/support/` and is created by an
ordinary module task. Moving registration helpers into `protocols/` would
merely hide implementation coupling in a new folder.

## Migration and checks

1. Move bundled passive declarations and public payload shapes from module
   folders into `kayden/protocols/`. Preserve protocol names, versions, and
   normalized definitions; move no executable module code there.
2. Move shared passive value types to `kayden/protocols/` and reusable
   conversion helpers to `kayden/support/`. Keep presentation data formats
   unchanged. The optional widget session is local to an attachment.
3. Reject sibling executable-module imports in a source-level regression test.
   Existing composition tests prove compatible independent declarations,
   provider replacement, incompatible declaration rejection, and hot swapping.
4. Update the module-authoring guide to distinguish runtime communication
   isolation from Python package dependencies.

The source boundary is enforced for bundled code. A later packaging split can
give bundled modules separate distribution wheels without changing the runtime.
We do not claim complete installation independence while all bundled modules
are shipped in the single `kayden` wheel.

The old `kayden.modules.<feature>.protocols`, registration-helper, and
`kayden.modules.conversation.frontend` import paths were removed. External
modules importing those Python paths must update to `kayden.protocols`,
`kayden.support`, or `kayden.application.frontend`. Protocol names, versions,
payloads, configuration IDs, credentials, and stored memory do not change.

## Trade-off

One bundled specification folder reduces duplicated official declarations and
makes source dependencies visible, but it is an optional convention rather than
a universal protocol registry. Shared application helpers avoid repeating
conversion code, at the cost of an application-side utility dependency. Runtime
routing, ownership, permissions, lifecycle, and hot-swapping remain unchanged.

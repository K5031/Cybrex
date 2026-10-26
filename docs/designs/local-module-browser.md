# Local module browser

**Status: Implemented in Qt.** Tauri/TUI browser views and online distribution
remain future work.

## Purpose and boundaries

The browser is a feature of the Qt UI module, not a module category or a required
controller. An application remains a composition: coordinated workflows,
decentralized events, and request-based arrangements receive the same treatment.

- Runtime: generic compatibility, routing, permissions, lifecycle, and swaps.
- Application manager: installed entry-point inventory, composition records,
  configuration edits, and persistence.
- `local_packages`: an ordinary optional provider of the module-owned
  `kayden.local_packages` protocol. It runs local Python packaging operations.
- Qt: renders the library and calls public port operations. It imports neither
  application management implementations nor other executable modules.

Package management uses an explicit provider to avoid adding Python installer
operations to the runtime. This is a backend service, not a browser module.
It can be disabled or replaced like any other protocol provider. Existing
configurations can add it from the browser; the default composition includes it.

Management does not require a conversation protocol. The existing chat UI still
requires its conversation provider; standalone non-chat UI work is separate.

## Discovery and display

`CompositionManager.catalog(runtime, view="inventory")` discovers installed
`kayden.modules` entry points and reads adjacent manifests without importing or
constructing candidates. It returns packages, configured instances, bindings, a
revision, and unsaved-state information. Default `catalog()` remains the existing
replacement view; both use the same manifests and compatibility functions.

Display name/description are optional module-owned manifest metadata, retained
separately from normalized operational definitions. They never affect protocol
fingerprints. Distribution identity/version comes from installed metadata.
Missing or invalid manifests remain visible with diagnostics. Installation does
not prove optional dependencies are present or activation will succeed.

The UI distinguishes:

- **Installed:** an entry point exists in this environment.
- **Included:** an instance exists in configuration, possibly disabled.
- **Active:** activation completed; failed activation/tasks are reported separately.
  A passive provider need not own a background worker to be active.

`Runtime.instance_states()` supplies generic lifecycle facts, including prepared,
activating, stopping, and stopped states. Package, distribution, instance, and
protocol identities are independent; one distribution may contain several
modules, each with multiple configured instances.

## Composition operations

The UI declares `catalog` and `apply_composition` host-service access. It requests
inventory directly rather than relying on conversation presentation events.
`apply_composition` accepts either the existing picker selections or an edit:

```python
{
    "format": "edits",
    "revision": inventory["revision"],
    "upsert": [{"id": "weather", "package": "example.weather", "enabled": True}],
    "remove": [],
    "bindings": inventory["bindings"],
}
```

All forms use the same staged edit path. Qt refreshes after operations; the user
can refresh to observe other callers' changes. Stale edits are rejected.
`composition.edit` is checked at the host execution boundary (default allow,
configurable ask/deny), in addition to the caller's host-service declaration.

Add, enable/disable, replace, remove, and explicit binding edits are supported.
Removing an instance does not uninstall code or delete module-owned data.
Arbitrary options remain in config.toml. Switching a package with existing options
requires editing configuration explicitly rather than transferring those options
silently. Stable IDs are preserved; unchanged implicit IDs remain implicit.

Replacement choices preserve current offers/attributes. Matching requirements is
never evidence of equivalence, and no-offer modules have no verified automatic
alternatives. Adding a new instance is not a replacement-equivalence claim. The
whole composition is validated for required providers, ambiguity, conflicting
contracts/contributions, and lifecycle restrictions before publication.
An executing main-thread UI must detach before replacing/removing itself.

## Persistence and failure

The manager serializes edits, checks the submitted revision and external config
changes, renders comment-preserving TOML, and stages/fsyncs a temporary file
before constructing candidates. It reuses `Runtime.swap()` and owner cleanup.
Only after successful publication does it atomically replace the config file.

Runtime publication and disk persistence are not one transaction. If the final
save fails, the live composition and records remain updated, the browser reports
unsaved changes, and `retry_save` retries without swapping again. Further edits
are blocked until saved. External edits require reconciliation/restart rather
than overwriting them. Pending text is in memory: a crash before file replacement
restarts from the previous saved configuration. Activation failure after route
publication is displayed as failed, not silently rolled back or labelled healthy.

Package mutations share a process-local environment gate with application
composition edits. Package requests fail fast when the gate is occupied because
waiting while holding a routing lease could deadlock a swap. External pip
processes are outside this coordination; do not mutate the environment externally
while using the browser.

## Local import and uninstall

`LocalPackages` defines `inspect(paths)`, `install(paths, fingerprints)`, and
`uninstall(distribution, version)` as ordinary request operations. Qt declares an
optional requirement. The existing permission broker checks `packages.install`
and `packages.uninstall` (both default ask) before execution and shows the
provider-generated plan. No caller-supplied user-origin flag bypasses policy.

- Import accepts local `.whl` files in a writable virtual environment. Inspection
  checks distribution identity, Python/platform constraints, dependencies, entry
  points, and module manifests without executing candidate code.
- The first version is offline. Dependencies must already satisfy requirements
  or be supplied as selected wheels. Direct URL/extra dependencies, source builds,
  and replacement/upgrades of existing distributions are rejected.
- Approved wheel hashes are checked against temporary copies before installation.
  The installer uses the application's interpreter, argument arrays, no shell,
  no index, and no implicit dependency installation. Import leaves composition
  unchanged. Newly installed modules require restart before enabling them.
  Startup distribution/RECORD stamps also detect uninstall-and-reinstall under
  the same module identity and version.
- Uninstall targets a distribution and displays all its module entry points.
  Configured instances (including disabled ones), loaded code, installed
  dependents, files outside the virtual environment, and the application's own
  distribution prevent removal. Optional dependencies conservatively block it too.
  An approved version must still match at execution.
- Bundled modules share Kayden's distribution, so their instances can be removed
  or disabled but their code cannot be individually uninstalled. Credentials,
  memories, and user files outside recorded installation files are retained.
- Package operations are not transactional. Errors can leave partial environment
  changes; the browser refreshes inventory and reports failures. Package trust is
  the user's decision; inspection is not a sandbox or safety certification.

## Verification and limits

Tests cover passive inventory, ordinary non-AI management, public API/import
boundaries, stale/external edits, config comments and identities, unsatisfied and
ambiguous requirements, activation failure, save staging/failure/retry, permissions,
and restart gating. Qt's real offscreen view exercises library search and the
existing replacement picker. Offline wheel install/uninstall runs in a disposable
virtual environment, including multi-module distributions and configured/loaded
package protections. Built-wheel checks include the browser resource and provider
entry point. Existing protocol, lifecycle, safe-boundary, and isolation tests remain.

No online Marketplace, application-preset format, source-build service, arbitrary
settings form generator, or live Python package upgrade mechanism was added.

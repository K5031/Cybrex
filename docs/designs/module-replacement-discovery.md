# Module replacement discovery

**Status: Implemented.** Binary execution bridges remain future work.

Qt now exposes this picker within the [local module browser](local-module-browser.md).
The broader installed library includes entries with missing or invalid manifests;
that visibility does not change the conservative replacement rules below.

## Purpose

The picker uses declared protocol compatibility to exclude unrelated packages.
Instance IDs such as `budget` are user-chosen labels, not module types.
Kayden may later host non-Python modules, so discovery must not depend on Python
imports or constructors.

## Package-owned declaration

Each discoverable package supplies a small, versioned manifest
alongside its implementation, extending the `module.toml` format used by Qt and
Tauri. The manifest names the package and declares its offered and required
protocols, versions, normalized-definition fingerprints, and matching details
such as offer attributes and requirement cardinality. It contains no
module-category field. Multiple offers and requirements are ordinary entries.
A package with no manifest remains usable in `config.toml` but is not
advertised as an automatic replacement.

Manifest shape (fingerprints abbreviated here):

```toml
schema = 1
package = "kayden.cloud_context"

[[offers]]
protocol = "kayden.context"
version = "2"
definition = "sha256:..."

[[requires]]
name = "inference"
protocol = "kayden.inference"
version = "2"
definition = "sha256:..."
attributes = { usage = "reported" }
optional = false
many = false
```

Single-provider requirements serialize `optional` and omit `minimum`: false
requires exactly one provider, true permits zero or one. Multi-provider
requirements serialize `minimum` and omit `optional`; the minimum alone controls
their cardinality. Older manifests with redundant fields remain readable and
normalize to the same effective declarations.

The package owns this file. The Python loader uses the installed entry point's
module location to find `module.toml` next to a package's `__init__.py`, or
`<stem>.module.toml` next to a single-file module. `PathFinder` inspects parent
package paths without executing their initializers. This supports ordinary
filesystem wheels and `src` editable installs; custom import loaders and archive
imports are not supported for manifest discovery. One distribution may contain
several modules and manifests. Package IDs must match installed entry points;
an optional `entrypoint` field must also match. Files are bounded to 256 KiB.

`kayden module manifest PACKAGE [--options JSON] [--output PATH]` generates
operational metadata from a normally constructed module and stops it afterwards.
It may therefore authenticate or allocate resources, unlike discovery. It derives
fingerprints from normalized protocols and bypasses an outdated manifest check
so developers can regenerate the file. No offered operation is invoked.

`construct()` checks actual `offers()` and `requirements` against any installed
manifest before handing the instance to the host. It rejects mismatches,
including missing or extra protocols, requirement names and cardinality,
operation restrictions, and declared matching attributes.
It stops a rejected instance; failed swaps leave the current instance and saved
configuration intact. Module checks use the same loader. Directly supplied
objects in `Runtime({...})` have no package provenance; other loaders can call
the public manifest validation functions explicitly.
The existing composition validator then checks contracts, bindings, and
contributions as it does now. A binary module could use the same manifest for
discovery, provided its future execution bridge exposes equivalent declarations
for activation checks; that bridge is outside this change.

The fingerprint covers the complete operational definition and generic
normalization-profile revision, excluding descriptions, comments, and
other non-operational documentation. Name and version alone are insufficient:
independently authored, conflicting definitions under one name must not appear
compatible. Semantic changes invisible to structural normalization still need
an explicit version change.

Encoding 1 hashes UTF-8 compact ASCII JSON of `[1, freeze(asdict(definition))]`,
with bytes encoded as lowercase hex inside the typed frozen tree. That tree
preserves scalar types, defaults, records, constraints, streaming signatures,
events, and contribution shapes. SHA-256 is prefixed with `sha256:`. The
normalized protocol profile is included; changing canonical encoding requires
an explicit format change. `protocol_fingerprint()` is the authoring API.
Schema 1 uses TOML-compatible attributes and stable offers/requirements across
constructor options. A package with option-dependent protocol shapes can omit
the manifest; parameterized manifests are not part of this implementation.

## Filtering and limits

- The generic host compares a candidate's manifest offers with the active
  instance's actual offers. A candidate must supply every currently offered
  contract; extra offers are allowed. Normalized fingerprints and matching
  attributes are compared without knowing protocol meanings or module names.
  A successful comparison of a non-empty offer set establishes compatibility
  with those contracts only. It does not establish equivalent behavior of
  tasks, event handling, contributions, or other externally observable effects.
- For an inactive instance, use its configured package's manifest as the
  reference. The configured package always remains visible even if it lacks a
  manifest or optional dependencies.
- Modules with no offers, including current Qt/TUI/Tauri frontends, have no
  offered contract against which this rule can verify a replacement. Classify
  other candidates as unverified; matching requirements never establishes
  replacement compatibility. A GUI and a conversation logger may consume the
  same protocols while providing entirely different behavior. Keep the
  configured package visible and omit unverified alternatives from the
  compatibility-filtered picker initially; users can still select them
  explicitly through configuration. Unknown compatibility is distinct from a
  known contract mismatch. Supporting automatic replacement for these modules
  requires meaningful module-owned contracts describing their provided
  responsibilities; do not introduce runtime categories or infer them from
  dependency lists.
- A manifest match only prefilters the menu. The candidate may have missing
  dependencies, package-specific options, unsatisfied requirements, explicit
  binding conflicts, contribution conflicts, or a busy lifecycle. Full
  validation and safe swapping still happen on Apply. The UI must not claim
  that a listed candidate is guaranteed to activate. Successful composition
  validation also cannot prove arbitrary behavioral equivalence.
- Invalid or internally conflicting manifests are logged and omitted from
  suggestions. Missing manifests are silently omitted. None cause the running
  composition to fail merely because the picker opens. Manifest checks never grant permissions or
  establish trust in an untrusted executable module.

## Ownership and verification

`kayden_runtime.manifests` implements data normalization, fingerprints, declaration
comparison, and compatibility classification, exported through `kayden_runtime`.
It has no application vocabulary or filesystem discovery assumptions.
`kayden.application.manifests` locates Python package files and renders generated
TOML. `CompositionManager` uses these public checks to build the catalog. Qt
renders the returned choices; the existing stage/swap path validates Apply.

Tests cover independent equivalent declarations, operational/documentation
changes, conflicting identities, multiple offers, no-offer consumers with the
same requirements, malformed/missing metadata, import-free discovery, and cleanup
on rejected replacements. Every bundled manifest is checked against bound
implementation declarations without acquiring hardware or credentials; normal
loading and module checks compare fully initialized instances. The headless Qt
test renders a real filtered catalog. Wheel verification checks manifest
resources, installed discovery and validation. The standalone non-AI runtime
proof exercises the public manifest API while rejecting all application imports.

The trade-off is a static declaration that must be generated or checked against
the implementation. In return, Kayden can inspect installed candidates without
running them and can later use the same discovery boundary for binary modules.

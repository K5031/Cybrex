# Kayden Runtime

A category-independent Python module host. It owns protocol normalization,
validated data routing, permissions, lifecycle and safe-boundary replacement;
applications own the protocols they choose to implement.

Install from the repository with:

```sh
python -m pip install -e ./packages/runtime
```

Public imports are under `kayden_runtime`. Protocol authors use Python
`typing.Protocol`/`TypedDict` and the generic `protocol`, `request`, `stream`,
`Event` and `Contributions` helpers. Independently authored equivalent
declarations interoperate without sharing application class objects. A name
has one complete definition per composition; different versions under the same
name conflict. The initial typing profile is deliberately bounded.

See `docs/designs/runtime-package-boundary.md` in the repository for the profile,
proof fixtures and cooperative security boundary. Bundled application modules
also use this data path; the former nominal request/event/contribution route is
removed. Extensible external formats can explicitly use bounded `Data`, never
arbitrary Python objects. Private properties become ordinary read-only requests.
This package has no default assistant workflow, UI dependency, model catalogue,
Marketplace downloader or JSON Schema dependency. It executes trusted Python;
it is not a sandbox.

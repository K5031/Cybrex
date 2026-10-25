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

## Releasing

Runtime and application releases are independent. After updating the version in
`packages/runtime/pyproject.toml`, publish a GitHub release with the matching
`runtime-v<version>` tag (for example, `runtime-v0.1.0`). Pushing a tag alone
does not publish the package. `.github/workflows/publish-runtime.yml` verifies
the version, runs protocol/composition tests, builds and checks wheel/sdist
metadata, and runs the isolated non-AI wheel proof before publishing only
`kayden-runtime` to PyPI. Application releases use `v<version>` instead;
the two workflows ignore each other's release tags.

Before the first release, configure a PyPI Trusted Publisher (or pending
publisher for a new project) for `kayden-runtime`: GitHub owner `K5031`,
repository `Kayden`, workflow `publish-runtime.yml`, environment `pypi`.
No PyPI API token is needed. See the
[PyPI Trusted Publishing guide](https://docs.pypi.org/trusted-publishers/).
Publish the runtime version required by an application release before releasing
that application. An unchanged runtime version does not need republishing.

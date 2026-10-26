# One Kayden distribution

**Status: Implemented.** The single-distribution design and subsequent root-layout
revision were reviewed before implementation.

## Purpose

Kayden previously published `kayden` and `kayden-runtime` from separate project
directories. The application pinned the runtime release, development installed
both, and CI and publishing maintained two package paths. They now form one
distribution while the neutral runtime and public module API remain intact.

## Package and dependency boundary

- Keep one Python project at the repository root, with `pyproject.toml`,
  `src/kayden/`, and `src/kayden_runtime/`. The public runtime import remains
  `kayden_runtime`; `kayden` imports it, never the reverse. The intermediate
  `packages/kayden/` directory and its duplicate README/licence are removed.
- The `kayden` wheel contains both `kayden/` and `kayden_runtime/`. Remove the
  `kayden-runtime` distribution dependency from application metadata. Do not
  create a compatibility shim or a second published wheel.
- Preserve existing module entry-point names, protocol names and versions,
  configuration, user files, database migrations, and runtime behavior. This
  change does not merge the runtime's generic protocols with application-owned
  protocols or give bundled modules special treatment.
- A third-party module continues to import `kayden_runtime`. Its distribution
  dependency changes from `kayden-runtime` to `kayden` when it adopts this
  release. Existing `kayden-runtime` releases cannot be retracted, but new
  runtime-only releases stop. Document this packaging break explicitly. Existing
  development environments must uninstall `kayden-runtime` before installing
  the unified distribution to avoid two distributions owning the same import
  namespace; CI verifies the new wheel in a clean environment.

## Build, checks, and release

- Update source-path assumptions in `pytest.ini`, isolated subprocess tests,
  architecture tests, wheel checks, CI, and documentation. Retire the former
  `packages/runtime/` project, its package README/licence copies, and
  `.github/workflows/publish-runtime.yml`. Keep the repository licence and move
  any enduring runtime API guidance into the module-authoring documentation.
- Replace the runtime-only wheel check with a check of the **single Kayden
  wheel**. Install it in an isolated target without dependencies and run the
  existing non-AI proof with application imports blocked. This verifies that
  the `kayden_runtime` namespace remains independently importable and neutral,
  even though it is no longer independently installable.
- Also install the built wheel in a clean environment with its normal
  dependencies, check bundled entry-point discovery and packaged resources,
  and run a minimal application composition. Source/editable tests remain the
  broader behavioral suite. Build and check the wheel/sdist in one `v<version>`
  release workflow, and run the wheel checks before publication.
- Keep the Python-version matrix and optional desktop/voice jobs, adjusting
  paths and install commands. Retain source checks against application imports
  into runtime code and sibling executable-module imports.

## Migration order and invariants

1. Move the runtime source without changing its API or logic; update project
   metadata and test import paths.
2. Update the wheel proof and add the application-wheel smoke check.
3. Consolidate CI and publishing, then update installation and architecture
   docs. Mark older two-distribution design records as historical where needed.
4. Run the full suite, lint, clean wheel/sdist builds, installed-wheel proofs,
   and the desktop workflow's available local checks.

The runtime must still run the non-AI proof without importing `kayden` or any
third-party dependency. No application protocol catalogue or assistant-specific
branch may enter `kayden_runtime`. No config, credential, memory, or model path
changes are part of this migration.

## Trade-offs

One distribution removes version coordination and duplicate release machinery.
It also means a developer using only the generic runtime installs Kayden's base
dependencies. The unchanged import namespace and isolated wheel proof preserve
code-level neutrality, but distribution-level independence intentionally ends.

## Verification

The initial nested-layout migration passed the full source suite on Python 3.15
(466 tests and 38 subtests). Ruff,
wheel and sdist builds, and distribution metadata checks pass. The built wheel
passes the isolated non-AI proof without importing `kayden`, plus installed
entry-point/resource and tool-composition smoke checks. A clean Python 3.15
environment also installs the wheel with its declared dependencies and passes
the application smoke check. CI repeats the installed-wheel checks across its
Python matrix; live model, desktop and audio integrations remain separate.
The repository-root layout passed the same suite and checks, including a clean
wheel installation with dependencies; the local editable install now points to
the repository root.
The wheel gate compares every bundled entry point with project metadata, and
the source distribution is also installed and smoke-tested in a clean environment.
Optional jobs load the real Qt view, check speech backend imports, and test the
Tauri client against Python bridge event fixtures without requiring hardware.

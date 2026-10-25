## Git Workflow

Use `develop` for integration of ongoing work. Keep `main` for validated,
release-ready checkpoints.

Start feature and refactor branches from `develop` and merge them back into
`develop`. Small changes may be made directly on `develop`. Run the relevant
checks before merging completed release work into `main`.

Do not rewrite existing history to establish this workflow. Commit and push
only when requested by the user.

## Design Documentation

Before implementing significant architectural changes or new features, create or update a design document under `docs/designs/`.

Keep all design documents, including unreleased proposals, in version control under `docs/designs/`. Clearly distinguish proposals from implemented behavior. Once a change is implemented, update the relevant documents to reflect its actual behavior and limitations.

Design documents should explain:

- The purpose and intended behavior.
- The proposed architecture and interfaces.
- Important design decisions and trade-offs.
- Relevant invariants and constraints.

Keep documentation concise and proportional to the complexity of the change.

Consult existing design documents before modifying related components. Update them whenever implementation changes invalidate their contents.

For significant architectural changes, present the design for review before implementation.

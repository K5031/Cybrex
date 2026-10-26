# Design documents

These documents record the architectural contracts that are difficult to infer
from any one source file. They describe the current implementation unless a
section is explicitly marked **Proposed**.

- [Runtime and modules](runtime-and-modules.md)
- [Removing assistant category bases](remove-assistant-category-bases.md)
- [Module source dependency boundary](module-source-dependencies.md)
- [Module communication architecture](module-communication.md)
- [Module replacement discovery](module-replacement-discovery.md)
- [Local module browser](local-module-browser.md)
- [Capability composition design record](capability-composition.md)
- [Frontend API and contributions](frontend-api-and-contributions.md)
- [Removing frontend-specific host wiring](remove-frontend-host-special-cases.md)
- [Continuity memory](continuity-memory.md)
- [Permission broker](permission-broker.md)
- [Runtime package and Python protocol boundary](runtime-package-boundary.md)
- [One Kayden distribution](unified-kayden-distribution.md)
- [Sherpa-ONNX speech output](sherpa-tts-prototype.md)

The Python protocol boundary and bundled application migration are implemented.
Its document records the supported profile, ownership and remaining limits.

Before changing one of these systems, read its design document and update it as
part of the same change. A significant proposed change should be reviewed before
implementation.

All designs, including unreleased proposals, belong in version control here.
Mark proposals and historical design records clearly so they are not mistaken
for descriptions of the current implementation.

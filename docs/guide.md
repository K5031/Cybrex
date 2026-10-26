# Kayden guide

Installation, configuration, and module development. Paths and shell commands
refer to the repository root unless noted otherwise.

- [Installation](#installation)
- [Configuration](#configuration)
- [Voice](#voice)
- [Built-in modules](#built-in-modules)
- [Continuous memory](#continuous-memory)
- [Runtime module swapping](#runtime-module-swapping)
- [Writing a module](#writing-a-module)
- [Tests](#tests)

## Installation

```bash
python -m pip install kayden
kayden
```

To work from a source checkout instead:

```bash
git clone https://github.com/K5031/Kayden.git
cd Kayden
python3.15 -m venv venv
source venv/bin/activate
python -m pip install -e ".[dev]"
```

One `kayden` distribution contains the application and the neutral
`kayden_runtime` import API. Application releases use `v<version>` tags.
There is no separate runtime install or release.

Development uses `develop` as the integration branch; `main` holds validated,
release-ready checkpoints. Start feature and refactor branches from `develop`
and merge them back there. Small changes can go directly onto `develop`.
Merge tested release work into `main` when ready to release, then create the
appropriate release tag. Existing release tags and history remain unchanged.

Python 3.15 is the development and release default (`.python-version`). The base
application and neutral runtime code retain Python 3.10–3.15 compatibility in CI.
Pushes and pull requests test Python 3.10 and 3.15; weekly and manually triggered
runs check every supported minor version. Separate jobs check Sherpa speech
output and load the real Qt view on the latest Python. Weekly/manual jobs check
the voice input and dictation dependencies on Python 3.12 without downloading
model weights or opening an audio device. Tauri builds and bridge contract tests
run when its module, presentation protocol, or desktop workflow changes, and
can also be triggered manually.
Optional Qt, voice, and local-model backends have their own dependency support;
the base test matrix does not certify those extras on every Python version.
When upgrading an existing checkout, create a fresh environment with the new
interpreter (for example, `python3.15 -m venv .venv`) and reinstall your selected
extras there. Keep the old environment until the replacement works; an existing
virtual environment does not change interpreters when the project default changes.

If this checkout was installed with the former `k` or `kayden-runtime`
distribution, remove those editable installs before reinstalling. Two
distributions must not own the same `kayden_runtime` import path:

```bash
python -m pip uninstall k kayden-runtime
python -m pip install -e ".[dev]"
```

The base installation supports the TUI, DeepSeek, OpenAI API, and ChatGPT plan
modules. The self-contained Tauri frontend module is currently built from the
source checkout.
Install only the other optional features you need:

```bash
python -m pip install "kayden[local]"         # local llama.cpp core
python -m pip install "kayden[voice-dictation]"  # push-to-talk with Faster Whisper
python -m pip install "kayden[voice-input]"      # always-listening OpenAI Whisper
python -m pip install "kayden[voice-output]"     # Sherpa-ONNX speech output
python -m pip install "kayden[all]"              # everything
```

When working from a checkout, append the same extra to the editable install—for
example, `python -m pip install -e ".[local,dev]"`.

If you'll use a local core or memory module, drop the GGUF models you want into
`models/` when running from a checkout. A regular installation uses
`$XDG_DATA_HOME/kayden/models/` (normally `~/.local/share/kayden/models/`).

Run it:

```bash
kayden
# Or: python -m kayden
```

On first run this creates `~/.config/kayden/config.toml` and
`~/.config/kayden/system_prompt.txt` from defaults bundled with the package.
Edit `config.toml` to pick your modules and `system_prompt.txt` to customize the
assistant's personality.

Some modules need credentials. The `deepseek` core reads `DEEPSEEK_API_KEY`,
while the `openai` core reads `OPENAI_API_KEY`. The separate `chatgpt` core opens
the official Continue with ChatGPT flow and uses an eligible Plus or Pro plan.

## Configuration

The default configuration uses DeepSeek, the full-screen TUI, continuous local
history, and the starter tool set. The [bundled configuration](../src/kayden/resources/config.example.toml)
contains the complete composition. List package names directly, or mix in inline
tables for options, explicit IDs, or disabled instances. For example, two entries
from the default:

```toml
modules = [
    "kayden.tui",
    "kayden.deepseek",
]

[assistant]
name = "Kayden"

[permissions]
# Exact operation overrides: "allow", "ask", or "deny".
# "tool.forget_memory" = "deny"
```

`"kayden.tui"` is shorthand for `{ package = "kayden.tui" }`. An `id` is optional
and defaults to the exact package name. To configure an entry inside that array:

```toml
modules = [
    "kayden.tui",
    { id = "model", package = "kayden.deepseek", options = { model = "deepseek-chat" } },
]
```

Existing `[[modules]]` table syntax is also supported; the detailed examples below
use that alternative. Choose one form per file—TOML cannot define `modules` both
as an array assignment and as `[[modules]]` tables. Put a root `modules = [...]`
assignment before `[assistant]`, `[permissions]`, and other table headers.

`assistant.name` is the user-facing identity shown by every frontend. Changing
it updates the window title, logo, assistant labels, and message composer; it
does not rename the Kayden application or rewrite the system prompt.

Kayden authorizes model tools and module-contributed controls at their actual
execution boundaries. Ordinary operations, including forgetting one named
memory, are allowed by default. Configure `tool.forget_memory` as `"ask"` or
`"deny"` if you want a stricter policy. Each approval applies only to that
request and its exact arguments. The broker governs cooperative module
operations; it is not a sandbox for untrusted Python modules.

For fully local inference, install the `local` extra and change the model and
budget entries to:

```toml
[[modules]]
id = "model"
package = "kayden.llama_cpp"

[[modules]]
id = "budget"
package = "kayden.local_context"
```

The local core does not support native tool calling yet, so the action strategy
does not advertise tools to it.

To use OpenAI instead, keep the cloud context package and change the model entry:

```toml
[[modules]]
id = "model"
package = "kayden.openai"
```

Then provide `OPENAI_API_KEY` in the environment.

Web search and page fetching are separate modules. The default `web_exa`
search module uses Exa's hosted MCP endpoint anonymously, subject to its free
rate limits. Set `KAYDEN_EXA_API_KEY` (or `EXA_API_KEY`) for your own Exa quota.
`web_fetch` retrieves a chosen page directly and may send its URL to Jina Reader
when the site blocks direct access or requires JavaScript.

To use a self-hosted SearXNG instance instead, replace `web_exa` with
`web_searxng` and configure its base URL:

```toml
[[modules]]
id = "search"
package = "kayden.web_searxng"
[modules.options]
base_url = "http://127.0.0.1:8888"
```

The SearXNG instance must enable JSON responses. You can alternatively set
`KAYDEN_SEARXNG_URL`. Do not enable both search modules simultaneously because
both intentionally provide the same `search_web` tool. Use `web_fetch` alongside
one search provider for reading pages and searching, respectively.

To use your ChatGPT plan instead of API billing, set:

```toml
[[modules]]
id = "model"
package = "kayden.chatgpt"
```

On first launch Kayden opens the system browser for ChatGPT sign-in and plan-use
consent. It stores the issued OAuth registration and rotating tokens in
`~/.config/kayden/chatgpt.json` with owner-only permissions on Unix. Kayden uses
the first model visible to the connected account; set `KAYDEN_CHATGPT_MODEL` to
request a specific available model. The Tauri frontend also turns its model badge
into a selector when the selected core advertises multiple models; a selection
applies to subsequent responses for the current run. This connection does not give Kayden access
to ChatGPT conversations or memories. Disconnect the app in ChatGPT settings if
the local credentials are ever exposed.

Choose the user experience independently from the rest of Kayden:

```toml
[[modules]]
id = "ui"
package = "kayden.tui"  # or kayden.qt / kayden.tauri
```

The Qt frontend's Python dependencies are available through pip. Install them,
then select it in the config:

```bash
pip install "kayden[qt]"
```

Minimal Debian/Ubuntu installations also need Qt's system graphics libraries,
even when running the offscreen test with software rendering:

```bash
sudo apt-get update
sudo apt-get install -y libegl1 libgl1
```

```toml
[[modules]]
id = "ui"
package = "kayden.qt"
[modules.options]
width = 1000
height = 760
```

It supports streamed responses, tool and error activity, interruption, push-to-talk
controls, assistant identity, transcript restoration, and runtime model selection.

The desktop module opens in its full layout by default. For its compact
always-on-top layout, add module-owned settings:

```toml
[[modules]]
id = "ui"
package = "kayden.tauri"
[modules.options]
mode = "floaty"
```

The `tauri` module owns its React/TypeScript client, Rust shell, Python bridge,
metadata, and tests as one removable unit. The conversation workflow coordinates
models, memory, actions, and tools; the desktop client connects through an
authenticated local bridge bound only to `127.0.0.1`.

To run the desktop client from a checkout, install Node.js, Rust, and
[Tauri's platform prerequisites](https://v2.tauri.app/start/prerequisites/),
then prepare the frontend once:

```bash
cd src/kayden/modules/tauri/desktop
npm install
cd ../../../../..
```

With the Tauri package selected, `kayden` launches the Tauri development client
automatically. `KAYDEN_TAURI_MODE` can override the configured mode for a
single launch. A prebuilt client can be selected with
`KAYDEN_DESKTOP_BINARY=/path/to/kayden-desktop`. The future module marketplace
can install or remove the complete `tauri` directory and its platform binary
without changing Kayden's runtime or TUI.

### Voice

Voice remains optional. Install either or both extras, then add the modules you
want to `~/.config/kayden/config.toml`:

```toml
[[modules]]
id = "microphone"
package = "kayden.dictation"  # push-to-talk with Faster Whisper + Silero VAD

[[modules]]
id = "speech"
package = "kayden.sherpa_tts"
```

Sherpa-ONNX uses the Kokoro model without installing the Python Kokoro/Misaki
stack. Install `voice-output` (or, from this checkout,
`python -m pip install -e ".[voice-output]"`).

Selecting this optional module opts into a one-time model download (~400 MB)
when no local model path is supplied. Setup shows console download progress,
fetches a pinned revision from the maintainer's
[model repository](https://huggingface.co/csukuangfj/kokoro-multi-lang-v1_0),
and checks the model/voice SHA-256 values before marking the cache ready. No
Hugging Face login is needed. Later starts verify/reuse the cache without network
access. The default cache is `$XDG_CACHE_HOME/kayden/sherpa_tts/`, normally
`~/.cache/kayden/sherpa_tts/`; `cache_dir` can override it.

Optional settings include `speaker_id` (default `3`, `af_heart` in the pinned
bundle), `speed` (`1.0`), `num_threads` (`2`), and `device` (the normal
output-device name or index). Set `download_model = false` to forbid downloads.
English pronunciation is generated with bundled eSpeak through `phonemizer-fork`
and passed explicitly to Sherpa, rather than relying on a dictionary that drops
unknown words. This also handles contractions and names/acronyms. These optional
phonemizer/eSpeak components retain their own upstream licences.
An explicit `model_dir` or `KAYDEN_SHERPA_MODEL_DIR` uses your local extracted
bundle instead; it is never overwritten or automatically repaired. For example:

```toml
options = { model_dir = "/path/to/kokoro-multi-lang-v1_0", download_model = false }
```

The legacy `kayden.kokoro` backend has been removed. Existing configurations can
keep their speech instance ID and change its package to `kayden.sherpa_tts`;
replace backend-specific options such as `voice` with the options above. Both
`voice-output` and `all` include Sherpa and its pronunciation dependencies.
Cached models, credentials, memory and prompts do not need to be recreated.

You can also prepare the model before launching Kayden, without opening an audio
device. The command asks before downloading; add `--yes` for unattended setup:

```bash
python -m kayden.modules.sherpa_tts --install-model
```

Before enabling playback, generate a listening WAV without opening an audio device:

```bash
python -m kayden.modules.sherpa_tts --output /tmp/sherpa-listen.wav
python -m kayden.modules.sherpa_tts --output /tmp/sherpa-cancel.wav --cancel-after 0.25
```

The command refuses to overwrite files and reports first-audio latency, total
synthesis time, audio duration, real-time factor, and cooperative cancellation
return latency when requested. Synthesis timing includes WAV conversion/writing
but excludes model loading/setup; these are not end-to-end playback measurements.
The probe asks before a first-use download; noninteractive use requires `--yes`.
Use `--offline` to forbid network access, or `--model-dir` to select an existing
bundle. See [implementation and evaluation status](designs/sherpa-tts-prototype.md)
for the checks performed and remaining playback limitations.

With `dictation`, press the GUI's **Mic** button or `Ctrl-Y` in the TUI to
start recording, then use the same control to stop. Kayden inserts the
transcript into the message composer so you can correct it before sending.
Press Escape while recording in the TUI to discard the clip. The transcription
model is loaded lazily on the first completed recording.

The `kayden.whisper` package remains available for hands-free,
always-listening input. Install `voice-dictation` for `dictation`, or
`voice-input` for `whisper`. Whisper contributes a microphone mute toggle to
frontends that render generic controls. In the TUI, use `/mute`; `/controls`
lists all controls contributed by the active modules.

Check what Kayden can actually access before launching it:

```bash
kayden doctor
```

The command lists the microphone and output devices visible to Kayden. If the
desired device is not selected automatically, set `KAYDEN_INPUT_DEVICE` or
`KAYDEN_OUTPUT_DEVICE` to either its numeric index or part of its displayed
name. Whisper now defaults to the much smaller `base.en` model; override it with
`KAYDEN_WHISPER_MODEL`. Dictation defaults to `small.en`; override it with
`KAYDEN_DICTATION_MODEL`, `KAYDEN_DICTATION_DEVICE`, and
`KAYDEN_DICTATION_COMPUTE_TYPE`. Dictation uses portable CPU `int8` inference
by default; opt into an installed CUDA runtime with
`KAYDEN_DICTATION_DEVICE=cuda`. Configure Sherpa speech output with its module
options, including `speaker_id`, `speed`, `num_threads`, and `device`.

Whisper submits a phrase after about 2 seconds of silence. This keeps voice
input conversational while still allowing brief pauses within a sentence.
Its ambient calibration rejects implausibly high thresholds and falls back to
the configured value. For a microphone whose driver reports unreliable ambient
levels, use a fixed threshold:

```toml
[[modules]]
id = "microphone"
package = "kayden.whisper"
[modules.options]
energy_threshold = 1000
calibrate = false
```

The first Whisper or Sherpa launch may download model data, so it needs network
access. On Linux the process must also be able to reach PipeWire/PulseAudio (or
ALSA) and its microphone permission must be enabled. A sandbox or container
without `/dev/snd` and the desktop audio socket cannot provide voice.

In compact arrays, put package options in an inline `options = { ... }` table.
With `[[modules]]`, use the immediately following `[modules.options]` table.
Set `id = "model"` for a role label, or use different explicit IDs such as `fast`
and `smart` for multiple instances of the same package. Effective IDs must be
unique, including disabled entries; no numbered IDs are generated. Update an
existing instance rather than adding the same ID twice. Requirements
resolve automatically when there is one matching provider; use
`[bindings.<consumer-id>]` to select explicitly when several providers match.
One module can provide several capabilities, and multiple modules can provide
the same capability to different consumers.

When an ID contains dots, quote it in binding tables:

```toml
[bindings."kayden.native_action"]
inference = "fast"
```

The example selects an explicitly named `fast` provider when several match.
UI package changes preserve the original instance ID by saving it explicitly,
so bindings and contributed-control addresses remain stable after restart.

Only the instance-based format is supported. If upgrading a category-based config,
back it up and start from the bundled composition: replace `frontend = "qt"` with
an instance using `package = "kayden.qt"`, and similarly select `kayden.chatgpt`,
`kayden.continuity`, and other packages. Move each selected module's settings into
its `[modules.options]` table. Keep the conversation and tool-service instances,
and copy your `[assistant]`, `[permissions]`, and any custom database paths.
Credentials, system prompts, and memory databases do not need to be recreated.
The old combined `web` tool is now separate `kayden.web_fetch` and
`kayden.web_exa` (or `kayden.web_searxng`) instances. A TUI or GUI already handles
typed input; add `kayden.terminal_input` only if you explicitly need auxiliary
terminal input. No old category registry or runtime adapter is loaded.

## Built-in Modules

| Capability | Module | Description |
|---|---|---|
| frontend | `tui` | Full-screen terminal chat with streaming, scrolling, and interruption |
| frontend | `tauri` | React/Tauri desktop chat with full and compact floating layouts |
| frontend | `qt` | Native PySide6/QML desktop chat with pip-installable Python dependencies |
| input | `dictation` | Push-to-talk Faster Whisper input with VAD and editable transcripts |
| input | `whisper` | Optional microphone input available to every frontend |
| output | `sherpa_tts` | Optional Sherpa-ONNX/Kokoro speech output with automatic model setup |
| core | `llama_cpp` | Local inference via llama.cpp, using a GGUF model from `models/` |
| core | `deepseek` | Cloud inference via the DeepSeek API |
| core | `openai` | Cloud inference via OpenAI (`gpt-6-luna` by default), with streaming and native tool calling |
| core | `chatgpt` | OpenAI Responses inference using an eligible ChatGPT Plus/Pro plan and browser sign-in |
| context | `local_context` | Selects active context and requests compaction using a local tokenizer |
| context | `cloud_context` | Selects active context and requests compaction using cloud usage reports |
| memory | `continuity` | Owns active conversation, bounded working memory, and searchable historical summaries in SQLite |
| action | `native_action` | Runs the inner model/tool loop using the core's native function-calling protocol |
| conversation | `conversation` | Owns turn ordering, interruption, context assembly, and compaction |
| package management | `local_packages` | Offline wheel import and unused module distribution uninstall |
| tool catalog | `tools_service` | Exposes contributed tools through a mediated capability |
| tools | `clock` | Exposes the current local date and time |
| tools | `calculator` | Safely evaluates arithmetic and common mathematical functions |
| tools | `filesystem` | Reads, searches, creates, edits, moves, and deletes files beneath allowed roots |
| tools | `web_fetch` | Extracts readable text from public pages, with a reader fallback |
| tools | `web_exa` | Searches through Exa's hosted MCP endpoint |
| tools | `web_searxng` | Searches through a configured SearXNG instance |

## Continuous Memory

Kayden's `continuity` memory module presents one ongoing conversation instead of
requiring the user to manage sessions. Recent user and assistant messages are saved to
`$XDG_DATA_HOME/kayden/continuity.sqlite3` (normally
`~/.local/share/kayden/continuity.sqlite3`) and recent messages are restored when
the app starts.

Near the model's context limit, the application asks the selected core to consolidate
older context while the memory module retains the latest complete turns verbatim.
The cloud policy compacts by token budget rather than message count: for its default
60k working context it targets roughly 33k tokens of recent conversation, a summary
below 4k, up to 4k for durable memories, and 19k free after compaction. Compaction
starts at a lower 10k free-space watermark so it does not run after every exchange.
Each appended historical summary has a separate 4k-token limit under the cloud policy;
the archive as a whole has no configured size limit. Historical search requests three
matches by default and returns at most roughly 8k tokens of archive text. These are
budgets rather than separate storage limits.

Every consolidation produces three outputs in one model call. It replaces the rolling
summary and long-term memory document, while permanently appending a standalone
historical summary of only the newly consolidated messages. Repeated replacement gives
working conversational detail gradual decay: old information can survive indefinitely
when it remains relevant, but must compete with newer context for a fixed summary
budget. Stable facts, preferences, meaningful experiences, decisions, and ongoing work
are maintained separately as flexible Markdown long-term memory. Non-overlapping
historical summaries form a searchable archive. Original user and completed assistant
messages remain in SQLite after compaction, outside ordinary model context.

Continuity validates all three generated documents against their token budgets and
retries one rejected result. It commits the new summary, long-term memory, historical
entry, source-message associations, and checkpoint in one SQLite transaction. Failed,
interrupted, malformed, or oversized consolidation leaves the previous state and
original messages intact.

Existing named key/value memories migrate once into the text memory document. The old
`compacted_history_messages` setting is accepted for configuration compatibility but
no longer limits the archive. Originals deleted by older Kayden versions cannot be
recovered during migration.

The selected memory module contributes its own actions automatically; continuity
provides `search_history`, `read_history_messages`, `remember`, `forget_memory`,
`delete_history_segment`, and `list_memories`. `search_history` locates relevant
historical summaries; `read_history_messages` retrieves their exact original
messages in bounded chronological pages. The other actions handle explicit user
requests. `forget_memory` removes only a long-term-memory line; archive deletion
removes one entire historical segment and its originals. It does not automatically
remove related text from rolling or long-term memory. Every message leaving active
context is reviewed during mandatory consolidation. Set `KAYDEN_DATA_DIR` to
relocate the continuity database.

## Runtime Module Swapping

The generic host owns module lifetime and resolved bindings. The conversation
workflow owns the turn worker. Embedded callers can prepare one or several
replacement instances and publish them together:

```python
from kayden.application.configuration import construct

runtime.swap({"model": construct("kayden.openai")})
runtime.swap({
    "model": construct("kayden.llama_cpp"),
    "budget": construct("kayden.local_context"),
})
```

The Qt frontend exposes the same mechanism through **Modules → Composition →
Replace packages**. Each configured instance has one package selector. The menu keeps the configured
package and lists installed alternatives whose manifests preserve its offered
protocols and attributes. For example, a context-policy instance lists
`cloud_context` and `local_context`, not speech outputs. Modules without offers
(including current frontends) have no automatically verified alternatives;
change their package explicitly in `config.toml`. Matching dependencies alone
does not prove replacement compatibility. Packages without manifests remain
usable in configuration but are not suggested as replacements. Changes are staged
together, validated on Apply, activated at a safe boundary, and written back to
`config.toml`.
An active main-thread UI must detach before its own provider is replaced.

A turn that is already running finishes with the exact module generation it began
with. Later turns use the replacements. Failed preparation or compatibility checks
leave the active modules unchanged. Memory-provided actions and continuous input
workers are updated with their owners. The conversation workflow itself can be
replaced when it has no pending input or capture work; the UI's runtime-owned
connection continues routing through its new binding.

The filesystem tool accepts relative paths beneath the directory where Kayden
was launched and absolute paths beneath the user's home directory. Configure a
different allowlist when needed:

```toml
[[modules]]
package = "kayden.filesystem"
[modules.options]
roots = ["~/Projects", "~/Documents", "/tmp"]
allow_hidden = false
max_file_bytes = 262144
```

`KAYDEN_FILESYSTEM_ROOTS` provides the same allowlist as a platform-separated
environment value; the older single `KAYDEN_FILESYSTEM_ROOT` remains supported.
The module can list roots and directories, read files, search filenames and text,
create or replace files, perform exact text edits, create directories, move paths,
and delete paths. Reading, listing, and searching are allowed by default. Every
filesystem mutation—creating, overwriting, editing, moving, or deleting—asks for
permission by default. Exact `[permissions]` rules can make any operation always
allow or deny.

Paths are normalized before use, symlink escapes are rejected, configured roots
cannot be moved or deleted, and hidden paths remain inaccessible unless
`allow_hidden = true`. When using a cloud core, remember that file contents
returned by the tool are sent to that model.

## Local module library

In Qt, open **Modules** to search installed modules and inspect their descriptions,
protocols, distribution versions, and current instances. **Installed** means the
package exists; **included** means an instance is configured; **active** means it
has activated successfully. Missing manifests and activation failures are shown
explicitly. Browsing does not run module constructors.

Use **Add to composition** to create an instance. The composition view supports
enabling/disabling, removing instances, replacing compatible packages, and editing
explicit bindings. IDs remain stable across replacements. Package-specific options
stay in config.toml. Apply rejects incompatible compositions and stale edits;
unsaved live changes display a **Retry save** action. Do not externally edit the
configuration while applying changes in the UI.

**Import…** and **Uninstall distribution…** use the optional `kayden.local_packages`
provider, included in new default configurations. With an older configuration,
find **Local packages** in the installed list and add it to the composition first.

- Import selects local Python `.whl` files, including any missing dependency
  wheels. There are no automatic downloads. Existing distributions are not
  upgraded/replaced, and source archives/direct URL or extra dependencies are
  unsupported. Packages contain executable code; import only packages you trust.
- Review the package plan and permission prompt. Installation uses Kayden's own
  writable virtual environment. Restart before enabling newly installed modules.
- **Remove from composition** removes an instance; **Uninstall** removes a whole
  distribution and may affect several modules. Remove its configured instances
  first. Loaded packages require a restart before uninstalling, and dependent
  distributions block removal. User memories and credentials are retained.
- Bundled modules share Kayden's distribution and cannot be uninstalled
  individually. Disable/remove their instances instead.
- `packages.install` and `packages.uninstall` ask permission by default;
  `composition.edit` allows composition changes by default. Exact `[permissions]`
  overrides apply. Package operations can fail partially; inspect the refreshed
  inventory after an error rather than assuming rollback.

The full browser is currently Qt-only. Its management services and the package
protocol are available to other modules; they do not depend on chat or AI.

## Writing a Module

For a complete walkthrough, glossary, and examples of requests, streams,
events, contributions, lifecycle, and packaging, see the
[module authoring guide](module-authoring.md).

Module factories declare requirements, capability offers, optional contributions,
and owned tasks. Category inheritance is not required. For example, a shared
extension contract and its provider can look like:

```python
from typing import Protocol
from kayden_runtime import Offer, Requirement, protocol, request

@protocol(name="example.weather", version="1")
class Weather(Protocol):
    @request
    def forecast(self, *, city: str) -> str: ...

class Module:
    def offers(self):
        return (Offer(Weather, {"forecast": self.forecast}),)

    def forecast(self, city):
        return f"Forecast for {city}"

class Consumer:
    requirements = {"weather": Requirement(Weather)}

    def attach(self, port):
        self.port = port

    def check_weather(self):
        return self.port.call("weather", "forecast", city="London")
```

Providers/consumers may author equivalent declarations independently or optionally
reuse definitions. No shared application classes or API libraries are required.
Compatibility compares the complete normalized definition under an exact name
and version, excluding explanatory prose. The neutral runtime has no assistant
protocol catalogue. Register external factories in the `kayden.modules`
Python package entrypoint group. Bundled factories use that same mechanism:
their registrations are declared in `[project.entry-points."kayden.modules"]`
in `pyproject.toml`, without a hardcoded runtime catalogue. Reinstall the package
after changing entry-point metadata (`python -m pip install -e .` for development).

Frontends are ordinary modules. They declare requirements and subscriptions,
then run a platform event loop as an owned task. The same pattern works for a
terminal, desktop, or headless consumer:

```python
from kayden_runtime import (
    CompositionSubscription, DataSubscription, KaydenModule, Requirement, Task,
)
from kayden.protocols.conversation import Conversation

class Module(KaydenModule):
    communication_mode = "dynamic"
    requirements = {"conversation": Requirement(Conversation)}

    def subscriptions(self):
        return (
            DataSubscription("conversation", "updates", self.on_update),
            CompositionSubscription(lambda event: self._port.call("conversation", "connect")),
        )

    def tasks(self):
        return (Task(self.run, main_thread=True, stop=self.stop),)

    def run(self):
        self._port.call("conversation", "connect")
        try:
            self.run_platform_event_loop()
        finally:
            self._port.call("conversation", "disconnect")

    def send_message(self, text):
        self._port.call("conversation", "submit", message=text)

    def on_update(self, envelope):
        event = envelope["payload"]
        if event["type"] == "AssistantText":
            self.append_text(event["data"]["text"])

    def stop(self):
        self.stop_platform_event_loop()
```

A module may be one file, or a package whose `main.py` implements `Module` and
whose `__init__.py` exports it. Supporting filenames are unrestricted. All built-in
modules live directly under `src/kayden/modules/`; there are no intermediate
category folders. Configs use canonical names such as `kayden.chatgpt` and
`kayden.continuity`; old category-qualified aliases are not supported.

Modules can also expose optional controls without importing a frontend or
expanding their category interface. The module owns the state and handler;
frontends only render the descriptor and send its ID back through their local
widget session:

```python
from kayden_runtime import Contribution, OperationDefinition, offer
from kayden.protocols.conversation import Controls

def offers(self):
    return (offer(Controls, self),)

def contributions(self):
    return [Contribution(
        Controls, "controls", "input.example.mute",
        {"id": "input.example.mute", "label": "Mute microphone",
         "kind": "toggle", "value": self.muted, "enabled": True,
         "icon": None, "placement": "composer", "options": []},
        {"invoke": self.set_muted},
        policies={"invoke": OperationDefinition(
            "control.input.example.mute", "Mute microphone")},
    )]
```

The runtime prefixes local control IDs with their configured instance ID and
validates and routes them. The attachment refreshes authoritative descriptors
after invocation, and the runtime removes displaced modules' controls during a
hot swap. Built-in frontends can render `button` and
`toggle` controls without knowing which module supplied them. This is the first
typed contribution point; richer settings and panels can be added later without
expanding every frontend's command API for each new feature.

## Assistant Protocol Helpers

Bundled protocol specifications and passive payload types live in
`kayden/protocols/`, separate from executable `kayden/modules/`. Third-party
modules may publish their own protocols or independently declare equivalent
ones; the runtime has no catalogue of allowed protocols. Module authors use
the same runtime declarations for bundled and independently defined protocols.
The `kayden/support/` conversions are implementation code used by bundled
modules, not a separate public API.

The optional in-process `WidgetSession` is a local helper in
`kayden/support/widget_session.py`. Conversation presentation commands and
events live in `kayden/protocols/presentation.py`; commands used only inside
the widget attachment live in `kayden/support/widget_commands.py`. The
session is created by the frontend task, not the host. All module communication
uses ordinary ports, requirements, offers, contributions, and subscriptions.
Modules import no sibling executable module packages.

## Actions and Tools

An action module is a strategy for using tools. It owns the inner model/tool loop: make one model request, execute requested tools through the tool service, return their results to the model, and continue until the model produces a final response. The built-in `native_action` strategy uses the core's native function-calling protocol.

A tool module can offer `ToolProvider` and register each schema and execution
callback with the public `kayden.tools.tool()` builder. Optional
activity descriptions provide human-readable status text.
Memory and other modules can contribute tools
through the same mechanism. The ordinary tool-service module combines schemas,
rejects ambiguous tool names, and routes invocation through the host permission
broker. See the [module authoring guide](module-authoring.md) and the
[installable starters](../examples/modules/README.md) for examples.

Kayden's default conversation workflow owns the outer conversation flow and processes
turns on a worker so the frontend's event loop stays responsive. Frontends only
collect user actions and render events. Cores perform one model request at a time
and emit normalized events.
The neutral host, resolver and Python protocol API live under
`src/kayden_runtime/`, inside the `kayden` distribution.
`src/kayden/application/host.py` retains the default application's presentation adapter;
all bundled inter-module communication now uses validated Python data protocols.
The old central contracts and generic runtime re-export paths have been removed.
New modules use `kayden_runtime` and define their own vocabulary.
The replaceable
workflow lives under `src/kayden/modules/conversation/`, and the tool
service is `src/kayden/modules/tools_service/main.py`. The local llama.cpp core can use
the native strategy for text; native tool calling is not supported by that core.

## Checks

```bash
python -m pip install -e ".[dev]"
ruff check src
pytest
```

The suite makes no live model API requests.

## Roadmap

- [ ] Model warmup
- [x] Context overflow prevention
- [x] Interrupt mid-generation
- [ ] Vision module
- [x] Native tool-use strategy

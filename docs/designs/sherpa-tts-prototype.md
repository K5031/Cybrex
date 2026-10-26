# Sherpa-ONNX speech output

**Status: Implemented optional speech output; supersedes the legacy Python Kokoro backend.**

## Purpose and scope

Run Kokoro's voices through Sherpa-ONNX instead of the Python Kokoro /
Misaki / spaCy / PyTorch stack. This is an optional ordinary output module,
`kayden.sherpa_tts`, using the existing conversation-owned output protocol.
No runtime, frontend, protocol, permission or configuration-identity changes
are required. Following the working pronunciation fix and explicit user approval,
remove `kayden.kokoro`, its entry point and backend-only tests. Keep the model
bundle: Sherpa still uses Kokoro weights. Existing instance IDs remain valid;
legacy configurations must change their package to `kayden.sherpa_tts` and use
its documented options rather than assuming old backend options translate.

`voice-output` installs Sherpa and its pronunciation/model-setup dependencies;
`all` includes them too. Remove the temporary `voice-sherpa` extra. Nothing
uninstalls dependencies from existing environments or modifies memory,
credentials, prompts or cached models. Shared speech-formatting helpers remain.

Python 3.15 is the source-development and release-workflow default, recorded in
the root `.python-version`. Retain the >=3.10 minimum and 3.10–3.15 base CI coverage;
routine changes test the endpoints, with the complete matrix running weekly or
on manual dispatch. Tauri builds have their own path-filtered workflow.
Removing a backend does not require dropping otherwise working interpreters.
Optional native dependencies retain their own version/platform constraints.
Do not replace a working local virtual environment until the new interpreter
and selected dependencies are available and verified.

Use Sherpa-ONNX 2.x and its local `kokoro-multi-lang-v1_0` bundle initially:
`model.onnx`, `voices.bin` and `tokens.txt`. Speaker ID 3 is `af_heart` **in that bundle**, not a
universal voice identity. Explicit model directories remain read-only inputs.

### First-use model setup (implemented)

Selecting this optional module opts into a one-time default-model download when
no explicit `model_dir` / environment path is supplied. `download_model=false`
forbids it; `cache_dir` optionally overrides the module-owned XDG cache location.
The standalone probe asks on interactive first use; noninteractive downloads
require `--yes`. `--install-model` performs setup without generating a WAV, and
`--offline` forbids network access. No constructor reads frontend stdin.

`models.py` uses Hugging Face Hub's existing downloader/cache/locking and progress reporting,
not custom archive extraction. Pin the maintainer's model repository to a full
commit; verify published SHA-256 values for model/voice binaries and required
bundle files before atomically recording completion. Incomplete downloads must
not become usable caches; retry uses the downloader's existing partial files.
Completed caches are resolved/verified without network calls. Do not silently
repair corrupted completed caches or overwrite user-specified directories.

The pin is `csukuangfj/kokoro-multi-lang-v1_0` at
`f7b96bb6bef5c5da4d3aa4f4e0498fbbf62dc78b`. This revision has 54 voices;
existing IDs 0–52 (including `af_heart` at 3) are unchanged. Approximate repository
download size is 400 MB. Published binary checksums are recorded in module code.
Hub metadata/TLS and the pinned revision establish the source; the binary checks
are integrity checks, not an independent guarantee of model safety. Remote Python
code is never imported or executed. No package installation happens at runtime.

This is ordinary module-owned resource setup, not a runtime model catalogue,
new protocol, frontend installer, or Marketplace distribution subsystem. Setup
may delay explicit module activation; console download progress is available,
but a GUI-specific progress dialog is not introduced here.

## Implementation and ownership

### Skipped-word correction

Reproduced with the real cached model: "Suspiciously quiet. You’ve replaced the
whole ship, haven’t you?" caused native OOV warnings for `You’ve`, `replaced`
and `haven’t`. Callback PCM matched the returned waveform exactly: loss occurred
in dictionary tokenization, not the playback queue. Sherpa 2.0 ignores the old
`kokoro.data_dir` eSpeak setting, so the lexicon-only configuration has no general
fallback even for ordinary words absent from the dictionary.

Generate English IPA explicitly with lazy `phonemizer-fork` / `espeakng-loader`
dependencies and pass it in Sherpa's `GenerationConfig.phoneme_codepoints`.
Do not fall back silently to dictionary-only synthesis. Serialize the shared
eSpeak library's calls across module instances, retain punctuation/stress and
split long phoneme sequences within the model's context bound without dropping
chunks. Explicitly reject unsupported speech phonemes rather than quietly
omitting them. The model needs only its ONNX, voice table and token vocabulary;
the deprecated data directory and dictionary are not required by the new path.
These are module-internal changes; output protocols and playback ownership stay
unchanged. The optional phonemizer/eSpeak dependencies carry their own upstream
GPL licences; Kayden's Apache licence does not replace dependency licences.

Before legacy-backend removal, regression verification passed 445 tests on
Python 3.12 (one deferred-annotation skip) and 444 on Python 3.14 (two
optional-native skips), with 39 subtests each.
The Python 3.14 local run reuses the available pure-Python test dependencies;
the separate optional CI job installs interpreter-matching dependencies and
requires real Sherpa/phonemizer imports before running tests. Wheel/sdist checks
pass. The exact user sentence also produces a real listening WAV without OOV
warnings; no live audio-device or microphone test is implied.

- `sherpa_tts/main.py` offers the output protocol directly; `engine.py` owns local
  model validation/configuration and native synthesis. Optional imports remain
  lazy. The `voice-output` extra supplies its optional dependencies.
- Share Markdown-to-speech and sentence-end helpers through application support
  code, preserving formatting behavior without importing another output module.
- Buffer token text until sentence boundaries or `flush()`. One owned worker
  serializes native generation; its callback queues bounded float PCM chunks.
  PortAudio's output callback consumes those chunks without waiting for inference.
- Tag text and audio with a generation number. Interrupt clears queued/current
  audio and partial text; stale generation callbacks return zero to stop native
  synthesis. Do not play the final returned waveform a second time.
- Stop makes callbacks silent immediately. The synthesis worker closes its
  own stream after native work unwinds; never close a stream concurrently from
  the frontend. Cancellation is cooperative at native callback boundaries;
  already submitted device audio cannot be recalled.
- Bound pending sentences/audio chunks. Backpressure must check cancellation
  rather than trapping shutdown behind a full queue. No new worker/lifecycle
  framework or inheritance from another module implementation.

## Evaluation gate and trade-offs

A module-local command (`python -m kayden.modules.sherpa_tts --help`) writes a
new listening WAV and reports first-audio latency,
synthesis duration, audio duration and real-time factor without opening an audio
device. An optional timed cancellation probe reports return latency, not a claim
of instantaneous native interruption. Preserve offline tests using fake engine /
PortAudio callbacks, including interruption, full queues, stop-during-generation,
import independence and existing runtime-mediated output interoperability.

The `sherpa-tts` CI job requires wheels for Sherpa-ONNX, NumPy and the bundled
eSpeak loader on the default Python version (`.python-version`). Other
dependencies may build from source: a blanket wheel-only rule rejects PyYAML
on Python 3.15 before backend imports can run. No dependency versions or runtime
validation are loosened. The job checks real upstream configuration types
without weights or a device; source-build success still needs CI verification.
The base test matrix uses fake backends and skips that native configuration test
when Sherpa is not installed. This is deliberately not a listening benchmark.

Real acceptance includes loading actual weights and listening to
pronunciation/quality, plus exercising microphone interruptions. Python 3.15
wheels are published upstream, but that is not proof
of end-to-end Kayden support or performance on this machine. Missing network,
weights or an interpreter must be reported as unverified, not mocked success.
The original prototype checkpoint passed on Python 3.12 (419 tests, two skips)
and 3.14 (420 tests, one native-backend skip), both with 39 subtests, plus package
and installed-wheel checks. Sherpa has since been installed by the user, so its
real configuration API passes locally on Python 3.12. After automatic setup was
added, both local Python 3.12 and 3.14 suites passed 436 tests, one version/native
skip and 39 subtests. Tests include default download, pin/checksum checks, cache
reuse with no downloader import, explicit-path preservation, consent/refusal,
offline mode, interrupted-download retry and incomplete/corrupted cache rejection.
The real first-use command was also attempted: network DNS resolution failed
before model files were obtained, and no completion record was published.
After the user installed the default model, native synthesis reproduced the
skipped-word bug described above. With explicit phonemization the same sentence
and `UCL stands for University College London.` both generate nonempty audio
without OOV-skipping warnings. The tests used cached weights and no audio device;
subjective listening quality and live microphone interruption remain separate.
Fake-backend/downloader tests are not evidence of voice quality or native latency.

CPU is the default; acceleration, arbitrary TTS architectures, voice
discovery UIs and general model management are out of scope. ONNX conversion
and different phonemization can change pronunciation even with the same voice.
The user approved retiring the legacy backend after testing the pronunciation fix.
After removal, the full suite passes 435 tests on Python 3.12 (one skip) and
434 on Python 3.14 (two optional-native skips), with 38 subtests each. Wheel and
sdist inspection confirms the legacy module is absent and `voice-output`
installs Sherpa. Python 3.15 was not installed locally at that checkpoint.

After the user recreated the original `venv` with Python 3.15.1, all 436 tests
and 38 subtests pass without skips, dependency consistency checks pass, and the
isolated runtime wheel build and standalone proof succeed. Real Sherpa and
eSpeak initialization also succeed. An offline native probe with the cached
model generates the exact skipped-word regression sentence into a 24 kHz WAV
without OOV warnings (about 3.01 seconds of audio, 1.03 seconds synthesis).
This verifies local generation on Python 3.15; live playback and microphone
interruption remain separate checks.

References: [Kokoro bundle and voice IDs](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/kokoro.html),
[upstream callback/playback example](https://github.com/k2-fsa/sherpa-onnx/blob/master/python-api-examples/offline-tts-play.py),
[Python packages](https://pypi.org/project/sherpa-onnx/).

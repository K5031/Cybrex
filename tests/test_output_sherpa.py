import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
import wave
from unittest.mock import Mock, patch

import pytest

from kayden.modules.sherpa_tts import engine as backend, main as frontend
from kayden.modules.sherpa_tts.__main__ import main as probe_main, probe


def bundle(tmp_path):
    for name in ("model.onnx", "voices.bin", "tokens.txt", "lexicon-us-en.txt"):
        (tmp_path / name).touch()
    (tmp_path / "tokens.txt").write_text("h 1\nə 2\nl 3\no 4\n. 5\n  6\n", encoding="utf-8")
    (tmp_path / "espeak-ng-data").mkdir()
    return tmp_path


def engine_stub():
    return SimpleNamespace(sample_rate=24000, generate=Mock())


def output(engine=None):
    with patch.object(frontend, "Engine", return_value=engine or engine_stub()):
        return frontend.Module(model_dir="unused")


class AudioBlock:
    """Just the NumPy write operations used by the audio callback; no NumPy dependency."""
    def __init__(self, frames):
        self.samples = [None] * frames

    def fill(self, value):
        self.samples[:] = [value] * len(self.samples)

    def __setitem__(self, key, samples):
        span, channel = key
        assert channel == 0
        self.samples[span] = samples


def play(module, frames):
    block = AudioBlock(frames)
    module._play_audio(block, frames, None, None)
    return block.samples


def test_import_and_probe_help_do_not_load_native_or_old_backends():
    root = Path(__file__).resolve().parents[1]
    paths = [str(root / path) for path in ("packages/kayden/src", "packages/runtime/src")]
    code = f"import sys; sys.path[:0] = {paths!r}\n" + '''
import importlib.abc
from unittest.mock import patch
blocked = ("sherpa_onnx", "sounddevice", "numpy", "kokoro", "misaki", "spacy", "torch", "huggingface_hub", "phonemizer", "espeakng_loader", "kayden.modules.kokoro")
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == name or fullname.startswith(name + ".") for name in blocked):
            raise AssertionError(fullname)
sys.meta_path.insert(0, Guard())
from kayden.modules.sherpa_tts import Module
from kayden.modules.sherpa_tts.__main__ import main
with patch("sys.stdout"):
    try:
        main(["--help"])
    except SystemExit as error:
        assert error.code == 0
assert not any(name in sys.modules for name in blocked)
'''
    result = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_bundle_errors_happen_without_loading_native_backend(tmp_path):
    with patch.object(backend, "_load_sherpa") as load:
        with pytest.raises(ValueError, match="missing.*model.onnx.*never downloaded"):
            backend.Engine(tmp_path)
    load.assert_not_called()


@pytest.mark.parametrize("options", [
    {"speaker_id": -1}, {"speaker_id": True}, {"speed": 0},
    {"speed": float("nan")}, {"speed": float("inf")}, {"num_threads": 0},
])
def test_invalid_engine_options_reject_before_native_loading(options):
    with patch.object(backend, "_load_sherpa") as load:
        with pytest.raises(ValueError):
            backend.Engine("unused", **options)
    load.assert_not_called()


def fake_sherpa():
    config = Mock()
    config.validate.return_value = True
    tts = SimpleNamespace(sample_rate=22050, num_speakers=53, generate=Mock())
    return SimpleNamespace(
        OfflineTtsKokoroModelConfig=Mock(side_effect=lambda **kwargs: kwargs),
        OfflineTtsModelConfig=Mock(side_effect=lambda **kwargs: kwargs),
        OfflineTtsConfig=Mock(return_value=config), OfflineTts=Mock(return_value=tts),
        GenerationConfig=SimpleNamespace,
    )


def test_model_configuration_voice_and_callback_cancellation(tmp_path):
    native = fake_sherpa()
    with patch.object(backend, "_load_sherpa", return_value=native), patch.object(
        backend, "Phonemizer", return_value=lambda text: "həlo."
    ):
        engine = backend.Engine(bundle(tmp_path))
    assert engine.sample_rate == 22050
    assert engine.speaker_id == 3
    assert native.OfflineTtsModelConfig.call_args.kwargs["provider"] == "cpu"
    assert native.OfflineTtsConfig.call_args.kwargs["max_num_sentences"] == 1
    assert "data_dir" not in native.OfflineTtsKokoroModelConfig.call_args.kwargs
    assert "lexicon" not in native.OfflineTtsKokoroModelConfig.call_args.kwargs
    cancelled = threading.Event()
    received = []

    def generate(text, config, *, callback):
        assert (text, config.sid, config.speed) == ("Hello.", 3, 1.0)
        assert config.phoneme_codepoints == [[ord(char) for char in "həlo."]]
        assert callback([0.1], 0.5) == 1
        cancelled.set()
        assert callback([0.9], 1.0) == 0
        return SimpleNamespace(samples=[99])

    native.OfflineTts.return_value.generate.side_effect = generate
    engine.generate("Hello.", received.append, cancelled.is_set)
    assert received == [[0.1]]  # Neither cancelled samples nor the final waveform are duplicated.
    engine.generate("Cancelled.", received.append, cancelled.is_set)
    assert native.OfflineTts.return_value.generate.call_count == 1


def test_invalid_native_configuration_and_voice_fail(tmp_path):
    root = bundle(tmp_path)
    native = fake_sherpa()
    with patch.object(backend, "_load_sherpa", return_value=native), patch.object(
        backend, "Phonemizer", return_value=lambda text: "həlo."
    ):
        native.OfflineTtsConfig.return_value.validate.return_value = False
        with pytest.raises(ValueError, match="configuration"):
            backend.Engine(root)
        native.OfflineTtsConfig.return_value.validate.return_value = True
        with pytest.raises(ValueError, match="speaker_id"):
            backend.Engine(root, speaker_id=53)


def test_long_pronunciation_is_chunked_without_dropping_phonemes(tmp_path):
    native = fake_sherpa()
    phones = " ".join(["həlo"] * 300)
    with patch.object(backend, "_load_sherpa", return_value=native), patch.object(
        backend, "Phonemizer", return_value=lambda text: phones
    ):
        engine = backend.Engine(bundle(tmp_path))
    engine.generate("A long response.", lambda samples: None, lambda: False)
    config = native.OfflineTts.return_value.generate.call_args.args[1]
    assert len(config.phoneme_codepoints) > 1
    assert all(len(chunk) <= 500 for chunk in config.phoneme_codepoints)
    joined = "".join(chr(code) for chunk in config.phoneme_codepoints for code in chunk)
    assert joined.replace(" ", "") == phones.replace(" ", "")


def test_unknown_speech_phonemes_fail_instead_of_silently_skipping(tmp_path):
    native = fake_sherpa()
    with patch.object(backend, "_load_sherpa", return_value=native), patch.object(
        backend, "Phonemizer", return_value=lambda text: "həloɧ."
    ):
        engine = backend.Engine(bundle(tmp_path))
    with pytest.raises(RuntimeError, match="Unsupported speech phonemes"):
        engine.generate("Hello.", lambda samples: None, lambda: False)
    native.OfflineTts.return_value.generate.assert_not_called()


def test_cancellation_during_phonemization_does_not_start_synthesis(tmp_path):
    native = fake_sherpa()
    cancelled = threading.Event()

    def phonemize(text):
        cancelled.set()
        return "həlo."

    with patch.object(backend, "_load_sherpa", return_value=native), patch.object(
        backend, "Phonemizer", return_value=phonemize
    ):
        engine = backend.Engine(bundle(tmp_path))
    engine.generate("Hello.", lambda samples: None, cancelled.is_set)
    native.OfflineTts.return_value.generate.assert_not_called()


def test_text_buffer_markdown_flush_and_lazy_audio_start():
    module = output()
    module._ensure_started = Mock()
    module.send("**Hello")
    module._ensure_started.assert_not_called()
    module.send("!**")
    assert module._pending.get_nowait() == (0, "Hello!")
    module.send("- [`profile.name`](https://example.com)")
    module.flush()
    assert module._pending.get_nowait() == (0, "profile.name")
    module.send("***")
    module.flush()
    assert module._pending.empty()
    assert module._ensure_started.call_count == 2


def test_full_sentence_queue_reports_backlog_instead_of_blocking():
    module = output()
    module._ensure_started = Mock()
    for _ in range(module._pending.maxsize):
        module._pending.put((0, "Earlier."))
    with pytest.raises(RuntimeError, match="backlog is full"):
        module.send("One too many.")
    module.interrupt()
    module.send("New generation.")
    assert module._pending.get_nowait() == (1, "New generation.")


def test_audio_playback_keeps_partial_chunks_and_pads_silence():
    module = output()
    original = [0.1, 0.2, 0.3]
    module._queue_audio(0, original)
    original[0] = 99
    module._queue_audio(0, [0.4])
    assert play(module, 2) == [0.1, 0.2]
    assert play(module, 4) == [0.3, 0.4, 0, 0]


def test_interrupt_discards_current_pending_and_late_stale_audio():
    module = output()
    module._pending.put((0, "Old."))
    module._queue_audio(0, [0.1, 0.2])
    assert play(module, 1) == [0.1]
    module._text = "partial"
    module.interrupt()
    assert module._pending.empty() and module._pcm.empty() and module._text == ""
    module._pcm.put((0, [0.9]))  # A callback that raced with cancellation.
    module._queue_audio(1, [0.3])
    assert play(module, 3) == [0.3, 0, 0]


def test_full_audio_queue_backpressure_unblocks_on_stop():
    module = output()
    for _ in range(module._pcm.maxsize):
        module._pcm.put((0, [0.1]))
    entered = threading.Event()

    def put():
        entered.set()
        module._queue_audio(0, [0.2])

    worker = threading.Thread(target=put)
    worker.start()
    assert entered.wait(1)
    module.stop()
    worker.join(1)
    assert not worker.is_alive()
    assert play(module, 2) == [0, 0]
    with pytest.raises(RuntimeError, match="stopped"):
        module.send("new")


def test_stop_defers_stream_close_until_native_generation_unwinds():
    engine = engine_stub()
    entered, release = threading.Event(), threading.Event()
    seen_cancelled = []

    def generate(text, on_audio, cancelled):
        entered.set()
        assert release.wait(2)
        seen_cancelled.append(cancelled())
        on_audio([0.9])

    engine.generate.side_effect = generate
    module = output(engine)
    stream = Mock()
    module._stream = stream
    module._pending.put((0, "Hello."))
    module._thread = threading.Thread(target=module._worker)
    module._thread.start()
    try:
        assert entered.wait(1)
        module.stop()
        stream.close.assert_not_called()
        assert play(module, 2) == [0, 0]
    finally:
        release.set()
        module._thread.join(1)
    assert not module._thread.is_alive()
    assert seen_cancelled == [True]
    stream.stop.assert_called_once()
    stream.close.assert_called_once()


def test_audio_opens_lazily_uses_engine_sample_rate_and_closes_on_start_failure():
    module = output()
    stream = Mock()
    audio = SimpleNamespace(OutputStream=Mock(return_value=stream))
    with patch.object(frontend, "_load_audio", return_value=audio), patch.object(
        frontend, "ensure_audio_ready"
    ), patch.object(frontend, "resolve_output_device", return_value=7):
        stream.start.side_effect = RuntimeError("device unavailable")
        with pytest.raises(RuntimeError, match="device unavailable"):
            module.send("Hello.")
    assert audio.OutputStream.call_args.kwargs["samplerate"] == 24000
    assert audio.OutputStream.call_args.kwargs["device"] == 7
    stream.close.assert_called_once()
    assert module._thread is None and module._stream is None


def test_stream_close_still_runs_if_stop_raises():
    module = output()
    stream = Mock()
    stream.stop.side_effect = RuntimeError("already stopped")
    module._stream = stream
    module._close_stream()
    stream.close.assert_called_once()
    assert module._stream is None


def test_output_offer_works_through_runtime_without_special_routing():
    from kayden_runtime import KaydenModule, Requirement, Runtime
    from kayden.modules.conversation.protocols import Output

    class Consumer(KaydenModule):
        requirements = {"speech": Requirement(Output)}

    module = output()
    module._ensure_started = Mock()
    with Runtime({"speaker": module, "reader": Consumer()}) as runtime:
        port = runtime.communication.port("reader")
        port.call("speech", "send", token="Hi.")
        assert module._pending.get_nowait() == (0, "Hi.")
        port.call("speech", "interrupt")
        assert module._generation == 1


def test_probe_writes_wav_reports_metrics_and_never_overwrites(tmp_path):
    engine = engine_stub()
    engine.generate.side_effect = lambda text, on_audio, cancelled: on_audio([0, 0.5, -0.5, 1, -1])
    target = tmp_path / "sample.wav"
    result = probe(engine, "Hello.", target)
    with wave.open(str(target), "rb") as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()) == (1, 2, 24000, 5)
    assert result["first_audio_seconds"] >= 0
    assert result["audio_seconds"] == 5 / 24000
    assert result["real_time_factor"] >= 0
    assert result["cancelled"] is False
    with pytest.raises(FileExistsError):
        probe(engine, "Hello.", target)


def test_probe_cancellation_measures_cooperative_return(tmp_path):
    engine = engine_stub()

    def generate(text, on_audio, cancelled):
        while not cancelled():
            threading.Event().wait(0.001)

    engine.generate.side_effect = generate
    result = probe(engine, "Hello.", tmp_path / "cancel.wav", cancel_after=0.01)
    assert result["cancelled"] is True
    assert result["cancel_return_seconds"] >= 0
    assert result["audio_seconds"] == 0


def test_probe_cli_uses_shared_text_cleaning(tmp_path, capsys):
    engine = engine_stub()
    engine.generate.side_effect = lambda text, on_audio, cancelled: on_audio([0.1])
    with patch("kayden.modules.sherpa_tts.__main__.Engine", return_value=engine):
        probe_main(["--model-dir", "unused", "--output", str(tmp_path / "cli.wav"), "--text", "**Hello!**"])
    assert engine.generate.call_args.args[0] == "Hello!"
    assert json.loads(capsys.readouterr().out)["sample_rate"] == 24000


def test_upstream_sherpa_configuration_api_when_installed():
    sherpa = pytest.importorskip("sherpa_onnx")
    config = sherpa.OfflineTtsConfig(
        model=sherpa.OfflineTtsModelConfig(
            kokoro=sherpa.OfflineTtsKokoroModelConfig(
                model="model.onnx", voices="voices.bin", tokens="tokens.txt",
            ), provider="cpu", num_threads=2,
        ), max_num_sentences=1,
    )
    assert config.model.kokoro.tokens == "tokens.txt"
    assert config.max_num_sentences == 1
    generation = sherpa.GenerationConfig()
    generation.phoneme_codepoints = [[ord(char) for char in "həlo."]]
    assert generation.phoneme_codepoints == [[ord(char) for char in "həlo."]]

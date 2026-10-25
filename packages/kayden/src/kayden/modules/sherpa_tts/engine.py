"""Local Kokoro synthesis via Sherpa; no audio-device or application imports."""

import math
import os
import textwrap
import unicodedata

from .models import resolve_model, validate_bundle
from .phonemes import Phonemizer


def _load_sherpa():
    try:
        import sherpa_onnx
    except ModuleNotFoundError as error:
        if error.name != "sherpa_onnx":
            raise
        raise RuntimeError("Install the optional backend with pip install 'kayden[voice-output]'") from error
    return sherpa_onnx


class Engine:
    def __init__(self, model_dir=None, speaker_id=3, speed=1.0, num_threads=2, *,
                 download_model=True, cache_dir=None, confirm_download=None):
        if type(speaker_id) is not int or speaker_id < 0:
            raise ValueError("speaker_id must be a non-negative integer")
        if type(num_threads) is not int or num_threads < 1:
            raise ValueError("num_threads must be a positive integer")
        if type(speed) not in (int, float) or not math.isfinite(speed) or speed <= 0:
            raise ValueError("speed must be a finite positive number")
        explicit = model_dir or os.environ.get("KAYDEN_SHERPA_MODEL_DIR")
        # Check explicit paths before importing native libraries, and missing
        # backend dependencies before downloading a large default model.
        if explicit:
            validate_bundle(explicit)
        sherpa = _load_sherpa()
        self._phonemize = Phonemizer()
        self._sherpa = sherpa
        root = resolve_model(model_dir, download_model=download_model, cache_dir=cache_dir,
                             confirm_download=confirm_download)
        self._symbols = {line.rsplit(maxsplit=1)[0] if len(line.rsplit(maxsplit=1)) == 2 else " "
                         for line in (root / "tokens.txt").read_text(encoding="utf-8").splitlines()
                         if line.strip()}
        config = sherpa.OfflineTtsConfig(
            model=sherpa.OfflineTtsModelConfig(
                kokoro=sherpa.OfflineTtsKokoroModelConfig(
                    model=str(root / "model.onnx"), voices=str(root / "voices.bin"),
                    tokens=str(root / "tokens.txt"),
                ),
                provider="cpu", num_threads=num_threads,
            ),
            max_num_sentences=1,
        )
        if not config.validate():
            raise ValueError("Sherpa rejected the Kokoro model configuration")
        self._tts = sherpa.OfflineTts(config)
        if speaker_id >= self._tts.num_speakers:
            raise ValueError(f"speaker_id must be less than {self._tts.num_speakers} for this bundle")
        self.sample_rate = self._tts.sample_rate
        if type(self.sample_rate) is not int or self.sample_rate < 1:
            raise ValueError("Sherpa returned an invalid sample rate")
        self.speaker_id = speaker_id
        self.speed = float(speed)

    def generate(self, text, on_audio, cancelled):
        if cancelled():
            return
        phones = self._phonemize(text)
        if cancelled():
            return
        # Unsupported punctuation is presentation, not speech. Unsupported
        # phonemes, however, must not disappear silently inside native code.
        phones = "".join(char if char in self._symbols else " "
                         if char.isspace() or unicodedata.category(char).startswith("P")
                         else char for char in phones)
        unsupported = set(phones) - self._symbols - {" "}
        if unsupported:
            raise RuntimeError(f"Unsupported speech phonemes: {', '.join(sorted(unsupported))}; refusing to skip spoken content")
        # Kokoro style tables have 510 entries. Keep inputs below that bound,
        # allowing native PAD tokens, and preserve every chunk of long replies.
        chunks = textwrap.wrap(phones, width=500, break_long_words=True, break_on_hyphens=False)
        if not chunks:
            raise RuntimeError("Pronunciation generation returned no speech")
        config = self._sherpa.GenerationConfig()
        config.sid = self.speaker_id
        config.speed = self.speed
        config.phoneme_codepoints = [[ord(char) for char in chunk] for chunk in chunks]

        def callback(samples, progress):
            if cancelled():
                return 0
            on_audio(samples)
            return 0 if cancelled() else 1

        # Audio is consumed through the callback only. The returned full waveform
        # must not also be queued, or each sentence would be spoken twice.
        self._tts.generate(text, config, callback=callback)

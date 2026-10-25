"""English text-to-IPA for Sherpa 2; never use its word-dropping lexicon path."""

import threading


_ESPEAK_LOCK = threading.Lock()


class Phonemizer:
    def __init__(self):
        try:
            import espeakng_loader
            from phonemizer.backend import EspeakBackend
            from phonemizer.backend.espeak.wrapper import EspeakWrapper
        except ModuleNotFoundError as error:
            if error.name not in {"espeakng_loader", "phonemizer"}:
                raise
            raise RuntimeError("Install pronunciation support with pip install 'kayden[voice-output]'") from error
        # eSpeak has process-global state. A module swap or two independent
        # output instances must not reconfigure/use it concurrently.
        with _ESPEAK_LOCK:
            EspeakWrapper.set_library(espeakng_loader.get_library_path())
            EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
            self._backend = EspeakBackend(
                "en-us", preserve_punctuation=True, with_stress=True,
                language_switch="remove-flags", words_mismatch="ignore",
            )

    def __call__(self, text):
        with _ESPEAK_LOCK:
            result = self._backend.phonemize([text], strip=True)
        if len(result) != 1 or not result[0].strip():
            raise RuntimeError("Pronunciation generation returned no speech; refusing to omit the text")
        return result[0]

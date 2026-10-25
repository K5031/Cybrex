import sys
from types import ModuleType
from unittest.mock import Mock, patch

import pytest

from kayden.modules.sherpa_tts.phonemes import Phonemizer


def fake_dependencies(result):
    loader = ModuleType("espeakng_loader")
    loader.get_library_path = Mock(return_value="/fake/espeak.so")
    loader.get_data_path = Mock(return_value="/fake/espeak-data")
    backend = ModuleType("phonemizer.backend")
    backend.EspeakBackend = Mock()
    backend.EspeakBackend.return_value.phonemize.return_value = result
    wrapper = ModuleType("phonemizer.backend.espeak.wrapper")
    wrapper.EspeakWrapper = Mock()
    modules = {
        "espeakng_loader": loader,
        "phonemizer": ModuleType("phonemizer"),
        "phonemizer.backend": backend,
        "phonemizer.backend.espeak": ModuleType("phonemizer.backend.espeak"),
        "phonemizer.backend.espeak.wrapper": wrapper,
    }
    return modules, backend, wrapper


def test_phonemizer_preserves_full_input_and_configures_bundled_espeak():
    modules, backend, wrapper = fake_dependencies(["juːv ɹᵻplˈeɪst hˈævənt"])
    text = "Suspiciously quiet. You’ve replaced the whole ship, haven’t you?"
    with patch.dict(sys.modules, modules):
        phonemizer = Phonemizer()
        assert phonemizer(text) == "juːv ɹᵻplˈeɪst hˈævənt"
    wrapper.EspeakWrapper.set_library.assert_called_once_with("/fake/espeak.so")
    wrapper.EspeakWrapper.set_data_path.assert_called_once_with("/fake/espeak-data")
    backend.EspeakBackend.assert_called_once_with(
        "en-us", preserve_punctuation=True, with_stress=True,
        language_switch="remove-flags", words_mismatch="ignore",
    )
    backend.EspeakBackend.return_value.phonemize.assert_called_once_with([text], strip=True)


@pytest.mark.parametrize("result", [[], [""], ["   "], ["one", "two"]])
def test_empty_or_inconsistent_pronunciation_is_an_error(result):
    modules, backend, wrapper = fake_dependencies(result)
    with patch.dict(sys.modules, modules):
        phonemizer = Phonemizer()
        with pytest.raises(RuntimeError, match="no speech"):
            phonemizer("Words must not vanish.")


def test_real_phonemizer_handles_words_previously_skipped_when_installed():
    pytest.importorskip("espeakng_loader")
    pytest.importorskip("phonemizer", exc_type=ImportError)
    phonemizer = Phonemizer()
    for word in ("You’ve", "replaced", "haven’t", "UCL"):
        phones = phonemizer(word)
        assert phones.strip()
        assert any(char.isalpha() for char in phones)

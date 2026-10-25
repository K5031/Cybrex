"""Shared utilities stay optional and outside the module/runtime machinery."""
from pathlib import Path
import subprocess
import sys


def test_support_imports_do_not_load_voice_backends_or_application_modules():
    source = Path(__file__).resolve().parents[1] / "packages/kayden/src"
    code = f"import sys; sys.path.insert(0, {str(source)!r})\n" + '''
from pathlib import Path
import kayden.support
assert "kayden.support.audio" not in sys.modules
assert "kayden.support.logging" not in sys.modules
from kayden.support import audio, logging
assert callable(audio.audio_diagnostics)
assert callable(logging.get_logger)
for name in ("sounddevice", "pyaudio", "numpy", "torch", "whisper", "kokoro"):
    assert name not in sys.modules, name
assert not any(name.startswith("kayden.modules") for name in sys.modules)
root = Path(kayden.support.__file__).parent.parent
assert not (root / "audio.py").exists()
assert not (root / "klogger.py").exists()
'''
    result = subprocess.run([sys.executable, "-I", "-S", "-c", code],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

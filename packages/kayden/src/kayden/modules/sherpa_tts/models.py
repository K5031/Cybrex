"""Module-owned, pinned model setup. No runtime or frontend dependencies."""

import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading

from kayden.support.logging import get_logger


REPOSITORY = "csukuangfj/kokoro-multi-lang-v1_0"
REVISION = "f7b96bb6bef5c5da4d3aa4f4e0498fbbf62dc78b"
# Published LFS SHA-256 values at the pinned maintainer revision:
# https://huggingface.co/csukuangfj/kokoro-multi-lang-v1_0/commit/f7b96bb6bef5c5da4d3aa4f4e0498fbbf62dc78b
_HASHES = {
    "model.onnx": "b40f62b166ac8164b0627ef48a0b358eda0985e272fb03ef5252e7206305da11",
    "voices.bin": "1c5a5b983d3d50d8586d437a51f3faa2da7919ce76a013c081e65671a3447c29",
}
_LOCK = threading.Lock()


def validate_bundle(path):
    root = Path(path).expanduser().resolve()
    required = ("model.onnx", "voices.bin", "tokens.txt")
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        raise ValueError(f"Incomplete Sherpa Kokoro bundle at {root}: missing {', '.join(missing)}; explicit model paths are never downloaded or overwritten")
    return root


def _verify(root):
    validate_bundle(root)
    for name, expected in _HASHES.items():
        digest = hashlib.sha256()
        with (root / name).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError(f"SHA-256 verification failed for {name}; cache was not changed. Use a fresh cache_dir or supply a trusted model_dir")


def _load_downloader():
    try:
        from huggingface_hub import snapshot_download
    except ModuleNotFoundError as error:
        if error.name != "huggingface_hub":
            raise
        raise RuntimeError("Install model setup with pip install 'kayden[voice-output]'") from error
    return snapshot_download


def _cache_root(cache_dir):
    if cache_dir is not None:
        return Path(cache_dir).expanduser().resolve()
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return (base.expanduser() / "kayden" / "sherpa_tts").resolve()


def resolve_model(model_dir=None, *, download_model=True, cache_dir=None, confirm_download=None):
    """Explicit paths stay local; module activation opts into a default download.

    A CLI may provide a consent callback. Frontend activation never reads stdin.
    Completed installs are verified without importing/calling the Hub client.
    """
    if type(download_model) is not bool:
        raise ValueError("download_model must be a boolean")
    explicit = model_dir or os.environ.get("KAYDEN_SHERPA_MODEL_DIR")
    if explicit:
        return validate_bundle(explicit)
    cache = _cache_root(cache_dir)
    ready = cache / f"ready-{REVISION}.json"
    log = get_logger("Sherpa TTS setup")
    with _LOCK:
        if ready.is_file():
            try:
                record = json.loads(ready.read_text())
                if record["revision"] != REVISION:
                    raise ValueError("revision mismatch")
                root = (cache / record["snapshot"]).resolve()
                root.relative_to(cache)
            except (OSError, ValueError, TypeError, KeyError) as error:
                raise RuntimeError(f"Invalid model cache record at {ready}; use a fresh cache_dir or explicit model_dir") from error
            log.info("Verifying cached voice model")
            _verify(root)
            return root

        offline = os.environ.get("HF_HUB_OFFLINE", "").strip().lower() in {"1", "true", "yes", "on"}
        if not download_model or offline:
            raise RuntimeError("Default voice model is not cached and downloads are disabled. Run python -m kayden.modules.sherpa_tts --install-model --yes while online, or supply model_dir")
        if confirm_download is not None and not confirm_download():
            raise RuntimeError("Voice model download declined; supply model_dir or run --install-model --yes when ready")

        download = _load_downloader()
        log.info("Downloading Kokoro voice model once (~400 MB); progress follows. Cache: %s", cache)
        cache.mkdir(parents=True, exist_ok=True)
        try:
            # The Hub owns resumable temporary files, per-file locks and progress.
            # A public model download must not send the user's saved HF token.
            root = Path(download(repo_id=REPOSITORY, revision=REVISION,
                                 cache_dir=cache / "hub", token=False)).resolve()
        except Exception as error:
            raise RuntimeError("Voice model download failed. Check network access and retry; partial downloads are retained for resume. An explicit model_dir also works offline") from error
        relative = root.relative_to(cache)
        log.info("Verifying downloaded voice model")
        _verify(root)
        # No completion record exists until download and verification both finish.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache,
                                             prefix=".ready-", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({"revision": REVISION, "snapshot": str(relative)}, stream)
            temporary.replace(ready)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        log.info("Voice model is ready; future starts use the offline cache")
        return root

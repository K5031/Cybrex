import hashlib
import json
from unittest.mock import Mock, patch

import pytest

from kayden.modules.sherpa_tts import models
from kayden.modules.sherpa_tts.__main__ import main


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.delenv("KAYDEN_SHERPA_MODEL_DIR", raising=False)
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)


@pytest.fixture
def install(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    root = cache / "hub" / "snapshots" / models.REVISION
    binary = b"small fake model for offline tests"
    monkeypatch.setattr(models, "_HASHES", {
        name: hashlib.sha256(binary).hexdigest() for name in ("model.onnx", "voices.bin")
    })

    def download(**kwargs):
        assert kwargs == {"repo_id": models.REPOSITORY, "revision": models.REVISION,
                          "cache_dir": cache / "hub", "token": False}
        root.mkdir(parents=True, exist_ok=True)
        for name in ("model.onnx", "voices.bin", "tokens.txt", "lexicon-us-en.txt", "LICENSE"):
            (root / name).write_bytes(binary)
        data = root / "espeak-ng-data"
        data.mkdir(exist_ok=True)
        for name in ("phondata", "phonindex", "phontab"):
            (data / name).write_bytes(binary)
        return str(root)

    downloader = Mock(side_effect=download)
    with patch.object(models, "_load_downloader", return_value=downloader) as loader:
        yield cache, root, downloader, loader


def test_first_use_downloads_pinned_public_snapshot_and_cached_use_is_offline(install):
    cache, root, downloader, loader = install
    consent = Mock(return_value=True)
    assert models.resolve_model(cache_dir=cache, confirm_download=consent) == root
    consent.assert_called_once()
    downloader.assert_called_once()
    record = cache / f"ready-{models.REVISION}.json"
    assert json.loads(record.read_text()) == {"revision": models.REVISION,
                                             "snapshot": str(root.relative_to(cache))}
    loader.reset_mock()
    assert models.resolve_model(cache_dir=cache, download_model=False,
                                confirm_download=Mock(side_effect=AssertionError)) == root
    loader.assert_not_called()
    assert len(models.REVISION) == 40


def test_noninteractive_module_activation_does_not_read_stdin(install, monkeypatch):
    cache, root, downloader, loader = install
    monkeypatch.setattr("builtins.input", Mock(side_effect=AssertionError("stdin is frontend-owned")))
    assert models.resolve_model(cache_dir=cache) == root


@pytest.mark.parametrize("option", ["explicit", "environment"])
def test_manual_paths_never_download_or_write_cache(install, monkeypatch, tmp_path, option):
    cache, root, downloader, loader = install
    explicit = tmp_path / "manual"
    explicit.mkdir()
    for name in ("model.onnx", "voices.bin", "tokens.txt", "lexicon-us-en.txt"):
        (explicit / name).touch()
    (explicit / "espeak-ng-data").mkdir()
    if option == "environment":
        monkeypatch.setenv("KAYDEN_SHERPA_MODEL_DIR", str(explicit))
        argument = None
    else:
        argument = explicit
    assert models.resolve_model(argument, cache_dir=cache) == explicit
    assert not cache.exists()
    loader.assert_not_called()


@pytest.mark.parametrize("mode", ["flag", "environment"])
def test_offline_missing_cache_does_not_import_downloader_or_create_files(install, monkeypatch, mode):
    cache, root, downloader, loader = install
    if mode == "environment":
        monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    with pytest.raises(RuntimeError, match="downloads are disabled"):
        models.resolve_model(cache_dir=cache, download_model=(mode != "flag"))
    loader.assert_not_called()
    assert not cache.exists()


def test_declined_download_has_no_filesystem_or_network_effects(install):
    cache, root, downloader, loader = install
    with pytest.raises(RuntimeError, match="declined"):
        models.resolve_model(cache_dir=cache, confirm_download=lambda: False)
    loader.assert_not_called()
    assert not cache.exists()


def test_network_failure_leaves_no_completion_record_and_retry_reuses_cache(install):
    cache, root, downloader, loader = install
    original = downloader.side_effect
    downloader.side_effect = OSError("network unavailable")
    with pytest.raises(RuntimeError, match="retry.*partial downloads"):
        models.resolve_model(cache_dir=cache)
    assert not list(cache.glob("ready-*.json"))
    downloader.side_effect = original
    assert models.resolve_model(cache_dir=cache) == root


@pytest.mark.parametrize("broken", ["model.onnx", "voices.bin", "tokens.txt"])
def test_bad_download_is_not_published_as_ready(install, broken):
    cache, root, downloader, loader = install
    original = downloader.side_effect

    def broken_download(**kwargs):
        result = original(**kwargs)
        if broken == "tokens.txt":
            (root / broken).unlink()
        else:
            (root / broken).write_bytes(b"corrupt")
        return result

    downloader.side_effect = broken_download
    with pytest.raises(ValueError, match="verification failed|missing tokens"):
        models.resolve_model(cache_dir=cache)
    assert not list(cache.glob("ready-*.json"))


def test_corrupted_completed_cache_fails_without_redownload_or_overwrite(install):
    cache, root, downloader, loader = install
    models.resolve_model(cache_dir=cache)
    (root / "model.onnx").write_bytes(b"corrupt")
    loader.reset_mock()
    with pytest.raises(ValueError, match="SHA-256"):
        models.resolve_model(cache_dir=cache)
    loader.assert_not_called()
    assert (root / "model.onnx").read_bytes() == b"corrupt"


def test_cache_record_cannot_point_outside_owned_cache(install, tmp_path):
    cache, root, downloader, loader = install
    cache.mkdir()
    (cache / f"ready-{models.REVISION}.json").write_text(json.dumps({
        "revision": models.REVISION, "snapshot": "../../unrelated",
    }))
    with pytest.raises(RuntimeError, match="Invalid model cache record"):
        models.resolve_model(cache_dir=cache)
    loader.assert_not_called()


def test_install_command_prompts_interactively_and_caches_without_wav(install, capsys):
    cache, root, downloader, loader = install
    with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="yes") as prompt:
        main(["--install-model", "--cache-dir", str(cache)])
    prompt.assert_called_once()
    assert str(root) in capsys.readouterr().out
    assert not list(cache.rglob("*.wav"))


def test_unattended_install_requires_yes_and_offline_install_can_reuse_cache(install):
    cache, root, downloader, loader = install
    with patch("sys.stdin.isatty", return_value=False):
        with pytest.raises(SystemExit) as error:
            main(["--install-model", "--cache-dir", str(cache)])
        assert error.value.code == 2
        loader.assert_not_called()
        main(["--install-model", "--yes", "--cache-dir", str(cache)])
        loader.reset_mock()
        main(["--install-model", "--offline", "--cache-dir", str(cache)])
        loader.assert_not_called()


def test_model_cache_respects_xdg_location(install, monkeypatch):
    cache, root, downloader, loader = install
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    assert models._cache_root(None) == cache / "kayden" / "sherpa_tts"

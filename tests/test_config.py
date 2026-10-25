import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class ConfigTests(unittest.TestCase):
    def test_console_command_is_named_kayden(self):
        project_file = Path(__file__).resolve().parents[1] / "packages/kayden/pyproject.toml"
        project_text = project_file.read_text()

        self.assertIn('name = "kayden"', project_text)
        self.assertIn('kayden = "kayden.cli:main"', project_text)
        self.assertNotIn("py-modules", project_text)

    def test_import_has_no_filesystem_side_effect_and_load_creates_defaults(self):
        source_dir = str(Path(__file__).resolve().parents[1] / "packages/kayden/src")
        with tempfile.TemporaryDirectory() as home:
            code = """
from pathlib import Path
from kayden import config

config_dir = Path.home() / '.config' / 'kayden'
assert not config_dir.exists()
values = config.load_config()
assert 'controller' not in values
entries = [config.normalize_module_entry(entry) for entry in values['modules']]
packages = {config.module_instance_id(entry): entry['package'] for entry in entries}
assert packages['kayden.tui'] == 'kayden.tui'
assert packages['kayden.conversation'] == 'kayden.conversation'
assert packages['kayden.continuity'] == 'kayden.continuity'
assert packages['kayden.native_action'] == 'kayden.native_action'
assert packages['kayden.tools_service'] == 'kayden.tools_service'
assert 'kayden.dictation' not in packages
assert 'kayden.sherpa_tts' not in packages
assert all('id' not in entry for entry in entries)
assert values['assistant']['name'] == 'Kayden'
assert (config_dir / 'config.toml').is_file()
assert (config_dir / 'system_prompt.txt').is_file()
assert config.load_system_prompt().startswith('You are Kayden')
"""
            env = os.environ.copy()
            env["HOME"] = home
            env.pop("XDG_CONFIG_HOME", None)
            env["PYTHONPATH"] = source_dir
            result = subprocess.run(
                [sys.executable, "-c", code],
                cwd="/tmp",
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_loading_does_not_silently_normalize_or_rewrite_existing_config(self):
        from kayden import config
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            original = '# custom note\nfrontend = "qt"\ncore = "chatgpt"\n'
            path.write_text(original)
            with patch.object(config, "CONFIG_DIR", directory), patch.object(config, "CONFIG_PATH", str(path)), \
                 patch.object(config, "SYSTEM_PROMPT_PATH", str(Path(directory) / "prompt.txt")):
                values = config.load_config()
            self.assertEqual(values, {"frontend": "qt", "core": "chatgpt"})
            self.assertEqual(path.read_text(), original)

    def test_existing_instance_config_and_system_prompt_are_preserved(self):
        from kayden import config
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path, prompt = Path(directory) / "config.toml", Path(directory) / "prompt.txt"
            original = '# keep note\nmodules = []\n[assistant]\nname = "Ahri"\n'
            path.write_text(original)
            prompt.write_text("custom system prompt")
            with patch.object(config, "CONFIG_DIR", directory), patch.object(config, "CONFIG_PATH", str(path)), \
                 patch.object(config, "SYSTEM_PROMPT_PATH", str(prompt)):
                self.assertEqual(config.load_config()["assistant"]["name"], "Ahri")
                self.assertEqual(config.load_system_prompt(), "custom system prompt")
            self.assertEqual(path.read_text(), original)

    def test_source_checkout_keeps_models_at_repository_root(self):
        from kayden import config
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(Path(config.PROJECT_ROOT), root)
        self.assertEqual(Path(config.resolve_model_path("example.gguf")), root / "models/example.gguf")


if __name__ == "__main__":
    unittest.main()

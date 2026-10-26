import ast
from pathlib import Path
import unittest

from importlib.metadata import distribution
from kayden.config import tomllib

MODULES = Path(__file__).resolve().parents[1] / "src/kayden/modules"
DECLARED_MODULES = tomllib.loads((MODULES.parents[2] / "pyproject.toml").read_text())["project"]["entry-points"]["kayden.modules"]


class ModuleLayoutTests(unittest.TestCase):
    def test_removed_architecture_has_no_parallel_runtime_exports(self):
        runtime = MODULES.parent / "runtime"
        for name in ("__init__.py", "registry.py", "communication.py", "tools.py", "application.py", "host.py", "configuration.py", "catalog.py"):
            self.assertFalse((runtime / name).exists(), name)
        self.assertFalse((MODULES / "conversation/bindings.py").exists())

    def test_bundled_modules_are_registered_in_installed_distribution_metadata(self):
        installed = {entry.name: entry.value for entry in distribution("kayden").entry_points
                     if entry.group == "kayden.modules"}
        self.assertEqual(installed, DECLARED_MODULES)

    def test_multifile_modules_have_an_explicit_main_entrypoint(self):
        module_directories = sorted(
            path
            for path in MODULES.iterdir()
            if path.is_dir()
            and not path.name.startswith("__")
            and (path / "__init__.py").is_file()
        )

        self.assertTrue(module_directories)
        for module in module_directories:
            with self.subTest(module=module.relative_to(MODULES)):
                main = module / "main.py"
                self.assertTrue(main.is_file(), f"{module} has no main.py")
                classes = {
                    node.name
                    for node in ast.parse(main.read_text()).body
                    if isinstance(node, ast.ClassDef)
                }
                self.assertIn("Module", classes)

                package = (module / "__init__.py").read_text()
                self.assertIn("from .main import Module", package)
                self.assertIn('"Module"', package)

    def test_every_top_level_entry_is_a_module_not_a_category(self):
        expected = {package.removeprefix("kayden.") for package in DECLARED_MODULES}
        actual = {
            path.stem if path.is_file() else path.name
            for path in MODULES.iterdir()
            if not path.name.startswith("__") and not path.name.endswith(".module.toml")
        }
        self.assertEqual(actual, expected)
        self.assertEqual({path.name.removesuffix(".module.toml")
                          for path in MODULES.glob("*.module.toml")},
                         {name for name in expected if (MODULES / f"{name}.py").is_file()})
        for name in expected:
            with self.subTest(module=name):
                self.assertEqual(DECLARED_MODULES[f"kayden.{name}"], f"kayden.modules.{name}:Module")
                source = MODULES / f"{name}.py"
                if source.is_file():
                    classes = {
                        node.name for node in ast.parse(source.read_text()).body
                        if isinstance(node, ast.ClassDef)
                    }
                    self.assertIn("Module", classes)


if __name__ == "__main__":
    unittest.main()

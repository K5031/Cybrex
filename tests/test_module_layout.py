import ast
from pathlib import Path
import unittest

from kayden.runtime.catalog import BUILTINS

MODULES = Path(__file__).resolve().parents[1] / "src/kayden/modules"


class ModuleLayoutTests(unittest.TestCase):
    def test_removed_architecture_has_no_parallel_runtime_exports(self):
        runtime = MODULES.parent / "runtime"
        for name in ("registry.py", "communication.py", "tools.py", "application.py"):
            self.assertFalse((runtime / name).exists(), name)
        self.assertFalse((MODULES / "conversation/bindings.py").exists())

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
        expected = {package.removeprefix("kayden.") for package in BUILTINS}
        actual = {
            path.stem if path.is_file() else path.name
            for path in MODULES.iterdir()
            if not path.name.startswith("__")
        }
        self.assertEqual(actual, expected)
        for name in expected:
            with self.subTest(module=name):
                self.assertEqual(BUILTINS[f"kayden.{name}"], f"kayden.modules.{name}:Module")
                source = MODULES / f"{name}.py"
                if source.is_file():
                    classes = {
                        node.name for node in ast.parse(source.read_text()).body
                        if isinstance(node, ast.ClassDef)
                    }
                    self.assertIn("Module", classes)


if __name__ == "__main__":
    unittest.main()

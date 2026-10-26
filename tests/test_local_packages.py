from configparser import ConfigParser
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import venv
from zipfile import ZipFile

import pytest

from kayden.application.manifests import manifest_toml
from kayden.modules.local_packages.main import Module
from kayden.protocols.packages import LocalPackages
from kayden_runtime import (ApplicationError, KaydenModule, PermissionDenied, Requirement, Runtime,
                            describe_module)


def wheel(directory, name="library_fixture", *, requires=(), entry_names=("fixture.weather",), source=None):
    path = directory / f"{name}-1.0-py3-none-any.whl"
    dist = f"{name}-1.0.dist-info"
    with ZipFile(path, "w") as archive:
        archive.writestr(f"{dist}/METADATA", "Metadata-Version: 2.1\nName: " + name + "\nVersion: 1.0\n" +
                         "".join(f"Requires-Dist: {item}\n" for item in requires))
        archive.writestr(f"{dist}/WHEEL", "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        archive.writestr(f"{dist}/entry_points.txt", "[kayden.modules]\n" +
                         "".join(f"{entry} = {name}_{index}:Module\n" for index, entry in enumerate(entry_names)))
        for index, entry in enumerate(entry_names):
            archive.writestr(f"{name}_{index}/__init__.py", source or "raise RuntimeError('candidate code executed')\n")
            archive.writestr(f"{name}_{index}/module.toml", manifest_toml(describe_module(entry, KaydenModule())))
        archive.writestr(f"{dist}/RECORD", "".join(f"{item},,\n" for item in archive.namelist()) + f"{dist}/RECORD,,\n")
    return path


class Client(KaydenModule):
    requirements = {"packages": Requirement(LocalPackages)}


def test_inspection_is_passive_and_rejects_dependencies_and_changed_approval(tmp_path, monkeypatch):
    module = Module()
    monkeypatch.setattr(module, "_environment", lambda: None)
    path = wheel(tmp_path)
    info = module.inspect(paths=[str(path)])
    assert info["wheels"][0]["modules"] == ["fixture.weather"]
    assert info["fingerprints"] == [hashlib.sha256(path.read_bytes()).hexdigest()]
    monkeypatch.setattr(module, "_run_pip", lambda args: pytest.fail("installer must not run"))
    with pytest.raises(ApplicationError) as error:
        module.install(paths=[str(path)], fingerprints=["wrong"])
    assert "content changed" in error.value.payload
    path = wheel(tmp_path, requires=["missing-local-dependency>=100"])
    with pytest.raises(ApplicationError) as error:
        module.inspect(paths=[str(path)])
    assert "missing compatible dependency" in error.value.payload
    path = wheel(tmp_path, requires=["something @ https://example.invalid/wheel"])
    with pytest.raises(ApplicationError) as error:
        module.inspect(paths=[str(path)])

    assert "direct URL" in error.value.payload

def test_install_denied_at_execution_boundary(tmp_path, monkeypatch):
    module = Module()
    monkeypatch.setattr(module, "_environment", lambda: None)
    monkeypatch.setattr(module, "_run_pip", lambda args: pytest.fail("denied installation executed"))
    path = wheel(tmp_path)
    with Runtime({"manager": module, "client": Client()},
                 settings={"permissions": {"packages.install": "deny"}}) as host:
        port = host.communication.port("client")
        info = port.call("packages", "inspect", paths=[str(path)])
        with pytest.raises(PermissionDenied):
            port.call("packages", "install", paths=[str(path)], fingerprints=info["fingerprints"])


def test_unsafe_zip_paths_rejected(tmp_path, monkeypatch):
    module = Module()
    monkeypatch.setattr(module, "_environment", lambda: None)
    path = wheel(tmp_path)
    with ZipFile(path, "a") as archive:
        archive.writestr("../escape", "bad")
    with pytest.raises(ApplicationError) as error:
        module.inspect(paths=[str(path)])

    assert "unsafe wheel paths" in error.value.payload

def test_real_install_and_uninstall_in_disposable_environment(tmp_path):
    # Share installed test dependencies read-only; pip still targets this separate
    # virtual environment. Never run the installer against the developer's venv.
    environment = tmp_path / "environment"
    venv.EnvBuilder(with_pip=True, system_site_packages=True).create(environment)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    candidate = wheel(tmp_path, entry_names=("fixture.first", "fixture.second"))
    dependent = wheel(tmp_path, name="dependent_fixture", requires=("library-fixture==1.0",), entry_names=("fixture.dependent",))
    script = r'''
import sys
from importlib import metadata
from types import SimpleNamespace
from pathlib import Path
from kayden.modules.local_packages.main import Module
from kayden_runtime import ApplicationError, Runtime, KaydenModule, Requirement
from kayden.protocols.packages import LocalPackages
from kayden.application.configuration import CompositionManager
class Caller(KaydenModule):
    requirements = {"packages": Requirement(LocalPackages)}
requests = []
def approve(request):
    requests.append(request)
    return True
module = Module()
module._port = SimpleNamespace(host=lambda *args, **kwargs: {"instances": []})
info = module.inspect(paths=sys.argv[1:])
assert info["wheels"][0]["modules"] == ["fixture.first", "fixture.second"]
with Runtime({"packages": module, "client": Caller()}, manager=CompositionManager({}), ask=approve) as runtime:
    result = runtime.communication.port("client").call("packages", "install", paths=sys.argv[1:], fingerprints=info["fingerprints"])
assert requests[0].operation.id == "packages.install"
assert requests[0].arguments["kwargs"]["fingerprints"] == info["fingerprints"]
assert "fixture.first" in requests[0].operation.preview.content
assert result["restart_required"]
distribution = metadata.distribution("library_fixture")
assert str(distribution.locate_file("library_fixture_0")).startswith(sys.prefix)
assert "library_fixture_0" not in sys.modules
try:
    module.inspect(paths=[sys.argv[1]])
    raise AssertionError("reinstallation accepted")
except ApplicationError as error:
    assert "already installed" in error.payload
module._port = SimpleNamespace(host=lambda *args, **kwargs: {"instances": [{"id": "user", "package": "fixture.second"}]})
try:
    module.uninstall(distribution="library_fixture", version="1.0")
    raise AssertionError("configured package uninstalled")
except ApplicationError as error:
    assert "configured instances" in error.payload
module._port = SimpleNamespace(host=lambda *args, **kwargs: {"instances": []})
try:
    module.uninstall(distribution="library_fixture", version="1.0")
    raise AssertionError("dependency protection bypassed")
except ApplicationError as error:
    assert "depends on" in error.payload
module.uninstall(distribution="dependent_fixture", version="1.0")
sys.modules["library_fixture_0"] = SimpleNamespace(__file__=str(distribution.locate_file("library_fixture_0/__init__.py")))
try:
    module.uninstall(distribution="library_fixture", version="1.0")
    raise AssertionError("loaded package uninstalled")
except ApplicationError as error:
    assert "code is loaded" in error.payload
del sys.modules["library_fixture_0"]
with Runtime({"packages": module, "client": Caller()}, manager=CompositionManager({}), ask=approve) as runtime:
    runtime.communication.port("client").call("packages", "uninstall", distribution="library_fixture", version="1.0")
assert requests[-1].operation.id == "packages.uninstall"
assert "fixture.second" in requests[-1].operation.preview.content
try:
    metadata.distribution("library_fixture")
    raise AssertionError("distribution not removed")
except metadata.PackageNotFoundError:
    pass
print("isolated offline install/uninstall passed")
'''
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(Path(__file__).resolve().parents[1] / "src"),
                                                      *[str(path) for path in sys.path if "site-packages" in str(path)]])}
    result = subprocess.run([str(python), "-c", script, str(candidate), str(dependent)], env=env,
                            capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "isolated offline install/uninstall passed" in result.stdout


def test_package_request_fails_fast_during_composition_edit(tmp_path, monkeypatch):
    from kayden.support.package_environment import package_changes
    module = Module()
    path = wheel(tmp_path)
    with package_changes():
        with pytest.raises(ApplicationError) as error:
            module.install(paths=[str(path)], fingerprints=[])
    assert "change is in progress" in error.value.payload


def test_uninstall_protects_bundled_distribution(monkeypatch):
    module = Module()
    monkeypatch.setattr(module, "_environment", lambda: None)
    from importlib.metadata import version
    with pytest.raises(ApplicationError) as error:
        module.uninstall(distribution="kayden", version=version("kayden"))
    assert "application" in error.value.payload

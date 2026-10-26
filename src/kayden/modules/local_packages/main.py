"""Offline wheel installation. All execution remains outside the neutral runtime."""
from configparser import ConfigParser
from email.parser import BytesParser
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.tags import sys_tags
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version
from kayden_runtime import (ApplicationError, KaydenModule, Offer, OperationDefinition,
                            OperationPreview, normalize_module_manifest)
from kayden.protocols.packages import LocalPackages

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from kayden.support.package_environment import package_changes


class Module(KaydenModule):
    host_services = frozenset({"catalog"})

    def offers(self):
        def install_policy(_args, kwargs):
            info = self.inspect(paths=kwargs["paths"])
            if info["fingerprints"] != kwargs["fingerprints"]:
                raise ValueError("selected wheel changed; inspect it again")
            return OperationDefinition(
                "packages.install", "Install local Python packages", frozenset({"environment.write"}), "ask",
                OperationPreview("text", json.dumps(info, indent=2), "Local packages to install"))

        def uninstall_policy(_args, kwargs):
            distribution = self._removable(kwargs["distribution"], kwargs["version"])
            names = [entry.name for entry in distribution.entry_points if entry.group == "kayden.modules"]
            return OperationDefinition(
                "packages.uninstall", "Uninstall a local distribution", frozenset({"environment.delete"}), "ask",
                OperationPreview("text", f"Remove {distribution.metadata['Name']} {distribution.version}\n"
                                 f"Modules: {', '.join(names)}\nUser data is retained.", "Uninstall package"))
        return (Offer(LocalPackages, {"inspect": self.inspect, "install": self.install,
                                      "uninstall": self.uninstall},
                      policies={"install": install_policy, "uninstall": uninstall_policy}),)

    def _environment(self):
        if sys.prefix == sys.base_prefix or not os.access(sys.prefix, os.W_OK):
            raise ValueError("package management requires a writable virtual environment")

    def _wheel(self, filename):
        path = Path(filename).expanduser().resolve(strict=True)
        if path.suffix != ".whl" or not path.is_file():
            raise ValueError("select a Python .whl file")
        name, version, _build, tags = parse_wheel_filename(path.name)
        if not tags.intersection(sys_tags()):
            raise ValueError(f"{path.name}: incompatible Python/platform wheel")
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 100000 or any(
                PurePosixPath(item.filename).is_absolute() or ".." in PurePosixPath(item.filename).parts
                or "\\" in item.filename for item in entries
            ):
                raise ValueError("unsafe wheel paths")
            metadata_files = [item.filename for item in entries if item.filename.endswith(".dist-info/METADATA")]
            if len(metadata_files) != 1:
                raise ValueError("wheel must contain exactly one distribution")
            def read(name):
                if archive.getinfo(name).file_size > 1048576:
                    raise ValueError("wheel metadata exceeds 1 MiB")
                return archive.read(name)
            info = BytesParser().parsebytes(read(metadata_files[0]))
            if canonicalize_name(info["Name"] or "") != name or Version(info["Version"]) != version:
                raise ValueError("wheel filename and metadata disagree")
            if info.get("Requires-Python") and Version(".".join(map(str, sys.version_info[:3]))) not in SpecifierSet(info["Requires-Python"]):
                raise ValueError(f"{name}: incompatible Python version")
            modules = []
            ep_path = metadata_files[0].removesuffix("METADATA") + "entry_points.txt"
            if ep_path in archive.namelist():
                parser = ConfigParser(interpolation=None)
                parser.optionxform = str
                parser.read_string(read(ep_path).decode())
                for identity, target in parser.items("kayden.modules") if parser.has_section("kayden.modules") else []:
                    source = target.split(":", 1)[0].replace(".", "/")
                    candidates = [source + "/module.toml", source + ".module.toml"]
                    manifest = next((candidate for candidate in candidates if candidate in archive.namelist()), None)
                    if manifest is None:
                        raise ValueError(f"{identity}: wheel is missing its module manifest")
                    data = tomllib.loads(read(manifest).decode())
                    normalize_module_manifest(data, package=identity)
                    if data.get("entrypoint", target) != target:
                        raise ValueError(f"{identity}: manifest entry point mismatch")
                    modules.append(identity)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else self._digest(stream)
        return {"path": str(path), "name": str(name), "version": str(version), "modules": modules,
                "requires": info.get_all("Requires-Dist", []), "fingerprint": digest}

    @staticmethod
    def _digest(stream):
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1048576), b""):
            digest.update(block)
        return digest.hexdigest()

    def inspect(self, *, paths):
        try:
            self._environment()
            if not paths or len(paths) > 32:
                raise ValueError("select between 1 and 32 local wheels")
            wheels = [self._wheel(path) for path in paths]
            selected = {wheel["name"]: wheel["version"] for wheel in wheels}
            if len(selected) != len(wheels):
                raise ValueError("duplicate distribution in selection")
            installed = {canonicalize_name(dist.metadata["Name"]): dist.version for dist in metadata.distributions()
                         if dist.metadata.get("Name")}
            if selected.keys() & installed.keys():
                raise ValueError("already installed; updating existing distributions is not supported")
            modules = [name for wheel in wheels for name in wheel["modules"]]
            if not modules or len(modules) != len(set(modules)):
                raise ValueError("select at least one module wheel with unique entry points")
            existing = {entry.name for entry in metadata.entry_points(group="kayden.modules")}
            if existing.intersection(modules):
                raise ValueError("a selected module identity is already installed")
            versions = {**installed, **selected}
            for wheel in wheels:
                for raw in wheel["requires"]:
                    req = Requirement(raw)
                    if req.marker and not req.marker.evaluate({"extra": ""}):
                        continue
                    if req.url or req.extras:
                        raise ValueError(f"unsupported direct URL or extra dependency: {req}")
                    version = versions.get(canonicalize_name(req.name))
                    if version is None or Version(version) not in req.specifier:
                        raise ValueError(f"missing compatible dependency: {req}; supply its local wheel")
            return {"wheels": wheels, "fingerprints": [wheel["fingerprint"] for wheel in wheels],
                    "restart_required": True}
        except ApplicationError:
            raise
        except Exception as error:
            raise ApplicationError(str(error)) from error

    def _run_pip(self, arguments):
        try:
            result = subprocess.run([sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check",
                                     *arguments], capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError("Package operation timed out; the environment may have changed. Refresh and inspect it.") from error
        if result.returncode:
            raise RuntimeError("Package operation failed; the environment may have changed.\n" +
                               (result.stderr + result.stdout)[-6000:])

    def install(self, *, paths, fingerprints):
        try:
            with package_changes(wait=False), tempfile.TemporaryDirectory(prefix="kayden-wheels-") as directory:
                # Copy before validation and execution so approval is bound to the
                # bytes installed, even if the original file changes afterward.
                copies = []
                for index, filename in enumerate(paths):
                    parent = Path(directory) / str(index)
                    parent.mkdir()
                    destination = parent / Path(filename).name
                    shutil.copyfile(Path(filename).expanduser().resolve(strict=True), destination)
                    copies.append(str(destination))
                info = self.inspect(paths=copies)
                if info["fingerprints"] != fingerprints:
                    raise ValueError("wheel content changed; inspect and approve again")
                self._run_pip(["install", "--prefix", sys.prefix, "--no-index", "--no-deps", *copies])
                for wheel in info["wheels"]:
                    if metadata.version(wheel["name"]) != wheel["version"]:
                        raise RuntimeError("Installation verification failed; inspect the environment before retrying")
                return {"message": "Installed. Restart Kayden before enabling these modules.", "restart_required": True}
        except ApplicationError:
            raise
        except Exception as error:
            raise ApplicationError(str(error)) from error

    def _removable(self, name, version):
        self._environment()
        name = canonicalize_name(name)
        distribution = metadata.distribution(name)
        if distribution.version != version:
            raise ValueError("installed version changed; refresh before uninstalling")
        entries = [entry.name for entry in distribution.entry_points if entry.group == "kayden.modules"]
        if not entries:
            raise ValueError("this distribution does not provide Kayden modules")
        # This file's owning distribution is never removable by its own running service.
        own_file = Path(__file__).resolve()
        for file in distribution.files or ():
            if Path(distribution.locate_file(file)).resolve() == own_file:
                raise ValueError("cannot uninstall the running application's distribution")
        roots = {canonicalize_name(owner) for owner in metadata.packages_distributions().get("kayden", [])}
        if name in roots:
            raise ValueError("bundled modules share the application's distribution; disable their instances instead")
        configured = self._port.host("catalog", view="inventory")
        if not isinstance(configured, dict):
            raise ValueError("composition inventory is unavailable")
        users = [item["id"] for item in configured["instances"] if item["package"] in entries]
        if users:
            raise ValueError(f"remove configured instances first: {', '.join(users)}")
        for other in metadata.distributions():
            if canonicalize_name(other.metadata.get("Name", "")) == name:
                continue
            for raw in other.requires or ():
                req = Requirement(raw)
                # Conservatively include optional dependencies too.
                if canonicalize_name(req.name) == name:
                    raise ValueError(f"{other.metadata['Name']} depends on this distribution")
        files = {Path(distribution.locate_file(file)).resolve() for file in distribution.files or ()}
        if not files or not all(path.is_relative_to(Path(sys.prefix).resolve()) for path in files):
            raise ValueError("only recorded files inside this virtual environment may be uninstalled")
        # Editable distributions do not list their source files in RECORD.
        for entry in distribution.entry_points:
            if entry.group == "kayden.modules" and any(
                key == entry.module or key.startswith(entry.module + ".") for key in tuple(sys.modules)
            ):
                raise ValueError("package code is loaded; restart after removing its instances before uninstalling")
        for module in tuple(sys.modules.values()):
            filename = getattr(module, "__file__", None)
            if filename and Path(filename).resolve() in files:
                raise ValueError("package code is loaded; restart after removing its instances before uninstalling")
        return distribution

    def uninstall(self, *, distribution, version):
        try:
            with package_changes(wait=False):
                current = self._removable(distribution, version)
                self._run_pip(["uninstall", "--yes", current.metadata["Name"]])
                try:
                    metadata.distribution(distribution)
                except metadata.PackageNotFoundError:
                    pass
                else:
                    raise RuntimeError("Distribution is still installed; inspect the environment before retrying")
                return {"message": "Uninstalled. User data was retained.", "restart_required": False}
        except ApplicationError:
            raise
        except Exception as error:
            raise ApplicationError(str(error)) from error

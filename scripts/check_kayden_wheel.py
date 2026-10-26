"""Verify both namespaces in a built Kayden wheel, outside the source tree."""

import argparse
from configparser import ConfigParser
from email.parser import Parser
from pathlib import Path
import subprocess
import sys
import tempfile
import venv
from zipfile import ZipFile

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


APPLICATION_PROOF = """
from importlib.metadata import entry_points
from importlib.resources import files

from kayden.modules.clock import Module as Clock
from kayden.modules.tools_service import Module as Tools
from kayden.protocols.tools import ToolCatalog
from kayden.tools import tool
from kayden_runtime import KaydenModule, Requirement, Runtime

assert {'kayden.clock', 'kayden.tools_service', 'kayden.qt', 'kayden.tauri', 'kayden.local_packages'} <= {
    entry.name for entry in entry_points(group='kayden.modules')
}
assert files('kayden.resources').joinpath('config.example.toml').is_file()
assert files('kayden.resources').joinpath('icons/kayden.png').is_file()
assert files('kayden.modules.qt').joinpath('view.qml').is_file()
assert files('kayden.modules.qt').joinpath('ModuleBrowser.qml').is_file()
assert callable(tool)

class Caller(KaydenModule):
    requirements = {'tools': Requirement(ToolCatalog)}

with Runtime({'clock': Clock(), 'tools': Tools(), 'caller': Caller()}) as runtime:
    result = runtime.communication.port('caller').call(
        'tools', 'execute', name='current_time', arguments={}
    )
    assert not result['is_error'] and result['content']
print('installed Kayden application proof passed')
"""


MANIFEST_PROOF = """
import sys
from kayden.application.configuration import packages, construct
from kayden.application.manifests import read_manifest
from kayden_runtime import replacement_compatibility

entries = packages()
manifests = {name: read_manifest(entry) for name, entry in entries.items()}
assert all(manifests.values())
assert not any(name.startswith('kayden.modules.') for name in sys.modules)
assert replacement_compatibility(manifests['kayden.cloud_context'],
                                 manifests['kayden.local_context']) == 'compatible'
assert replacement_compatibility(manifests['kayden.cloud_context'],
                                 manifests['kayden.sherpa_tts']) == 'incompatible'
assert replacement_compatibility(manifests['kayden.qt'], manifests['kayden.tui']) == 'unverified'
construct('kayden.clock')  # Checks the packaged manifest against a real instance.
print('installed module manifest proof passed')
"""


def check_contents(wheel):
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        metadata_name, = [name for name in names if name.endswith('.dist-info/METADATA')]
        metadata = Parser().parsestr(archive.read(metadata_name).decode())
        if metadata['Name'] != 'kayden':
            raise AssertionError('expected the Kayden application wheel')
        if any(requirement.lower().startswith(('kayden-runtime', 'kayden_runtime'))
               for requirement in metadata.get_all('Requires-Dist', [])):
            raise AssertionError('Kayden wheel must not depend on the retired runtime distribution')
        for namespace in ('kayden/', 'kayden_runtime/'):
            if not any(name.startswith(namespace) for name in names):
                raise AssertionError(f'Kayden wheel is missing {namespace}')
        entry_file, = [name for name in names if name.endswith('.dist-info/entry_points.txt')]
        entries = ConfigParser()
        entries.optionxform = str
        entries.read_string(archive.read(entry_file).decode())
        actual = dict(entries['kayden.modules'])
        source = Path(__file__).resolve().parents[1] / 'pyproject.toml'
        with source.open('rb') as project_file:
            expected = tomllib.load(project_file)['project']['entry-points']['kayden.modules']
        if actual != expected:
            raise AssertionError('built wheel module entry points differ from project metadata')
        for package, entry in actual.items():
            module = entry.split(':')[0].replace('.', '/')
            path = (module + '/module.toml' if module + '/__init__.py' in names
                    else module + '.module.toml')
            manifest = tomllib.loads(archive.read(path).decode())
            if manifest.get('package') != package or manifest.get('schema') != 1:
                raise AssertionError(f'invalid packaged module manifest: {package}')


def run_isolated(wheel, fixtures, work):
    target = work / 'installed'
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-index', '--no-deps',
                    '--target', str(target), str(wheel)], check=True)
    proof = (fixtures / 'protocol_fixtures/proof.py').read_text()
    prefix = f'import sys; sys.path[:0] = {[str(target), str(fixtures)]!r}\n'
    # -S prevents an editable install or other site packages from masking a
    # missing wheel file; the proof rejects all application imports.
    subprocess.run([sys.executable, '-I', '-S', '-c', prefix + proof], cwd=work, check=True)
    subprocess.run([sys.executable, '-I', '-S', '-c',
                    f'import sys; sys.path.insert(0, {str(target)!r})\n' + APPLICATION_PROOF],
                   cwd=work, check=True)
    if sys.version_info >= (3, 11):
        subprocess.run([sys.executable, '-I', '-S', '-c',
                        f'import sys; sys.path.insert(0, {str(target)!r})\n' + MANIFEST_PROOF],
                       cwd=work, check=True)


def run_with_dependencies(wheel, work):
    environment = work / 'venv'
    venv.EnvBuilder(with_pip=True).create(environment)
    python = environment / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    subprocess.run([str(python), '-m', 'pip', 'install', str(wheel)], check=True)
    subprocess.run([str(python), '-I', '-c', APPLICATION_PROOF], cwd=work, check=True)
    subprocess.run([str(python), '-I', '-c', MANIFEST_PROOF], cwd=work, check=True)
    subprocess.run([str(python), '-I', '-m', 'kayden.cli', 'module', 'check',
                    'kayden.clock'], cwd=work, check=True)
    subprocess.run([str(python), '-I', '-m', 'kayden.cli', 'module', 'check',
                    'kayden.local_packages'], cwd=work, check=True)


def run_sdist(sdist, work):
    environment = work / 'sdist-venv'
    venv.EnvBuilder(with_pip=True).create(environment)
    python = environment / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    subprocess.run([str(python), '-m', 'pip', 'install', '--no-deps', str(sdist)], check=True)
    subprocess.run([str(python), '-I', '-c', APPLICATION_PROOF], cwd=work, check=True)
    if sys.version_info >= (3, 11):
        subprocess.run([str(python), '-I', '-c', MANIFEST_PROOF], cwd=work, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('wheel', type=Path)
    parser.add_argument('--with-deps', action='store_true',
                        help='also install the wheel and dependencies in a clean venv')
    parser.add_argument('--sdist', type=Path,
                        help='also install the source distribution in a clean venv')
    args = parser.parse_args()
    wheel = args.wheel.resolve()
    check_contents(wheel)
    fixtures = Path(__file__).resolve().parents[1] / 'tests'
    with tempfile.TemporaryDirectory(prefix='kayden-wheel-proof-') as temporary:
        work = Path(temporary)
        run_isolated(wheel, fixtures, work)
        if args.with_deps:
            run_with_dependencies(wheel, work)
        if args.sdist:
            run_sdist(args.sdist.resolve(), work)


if __name__ == '__main__':
    main()

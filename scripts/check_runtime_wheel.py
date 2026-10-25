"""Install a runtime wheel alone and run the isolated non-AI proof (stdlib only)."""

import argparse
from email.parser import Parser
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("wheel", type=Path)
    args = parser.parse_args()
    wheel = args.wheel.resolve()
    with ZipFile(wheel) as archive:
        metadata_name, = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        metadata = Parser().parsestr(archive.read(metadata_name).decode())
        if metadata["Name"] != "kayden-runtime" or metadata.get_all("Requires-Dist"):
            raise AssertionError("runtime wheel must not depend on application/schema packages")
        if any(name.startswith("kayden/") for name in archive.namelist()):
            raise AssertionError("runtime wheel contains the application namespace")
    fixtures = Path(__file__).resolve().parents[1] / "tests"
    proof = (fixtures / "protocol_fixtures/proof.py").read_text()
    with tempfile.TemporaryDirectory(prefix="kayden-runtime-proof-") as work:
        target = Path(work) / "installed"
        subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps",
                        "--target", str(target), str(wheel)], check=True)
        code = f"import sys; sys.path[:0] = {[str(target), str(fixtures)]!r}\n" + proof
        subprocess.run([sys.executable, "-I", "-S", "-c", code], cwd=work, check=True)


if __name__ == "__main__":
    main()

"""Optional local Python distribution management, not a runtime contract."""
from typing import Protocol
from kayden_runtime import Data, protocol, request


@protocol(name="kayden.local_packages", version="1")
class LocalPackages(Protocol):
    @request(errors=str)
    def inspect(self, *, paths: list[str]) -> dict[str, Data]: ...

    @request(errors=str)
    def install(self, *, paths: list[str], fingerprints: list[str]) -> dict[str, Data]: ...

    @request(errors=str)
    def uninstall(self, *, distribution: str, version: str) -> dict[str, Data]: ...

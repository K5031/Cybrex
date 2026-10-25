"""Continuity's public data agreement, independent of SQLite/private classes."""
from typing import Protocol, TypedDict
from kayden_runtime import Data, protocol, request


class View(TypedDict):
    summary: str
    messages: list[dict[str, Data]]
    long_term_memory: str


class Plan(TypedDict):
    previous_summary: str
    messages: list[dict[str, Data]]
    base_checkpoint: int
    through_checkpoint: int
    previous_memory: str


class Consolidation(TypedDict):
    summary: str
    memory: str | None
    historical_summary: str | None


@protocol(name="kayden.memory", version="1")
class Memory(Protocol):
    @request
    def append(self, *, messages: list[dict[str, Data]]) -> None: ...
    @request
    def recall(self, *, query: str) -> str: ...
    @request
    def view(self) -> View: ...
    @request
    def recent(self, *, limit: int = 50) -> list[dict[str, Data]]: ...
    @request
    def plan_compaction(self, *, keep_recent: int) -> Plan | None: ...
    @request
    def prepare_compaction(self, *, plan: Plan, summary_target_tokens: int | None,
                           memory_target_tokens: int | None,
                           historical_target_tokens: int | None,
                           retry_reason: str | None = None) -> list[dict[str, Data]]: ...
    @request(errors=str)
    def parse_compaction(self, *, output: str) -> Consolidation: ...
    @request
    def commit_compaction(self, *, plan: Plan, result: Consolidation) -> bool: ...
    @request
    def reset_context(self) -> None: ...

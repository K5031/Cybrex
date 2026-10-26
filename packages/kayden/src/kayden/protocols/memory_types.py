"""Optional local value types used around the memory data protocol."""

from dataclasses import dataclass


@dataclass(frozen=True)
class MemoryView:
    summary: str
    messages: list[dict]
    long_term_memory: str = ""


@dataclass(frozen=True)
class CompactionPlan:
    previous_summary: str
    messages: list[dict]
    base_checkpoint: int
    through_checkpoint: int
    previous_memory: str = ""


@dataclass(frozen=True)
class ConsolidationResult:
    summary: str
    memory: str | None = None
    historical_summary: str | None = None

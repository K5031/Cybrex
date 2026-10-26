"""Context-policy agreement; applications can use a different vocabulary."""
from typing import Literal, Protocol, TypedDict
from kayden_runtime import Data, protocol, request
from kayden.protocols.memory import View


class ContextConfiguration(TypedDict):
    usage_mode: Literal["reported", "self"]
    keep_recent_messages: int
    summary_target_tokens: int | None
    durable_memory_tokens: int | None
    historical_summary_tokens: int | None


@protocol(name="kayden.context", version="2")
class Context(Protocol):
    @request
    def prepare(self, *, view: View) -> list[dict[str, Data]]: ...
    @request
    def needs_compaction(self, *, view: View) -> bool: ...
    @request
    def retained_message_count(self, *, view: View) -> int: ...
    @request
    def estimate_tokens(self, *, text: str) -> int: ...
    @request
    def within_token_budget(self, *, text: str, limit: int | None) -> bool: ...
    @request
    def compacted(self, *, view: View) -> None: ...
    @request
    def report_usage(self, *, prompt_tokens: int) -> None: ...
    @request
    def reset(self) -> None: ...
    @request
    def configuration(self) -> ContextConfiguration: ...

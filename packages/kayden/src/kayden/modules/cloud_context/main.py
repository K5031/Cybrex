import math

from kayden_runtime import KaydenModule, Requirement
from kayden.protocols.inference import Inference
from kayden.protocols.memory_types import MemoryView
from kayden.support.context_registration import context_offer, within_token_budget

DEFAULT_MAX_CONTEXT_TOKENS = 60000
CHARS_PER_TOKEN_ESTIMATE = 3.5
DEFAULT_RECENT_VERBATIM_TOKENS = 33000
DEFAULT_SUMMARY_TARGET_TOKENS = 4000
DEFAULT_DURABLE_MEMORY_TOKENS = 4000
DEFAULT_HISTORICAL_SUMMARY_TOKENS = 4000
DEFAULT_TARGET_FREE_TOKENS = 19000
DEFAULT_MINIMUM_FREE_TOKENS = 10000


class Module(KaydenModule):
    usage_mode = "reported"
    keep_recent_messages = 12

    @property
    def requirements(self):
        return {"inference": Requirement(Inference, attributes={"usage": self.usage_mode})}

    def offers(self):
        return (context_offer(
            prepare=self.prepare, needs_compaction=self.needs_compaction,
            retained_message_count=self.retained_message_count,
            estimate_tokens=self.estimate_tokens, within_token_budget=self.within_token_budget,
            compacted=self.compacted, report_usage=self.report_usage, reset=self.reset,
            configuration=lambda: {
                name: getattr(self, name) for name in (
                    "usage_mode", "keep_recent_messages", "summary_target_tokens",
                    "durable_memory_tokens", "historical_summary_tokens",
                )
            },
        ),)

    def within_token_budget(self, text, limit):
        return within_token_budget(self.estimate_tokens, text, limit)

    def __init__(
        self,
        max_context_tokens: int = DEFAULT_MAX_CONTEXT_TOKENS,
        recent_verbatim_tokens: int = DEFAULT_RECENT_VERBATIM_TOKENS,
        summary_target_tokens: int = DEFAULT_SUMMARY_TARGET_TOKENS,
        durable_memory_tokens: int = DEFAULT_DURABLE_MEMORY_TOKENS,
        historical_summary_tokens: int = DEFAULT_HISTORICAL_SUMMARY_TOKENS,
        target_free_tokens: int = DEFAULT_TARGET_FREE_TOKENS,
        minimum_free_tokens: int = DEFAULT_MINIMUM_FREE_TOKENS,
    ):
        self.max_context_tokens = max(1, int(max_context_tokens))
        self.summary_target_tokens = max(1, int(summary_target_tokens))
        self.durable_memory_tokens = max(0, int(durable_memory_tokens))
        self.historical_summary_tokens = max(
            1, int(historical_summary_tokens)
        )
        self.target_free_tokens = max(1, int(target_free_tokens))
        self.minimum_free_tokens = max(1, int(minimum_free_tokens))
        configured_recent = max(1, int(recent_verbatim_tokens))
        component_budget = max(
            1,
            self.max_context_tokens
            - self.target_free_tokens
            - self.summary_target_tokens
            - self.durable_memory_tokens,
        )
        self.recent_verbatim_tokens = min(configured_recent, component_budget)
        self.last_known_tokens = 0

    def report_usage(self, prompt_tokens: int) -> None:
        self.last_known_tokens = prompt_tokens

    @staticmethod
    def _estimate(messages: list[dict]) -> int:
        return max(0, int(
            sum(len(message.get("content", "")) for message in messages)
            / CHARS_PER_TOKEN_ESTIMATE
        ))

    def estimate_tokens(self, text: str) -> int:
        return max(0, math.ceil(len(text) / CHARS_PER_TOKEN_ESTIMATE))

    @staticmethod
    def _turns(messages: list[dict]) -> list[list[dict]]:
        """Group transcript messages without splitting user/assistant turns."""
        turns = []
        current = []
        for message in messages:
            if message.get("role") == "user" and current:
                turns.append(current)
                current = []
            current.append(message)
        if current:
            turns.append(current)
        return turns

    def prepare(self, view: MemoryView) -> list[dict]:
        messages = []
        if view.summary:
            messages.append({
                "role": "system",
                "content": "Summary of earlier conversation:\n" + view.summary,
            })
        messages.extend(dict(message) for message in view.messages)
        return messages

    def needs_compaction(self, view: MemoryView) -> bool:
        known_tokens = max(self.last_known_tokens, self._estimate(self.prepare(view)))
        return known_tokens + self.minimum_free_tokens > self.max_context_tokens

    def retained_message_count(self, view: MemoryView) -> int:
        retained = 0
        used = 0
        for turn in reversed(self._turns(view.messages)):
            turn_tokens = self._estimate(turn)
            if retained and used + turn_tokens > self.recent_verbatim_tokens:
                break
            retained += len(turn)
            used += turn_tokens
        return retained

    def compacted(self, view: MemoryView) -> None:
        self.last_known_tokens = self._estimate(self.prepare(view))

    def reset(self) -> None:
        self.last_known_tokens = 0

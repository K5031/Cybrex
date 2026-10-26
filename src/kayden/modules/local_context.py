from llama_cpp import Llama

from kayden.support.user_files import resolve_model_path
from kayden_runtime import KaydenModule, Requirement
from kayden.protocols.inference import Inference
from kayden.protocols.memory_types import MemoryView
from kayden.support.context_registration import (
    context_offer, no_op, retained_message_count, within_token_budget,
)

DEFAULT_MODEL = "gemma-4-26B-A4B-it-UD-Q4_K_M.gguf"
DEFAULT_MAX_CONTEXT_TOKENS = 15600
DEFAULT_SUMMARY_TARGET_TOKENS = 2000
DEFAULT_DURABLE_MEMORY_TOKENS = 1000
DEFAULT_HISTORICAL_SUMMARY_TOKENS = 500
COMPACTION_TRIGGER_RATIO = 0.8


class Module(KaydenModule):
    usage_mode = "self"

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

    def retained_message_count(self, view):
        return retained_message_count(view, self.keep_recent_messages)

    def within_token_budget(self, text, limit):
        return within_token_budget(self.estimate_tokens, text, limit)

    compacted = no_op
    report_usage = no_op
    reset = no_op

    def __init__(
        self,
        model_path=DEFAULT_MODEL,
        max_context_tokens: int = DEFAULT_MAX_CONTEXT_TOKENS,
        keep_recent_messages=12,
        summary_target_tokens: int = DEFAULT_SUMMARY_TARGET_TOKENS,
        durable_memory_tokens: int = DEFAULT_DURABLE_MEMORY_TOKENS,
        historical_summary_tokens: int = DEFAULT_HISTORICAL_SUMMARY_TOKENS,
    ):
        self.max_context_tokens = max_context_tokens
        self.keep_recent_messages = max(2, int(keep_recent_messages))
        self.summary_target_tokens = max(1, int(summary_target_tokens))
        self.durable_memory_tokens = max(1, int(durable_memory_tokens))
        self.historical_summary_tokens = max(
            1, int(historical_summary_tokens)
        )

        resolved_path = resolve_model_path(model_path)

        self.tokenizer = Llama(model_path=resolved_path, vocab_only=True, verbose=False)

    def _count_tokens(self, text: str) -> int:
        return len(self.tokenizer.tokenize(text.encode("utf-8")))

    def estimate_tokens(self, text: str) -> int:
        return self._count_tokens(text)

    def _total_tokens(self, messages: list[dict]) -> int:
        return sum(self._count_tokens(m["content"]) for m in messages)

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
        return (
            self._total_tokens(self.prepare(view))
            > self.max_context_tokens * COMPACTION_TRIGGER_RATIO
        )

    def stop(self) -> None:
        close = getattr(self.tokenizer, "close", None)
        if close:
            close()

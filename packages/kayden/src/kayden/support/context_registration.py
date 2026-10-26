"""Optional conversions for the context-policy data protocol."""

import math

from kayden_runtime import offer
from kayden.protocols.memory_types import MemoryView
from kayden.protocols.context import Context


def retained_message_count(view, keep_recent_messages):
    return min(len(view.messages), max(2, int(keep_recent_messages)))


def estimate_tokens(text):
    return max(0, math.ceil(len(text) / 3.5))


def within_token_budget(estimate, text, limit):
    return limit is None or estimate(text) <= limit


def no_op(*args, **kwargs):
    return None


def context_offer(*, prepare, needs_compaction, retained_message_count,
                  estimate_tokens, within_token_budget, compacted,
                  report_usage, reset, configuration):
    def with_view(handler):
        return lambda view: handler(MemoryView(**view))
    return offer(Context, None, handlers={
        "prepare": with_view(prepare),
        "needs_compaction": with_view(needs_compaction),
        "retained_message_count": with_view(retained_message_count),
        "estimate_tokens": estimate_tokens,
        "within_token_budget": within_token_budget,
        "compacted": with_view(compacted),
        "report_usage": report_usage,
        "reset": reset,
        "configuration": configuration,
    })

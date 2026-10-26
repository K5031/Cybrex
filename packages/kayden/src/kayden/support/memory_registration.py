"""Optional conversions for Continuity's memory data protocol."""

from dataclasses import asdict

from kayden_runtime import offer
from kayden.support.assistant_serialization import application_errors
from kayden.protocols.memory import Memory
from kayden.protocols.memory_types import CompactionPlan, ConsolidationResult


def memory_offer(*, append, recall, view, recent, plan_compaction,
                 prepare_compaction, parse_compaction, commit_compaction):
    def plan(keep_recent):
        value = plan_compaction(keep_recent)
        return asdict(value) if value is not None else None
    return offer(Memory, None, handlers={
        "append": append,
        "recall": recall,
        "view": lambda: asdict(view()),
        "recent": recent,
        "plan_compaction": plan,
        "prepare_compaction": lambda plan, **kwargs: prepare_compaction(
            CompactionPlan(**plan), **kwargs,
        ),
        "parse_compaction": application_errors(lambda output: asdict(parse_compaction(output))),
        "commit_compaction": lambda plan, result: commit_compaction(
            CompactionPlan(**plan), ConsolidationResult(**result),
        ),
    })

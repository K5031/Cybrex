import threading
import unittest

from kayden.modules.conversation.events import CoreTextDelta
from kayden.modules.conversation.frontend import AssistantText, StatusChanged, TurnFinished, UserMessage
from kayden.modules.conversation.components import CompactionPlan, ConsolidationResult, MemoryView
from kayden.modules.conversation.main import _compact_context, _restore_transcript


class _Frontend:
    def __init__(self):
        self.events = []

    def _publish(self, event):
        if isinstance(event, UserMessage):
            self.events.append(("user", event.text))
        elif isinstance(event, AssistantText):
            self.events.append(("assistant", event.text))
        elif isinstance(event, StatusChanged):
            self.events.append(("status", event.text))
        elif isinstance(event, TurnFinished):
            self.events.append(("finish", event.interrupted))


class ConsolidationTests(unittest.TestCase):
    def test_restores_existing_transcript_into_frontend(self):
        frontend = _Frontend()
        memory = type("Memory", (), {
            "recent": lambda self, limit: [
                {"role": "user", "content": "earlier question"},
                {"role": "assistant", "content": "earlier answer"},
            ],
        })()

        _restore_transcript(frontend, memory)

        self.assertEqual(frontend.events, [
            ("user", "earlier question"),
            ("assistant", "earlier answer"),
            ("finish", False),
        ])

    def test_compacts_with_core_without_exposing_tools(self):
        frontend = _Frontend()
        interrupted = threading.Event()

        class Context:
            keep_recent_messages = 2
            compacted_messages = None

            def needs_compaction(self, view):
                return True

            def compacted(self, view):
                self.compacted_messages = view

            def within_token_budget(self, text, limit):
                return True

        class Memory:
            applied = None

            def view(self):
                return MemoryView("", [{"role": "user", "content": "old detail"}])

            def plan_compaction(self, keep_recent):
                return CompactionPlan(
                    previous_summary="",
                    messages=[{"role": "user", "content": "old detail"}],
                    base_checkpoint=0,
                    through_checkpoint=1,
                )

            def prepare_compaction(
                self, plan, summary_limit, memory_limit, historical_limit, retry
            ):
                return [{"role": "user", "content": "compact this"}]

            def parse_compaction(self, output):
                return ConsolidationResult(summary=output)

            def commit_compaction(self, plan, result):
                self.applied = result.summary
                return True

        class Core:
            def __init__(self):
                self.tools = "unset"

            def stream(
                self, messages, tools=None, should_interrupt=None,
                max_output_tokens=None,
            ):
                self.tools = tools
                yield CoreTextDelta("- retained old detail")

        context = Context()
        memory = Memory()
        core = Core()

        _compact_context(context, memory, core, frontend, interrupted)

        self.assertIsNone(core.tools)
        self.assertEqual(memory.applied, "- retained old detail")
        self.assertEqual(context.compacted_messages, memory.view())
        self.assertEqual(frontend.events[-1], ("status", "Ready"))

    def test_compaction_retries_oversized_output_before_committing(self):
        frontend = _Frontend()
        interrupted = threading.Event()

        class Context:
            keep_recent_messages = 2
            summary_target_tokens = 5
            durable_memory_tokens = 5
            historical_summary_tokens = 5

            def needs_compaction(self, view):
                return True

            def within_token_budget(self, text, limit):
                return len(text) <= limit

            def compacted(self, view):
                pass

        class Memory:
            committed = None
            retry_reasons = []

            def view(self):
                return MemoryView("", [{"role": "user", "content": "old"}])

            def plan_compaction(self, keep_recent):
                return CompactionPlan("", [{"role": "user", "content": "old"}], 0, 1)

            def prepare_compaction(
                self, plan, summary_limit, memory_limit, historical_limit, retry
            ):
                self.retry_reasons.append(retry)
                return [{"role": "user", "content": "consolidate"}]

            def parse_compaction(self, output):
                summary, durable, historical = output.split("|")
                return ConsolidationResult(summary, durable, historical)

            def commit_compaction(self, plan, result):
                self.committed = result
                return True

        class Core:
            outputs = iter([
                "far too long|fine|historical detail is too long",
                "short|small|past",
            ])

            def stream(
                self, messages, tools=None, should_interrupt=None,
                max_output_tokens=None,
            ):
                yield CoreTextDelta(next(self.outputs))

        memory = Memory()
        _compact_context(Context(), memory, Core(), frontend, interrupted)

        self.assertEqual(memory.retry_reasons[0], None)
        self.assertIn("conversation summary exceeds 5 tokens", memory.retry_reasons[1])
        self.assertIn("historical summary exceeds 5 tokens", memory.retry_reasons[1])
        self.assertEqual(
            memory.committed, ConsolidationResult("short", "small", "past")
        )

    def test_compaction_does_not_commit_two_malformed_attempts(self):
        frontend = _Frontend()
        interrupted = threading.Event()

        class Context:
            keep_recent_messages = 2
            summary_target_tokens = 5
            durable_memory_tokens = 5
            historical_summary_tokens = 5

            def needs_compaction(self, view):
                return True

            def within_token_budget(self, text, limit):
                return True

        class Memory:
            commit_calls = 0

            def view(self):
                return MemoryView("", [{"role": "user", "content": "old"}])

            def plan_compaction(self, keep_recent):
                return CompactionPlan("", [{"role": "user", "content": "old"}], 0, 1)

            def prepare_compaction(
                self, plan, summary_limit, memory_limit, historical_limit, retry
            ):
                return [{"role": "user", "content": "consolidate"}]

            def parse_compaction(self, output):
                raise ValueError("missing consolidation output elements")

            def commit_compaction(self, plan, result):
                self.commit_calls += 1
                return True

        class Core:
            calls = 0

            def stream(
                self, messages, tools=None, should_interrupt=None,
                max_output_tokens=None,
            ):
                self.calls += 1
                yield CoreTextDelta("malformed")

        memory = Memory()
        core = Core()
        _compact_context(Context(), memory, core, frontend, interrupted)

        self.assertEqual(core.calls, 2)
        self.assertEqual(memory.commit_calls, 0)
        self.assertEqual(frontend.events[-1], ("status", "Ready"))

if __name__ == "__main__":
    unittest.main()

"""Workflow-local conversions between private DTOs and protocol data."""

from dataclasses import asdict

from kayden_runtime import ApplicationError, Cancelled
from kayden.protocols.memory_types import MemoryView, CompactionPlan, ConsolidationResult
from kayden.support.assistant_serialization import action_event, inference_event


class Client:
    """Call one declared requirement without hiding operation names or arguments."""

    def __init__(self, port, alias):
        self.port, self.alias = port, alias

    def __bool__(self):
        return self.port.available(self.alias)

    def request(self, operation, **kwargs):
        try:
            if self.port.requirement(self.alias).many:
                outcomes = self.port.request_all(self.alias, operation, **kwargs)
                for outcome in outcomes.values():
                    if outcome.error is not None:
                        raise outcome.error
                return {name: outcome.value for name, outcome in outcomes.items()}
            return self.port.call(self.alias, operation, **kwargs)
        except ApplicationError as error:
            raise ValueError(error.payload) from None

    def configuration(self):
        return self.request("configuration")

    def view(self):
        return MemoryView(**self.request("view"))

    def plan_compaction(self, keep_recent):
        result = self.request("plan_compaction", keep_recent=keep_recent)
        return CompactionPlan(**result) if result is not None else None

    def parse_compaction(self, output):
        return ConsolidationResult(**self.request("parse_compaction", output=output))

    def commit_compaction(self, plan, result):
        return self.request("commit_compaction", plan=asdict(plan), result=asdict(result))

    def _stream(self, operation, kwargs, should_interrupt, convert):
        port = self.port.interruptible(should_interrupt) if should_interrupt else self.port
        response = port.call(self.alias, operation, **kwargs)
        try:
            for item in response:
                yield convert(item)
        except Cancelled:
            if not should_interrupt or not should_interrupt():
                raise
        finally:
            response.close()

    def stream(self, messages, tools=None, should_interrupt=None, max_output_tokens=None):
        return self._stream("stream", {"messages": messages, "tools": tools,
            "max_output_tokens": max_output_tokens}, should_interrupt, inference_event)

    def run(self, turn, should_interrupt=None):
        return self._stream("run", {"messages": turn.messages}, should_interrupt, action_event)

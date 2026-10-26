"""Workflow-local clients translating its private DTOs to public protocol data.

No provider objects or Python classes travel through these clients' ports.
"""
from dataclasses import asdict
from kayden_runtime import ApplicationError, Cancelled
from kayden.protocols.memory_types import MemoryView, CompactionPlan, ConsolidationResult
from kayden.support.assistant_serialization import action_event, inference_event


class Client:
    _parameters = {
        "append": ("messages",), "recall": ("query",), "recent": ("limit",),
        "plan_compaction": ("keep_recent",),
        "prepare_compaction": ("plan", "summary_target_tokens", "memory_target_tokens",
                               "historical_target_tokens", "retry_reason"),
        "parse_compaction": ("output",), "commit_compaction": ("plan", "result"),
        "prepare": ("view",), "needs_compaction": ("view",),
        "retained_message_count": ("view",), "compacted": ("view",),
        "estimate_tokens": ("text",), "within_token_budget": ("text", "limit"),
        "report_usage": ("prompt_tokens",), "select_model": ("model",),
        "send": ("token",), "status": ("message",),
    }
    _configuration = {"model", "model_path", "reports_usage", "supports_tools",
        "usage_mode", "keep_recent_messages", "summary_target_tokens",
        "durable_memory_tokens", "historical_summary_tokens"}

    def __init__(self, port, alias):
        self.port, self.alias = port, alias

    def __bool__(self):
        return self.port.available(self.alias)

    def __getattr__(self, operation):
        if operation in self._configuration:
            return self.port.call(self.alias, "configuration").get(operation)
        if operation == "capture_label":
            return self.port.call(self.alias, operation)
        def invoke(*args, **kwargs):
            names = self._parameters.get(operation, ())
            if len(args) > len(names):
                raise TypeError(f"too many arguments for {operation}")
            arguments = dict(zip(names, args))
            if set(arguments) & set(kwargs):
                raise TypeError("duplicate keyword arguments")
            arguments.update(kwargs)
            for key in ("plan", "result", "view"):
                if key in arguments and arguments[key] is not None:
                    arguments[key] = asdict(arguments[key])
            requirement = self.port.requirement(self.alias)
            try:
                if requirement.many:
                    result = self.port.service(self.alias).__getattr__(operation)(**arguments)
                else:
                    result = self.port.call(self.alias, operation, **arguments)
            except ApplicationError as error:
                raise ValueError(error.payload) from None
            if operation == "view":
                return MemoryView(**result)
            if operation == "plan_compaction":
                return CompactionPlan(**result) if result is not None else None
            if operation == "parse_compaction":
                return ConsolidationResult(**result)
            return result
        return invoke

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

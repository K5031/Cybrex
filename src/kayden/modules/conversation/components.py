from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
import math
from typing import Callable, Iterator

from kayden.modules.conversation.events import (
    ActionEvent,
    CoreEvent,
    ToolResult,
    TurnRequest,
)
from kayden.modules.conversation.frontend import FrontendAPI
from kayden_runtime.permissions import OperationDefinition
from kayden_runtime import DataSubscription, KaydenModule, Requirement, Task, current_context, offer
from kayden.modules.chatgpt.protocols import Inference as INFERENCE
from kayden.modules.continuity.protocols import Memory as MEMORY
from kayden.modules.cloud_context.protocols import Context as CONTEXT
from kayden.modules.tools_service.protocols import ToolCatalog as TOOLS, ToolProvider
from kayden.modules.native_action.protocols import Turn as TURN
from .protocols import Capture as CAPTURE, Conversation as CONVERSATION, Output as OUTPUT, Controls
from .serialization import application_errors, presentation_data, presentation_event, stream_data
from kayden.modules.conversation.controls import ToolContribution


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


class ModuleInterface(KaydenModule, ABC):
    """Optional shared defaults for the standard assistant contracts."""

    communication_mode = "static"

    def contributions(self):
        return ()

    def subscriptions(self):
        return ()


class InputInterface(ModuleInterface):
    requirements = {"conversation": Requirement(CONVERSATION, optional=True)}

    def tasks(self):
        def produce():
            while True:
                try:
                    text = self.get_input()
                    if text and self._port.available("conversation"):
                        self._port.call("conversation", "submit", message=text, interrupt_active=False)
                except (EOFError, RuntimeError):
                    return
        return (Task(produce),)

    @abstractmethod
    def get_input(self) -> str:
        pass

    @abstractmethod
    def has_input(self) -> bool:
        pass


class ManualInputInterface(InputInterface):
    """Input collected explicitly by a frontend control such as push-to-talk."""

    capture_label = "Capture"
    requirements = {}

    def offers(self):
        return (offer(CAPTURE, self, handlers={
            "capture_label": lambda: self.capture_label,
            **{name: application_errors(getattr(self, name))
               for name in ("start_capture", "finish_capture", "cancel_capture")},
        }),)

    def tasks(self):
        return ()

    def get_input(self) -> str:
        raise RuntimeError("manual input must be driven through capture controls")

    def has_input(self) -> bool:
        return False

    @abstractmethod
    def start_capture(self) -> None:
        """Begin collecting input without blocking the frontend event loop."""

    @abstractmethod
    def finish_capture(self) -> str:
        """Stop capture and return text suitable for the frontend draft."""

    @abstractmethod
    def cancel_capture(self) -> None:
        """Stop capture and discard the collected input."""


class OutputInterface(ModuleInterface):
    def offers(self):
        return (offer(OUTPUT, self, handlers={"send": lambda token: self.send(token),
                                            "status": lambda message: self.status(message)}),)

    @abstractmethod
    def send(self, token: str) -> None:
        pass

    def status(self, message: str) -> None:
        """Display transient activity without treating it as assistant text."""

    @abstractmethod
    def interrupt(self) -> None:
        pass

    @abstractmethod
    def flush(self) -> None:
        pass


class FrontendInterface(ModuleInterface):
    """Interactive presentation layer connected through ``FrontendAPI``."""

    communication_mode = "dynamic"
    requirements = {"conversation": Requirement(CONVERSATION), "controls": Requirement(Controls, many=True)}
    host_services = frozenset({"open_connection", "close_connection"})

    def subscriptions(self):
        def receive(envelope):
            connection = getattr(self, "_connection", None)
            if connection is not None:
                connection._publish(presentation_event(envelope["payload"]))
        return (DataSubscription("conversation", "updates", receive),)

    def tasks(self):
        def run():
            connection = self._port.host(
                "open_connection",
                lambda command: self._port.call("conversation", "command", command=presentation_data(command)),
            )
            self._connection = connection
            try:
                self._port.call("conversation", "connect")
                self.run(connection)
            finally:
                try:
                    try:
                        self._port.call("conversation", "disconnect")
                    except RuntimeError:
                        # Shutdown or a failed workflow can revoke the binding.
                        pass
                finally:
                    try:
                        self._port.host("close_connection", connection)
                    except RuntimeError:
                        pass
                    self._connection = None
        return (Task(run, main_thread=True, stop=getattr(self, "stop", None)),)

    @abstractmethod
    def run(
        self,
        api: FrontendAPI,
    ) -> None:
        """Subscribe to events, send commands, and run until the UI closes."""


class CoreInterface(ModuleInterface):
    runtime_kind: str | None = None
    reports_usage: bool = False
    supports_tools: bool = True

    def offers(self):
        def stream(messages, tools=None, max_output_tokens=None):
            token = current_context().cancellation
            iterator = self.stream(messages, tools=tools,
                                   should_interrupt=token.cancelled,
                                   max_output_tokens=max_output_tokens)
            try:
                for event in iterator:
                    yield stream_data(event)
            finally:
                close = getattr(iterator, "close", None)
                if close:
                    close()
        return (offer(INFERENCE, self, attributes={
            "usage": "reported" if self.reports_usage else "self"
        }, handlers={
            "stream": stream,
            "select_model": application_errors(self.select_model),
            "configuration": lambda: {
                "model": getattr(self, "model", None),
                "model_path": getattr(self, "model_path", None),
                "reports_usage": self.reports_usage,
                "supports_tools": self.supports_tools,
            },
        }),)

    def available_models(self) -> list[dict[str, str]]:
        """Return models that can be selected without replacing the core."""
        model = getattr(self, "model", None)
        if not isinstance(model, str) or not model:
            return []
        display_name = getattr(self, "model_display_name", model)
        return [{"id": model, "name": display_name}]

    def select_model(self, model: str) -> None:
        """Select a model for subsequent turns when the core supports it."""
        if model != getattr(self, "model", None):
            raise ValueError(f"model '{model}' is unavailable")

    @abstractmethod
    def stream(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        should_interrupt: Callable[[], bool] | None = None,
        max_output_tokens: int | None = None,
    ) -> Iterator[CoreEvent]:
        pass

    @abstractmethod
    def interrupt(self) -> None:
        pass

class ContextPolicyInterface(ModuleInterface):
    usage_mode: str | None = None
    keep_recent_messages: int = 12
    summary_target_tokens: int | None = None
    durable_memory_tokens: int | None = None
    historical_summary_tokens: int | None = None

    @property
    def requirements(self):
        return {"inference": Requirement(INFERENCE, attributes={"usage": self.usage_mode})}

    def offers(self):
        handlers = {name: (lambda view, key=name: getattr(self, key)(MemoryView(**view)))
                    for name in ("prepare", "needs_compaction", "retained_message_count", "compacted")}
        handlers["configuration"] = lambda: {
            name: getattr(self, name) for name in (
                "usage_mode", "keep_recent_messages", "summary_target_tokens",
                "durable_memory_tokens", "historical_summary_tokens")
        }
        handlers["report_usage"] = lambda prompt_tokens: self.report_usage(prompt_tokens)
        return (offer(CONTEXT, self, handlers=handlers),)

    @abstractmethod
    def prepare(self, view: MemoryView) -> list[dict]:
        """Select and format stored conversation for the next model turn."""
        pass

    def needs_compaction(self, view: MemoryView) -> bool:
        return False

    def retained_message_count(self, view: MemoryView) -> int:
        """Return how many newest transcript messages should remain verbatim."""
        return min(len(view.messages), max(2, int(self.keep_recent_messages)))

    def estimate_tokens(self, text: str) -> int:
        """Estimate tokens for hard validation of generated context state."""
        return max(0, math.ceil(len(text) / 3.5))

    def within_token_budget(self, text: str, limit: int | None) -> bool:
        """Return whether text fits a configured token budget."""
        return limit is None or self.estimate_tokens(text) <= limit

    def compacted(self, view: MemoryView) -> None:
        """Update token accounting after memory compacts its transcript."""

    def report_usage(self, prompt_tokens: int) -> None:
        """Accept provider-reported prompt usage when ``usage_mode`` requires it."""

    def reset(self) -> None:
        """Reset transient context accounting."""


class MemoryInterface(ModuleInterface):
    def offers(self):
        def plan(keep_recent):
            value = self.plan_compaction(keep_recent)
            return asdict(value) if value is not None else None
        return (offer(MEMORY, self, handlers={
            "view": lambda: asdict(self.view()),
            "plan_compaction": plan,
            "prepare_compaction": lambda plan, **kwargs: self.prepare_compaction(CompactionPlan(**plan), **kwargs),
            "parse_compaction": application_errors(lambda output: asdict(self.parse_compaction(output))),
            "commit_compaction": lambda plan, result: self.commit_compaction(CompactionPlan(**plan), ConsolidationResult(**result)),
        }),)

    @abstractmethod
    def append(self, messages: list[dict]) -> None:
        """Record messages and perform any backend-specific learning."""
        pass

    @abstractmethod
    def recall(self, query: str) -> str:
        """Search archived memory for information relevant to a query."""
        pass

    @abstractmethod
    def view(self) -> MemoryView:
        """Return the summary and active transcript as structured state."""

    def recent(self, limit: int = 50) -> list[dict]:
        return self.view().messages[-limit:]

    def plan_compaction(self, keep_recent: int) -> CompactionPlan | None:
        return None

    def prepare_compaction(
        self,
        plan: CompactionPlan,
        summary_target_tokens: int | None,
        memory_target_tokens: int | None,
        historical_target_tokens: int | None,
        retry_reason: str | None = None,
    ) -> list[dict]:
        """Build the inference request used to consolidate a transcript segment."""
        prompt = (
            "Condense the earlier conversation into a compact factual state for "
            "continuing it later. Preserve preferences, decisions, corrections, "
            "ongoing goals, unresolved work, and necessary context. Do not invent "
            "facts or describe the summarization task."
        )
        if summary_target_tokens:
            prompt += f" Keep the result below {summary_target_tokens} tokens."
        if historical_target_tokens:
            prompt += (
                f" Keep the historical summary below "
                f"{historical_target_tokens} tokens."
            )
        if retry_reason:
            prompt += f" The previous attempt was rejected: {retry_reason}."
        messages = [{"role": "system", "content": prompt}]
        if plan.previous_summary:
            messages.append({
                "role": "system",
                "content": "Existing summary:\n" + plan.previous_summary,
            })
        messages.extend(dict(message) for message in plan.messages)
        return messages

    def parse_compaction(self, output: str) -> ConsolidationResult:
        """Parse a model response into state the module can commit."""
        return ConsolidationResult(summary=output.strip())

    def commit_compaction(
        self,
        plan: CompactionPlan,
        result: ConsolidationResult,
    ) -> bool:
        return False

    def reset_context(self) -> None:
        """Start fresh active context without requiring history deletion."""

class ToolInterface(ModuleInterface):
    def offers(self):
        return (offer(ToolProvider, self),)

    def contributions(self):
        namespace = type(self).__module__
        result = []
        for schema in self.schemas():
            name = schema["function"]["name"]
            result.append(ToolContribution(
                id=f"{namespace}.{name}", name=name, schema=schema,
                invoke=lambda arguments, key=name: self.execute(key, arguments),
                operation=lambda arguments, key=name: self.operation(key, arguments),
                describe=lambda arguments, state, result=None, key=name: self.describe_activity(
                    key, arguments, state, result
                ),
            ).registration())
        return result

    @abstractmethod
    def schemas(self) -> list[dict]:
        """Return the function definitions exposed by this tool module."""

    @abstractmethod
    def execute(self, name: str, arguments: dict) -> str:
        """Validate and run a named tool, returning text for the model."""

    def operation(self, name: str, arguments: dict) -> OperationDefinition:
        """Describe an invocation for runtime policy enforcement."""
        label = " ".join(name.split("_")).capitalize() or "Tool operation"
        return OperationDefinition(id=f"tool.{name}", label=label)

    def describe_activity(
        self,
        name: str,
        arguments: dict,
        state: str,
        result: ToolResult | None = None,
    ) -> str | None:
        """Optionally describe a call for presentation by any frontend."""
        return None


class ActionInterface(ModuleInterface):
    requirements = {"inference": Requirement(INFERENCE), "tools": Requirement(TOOLS)}

    def offers(self):
        def run(messages):
            token = current_context().cancellation
            iterator = self.run(TurnRequest(messages), self._port, should_interrupt=token.cancelled)
            try:
                for event in iterator:
                    yield stream_data(event)
            finally:
                close = getattr(iterator, "close", None)
                if close:
                    close()
        return (offer(TURN, self, handlers={"run": run}),)

    @abstractmethod
    def run(
        self,
        turn: TurnRequest,
        runtime,
        should_interrupt: Callable[[], bool] | None = None,
    ) -> Iterator[ActionEvent]:
        pass

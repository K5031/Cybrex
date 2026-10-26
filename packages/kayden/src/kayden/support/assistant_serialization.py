"""Explicit conversions for optional local DTO conveniences, never host types."""
from dataclasses import asdict
from kayden_runtime import ApplicationError
from kayden.protocols import events
from kayden.application import frontend


def application_errors(handler, errors=(ValueError, TypeError, RuntimeError)):
    def invoke(**kwargs):
        try:
            return handler(**kwargs)
        except errors as error:
            raise ApplicationError(str(error)) from None
    return invoke


_STREAM_TYPES = {
    events.CoreTextDelta: "text", events.CoreReasoningDelta: "reasoning",
    events.CoreToolCall: "tool_call", events.CoreUsage: "usage",
    events.TextDelta: "text", events.ToolStarted: "tool_started",
    events.ToolFinished: "tool_finished", events.UsageReported: "usage",
}


def stream_data(event):
    return {"kind": _STREAM_TYPES[type(event)], **asdict(event)}


def inference_event(data):
    fields = {key: value for key, value in data.items() if key != "kind"}
    cls = {"text": events.CoreTextDelta, "reasoning": events.CoreReasoningDelta,
           "tool_call": events.CoreToolCall, "usage": events.CoreUsage}[data["kind"]]
    return cls(**fields)


def action_event(data):
    fields = {key: value for key, value in data.items() if key != "kind"}
    if data["kind"] == "tool_finished":
        fields["result"] = events.ToolResult(**fields["result"])
    cls = {"text": events.TextDelta, "tool_started": events.ToolStarted,
           "tool_finished": events.ToolFinished, "usage": events.UsageReported}[data["kind"]]
    return cls(**fields)


_COMMANDS = {cls.__name__: cls for cls in (
    frontend.SubmitMessage, frontend.InterruptTurn, frontend.SelectModel,
    frontend.StartCapture, frontend.FinishCapture, frontend.CancelCapture,
    frontend.ResolvePermission,
)}
_PRESENTATION = {cls.__name__: cls for cls in (
    frontend.IdentityConfigured, frontend.ModelsConfigured, frontend.ModulesConfigured,
    frontend.CaptureConfigured, frontend.UserMessage, frontend.AssistantText,
    frontend.StatusChanged, frontend.ToolActivityStarted, frontend.ToolActivityFinished,
    frontend.TurnFinished, frontend.CaptureStateChanged, frontend.DraftChanged,
    frontend.ControlsConfigured, frontend.PermissionRequested,
)}


def presentation_data(event):
    return {"type": type(event).__name__, "data": asdict(event)}


def presentation_event(record, *, command=False):
    cls = (_COMMANDS if command else _PRESENTATION).get(record["type"])
    if cls is None:
        raise ValueError(f"unsupported presentation type: {record['type']}")
    fields = dict(record["data"])
    if cls is frontend.ToolActivityFinished:
        fields["result"] = events.ToolResult(**fields["result"])
    return cls(**fields)


class Publisher:
    """Workflow-local publisher, never passed to another module."""
    def __init__(self, port):
        self._port = port

    def _publish(self, event):
        self._port.publish("kayden.conversation", "updates", presentation_data(event))

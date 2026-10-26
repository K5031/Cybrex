"""Explicit conversions for optional local DTO conveniences, never host types."""
from dataclasses import asdict, fields, is_dataclass
from types import UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints
from kayden_runtime import ApplicationError
from kayden.protocols import events
from kayden.protocols import presentation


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


_COMMANDS = {cls.__name__: cls for cls in get_args(presentation.PresentationCommand)}
_PRESENTATION = {cls.__name__: cls for cls in get_args(presentation.PresentationEvent)}


def presentation_data(event):
    return {"type": type(event).__name__, "data": asdict(event)}


def presentation_event(record, *, command=False):
    cls = (_COMMANDS if command else _PRESENTATION).get(record["type"])
    if cls is None:
        raise ValueError(f"unsupported presentation type: {record['type']}")
    fields = dict(record["data"])
    if cls is presentation.ToolActivityFinished:
        fields["result"] = events.ToolResult(**fields["result"])
    event = cls(**fields)
    if not _matches_record(event, cls):
        raise ValueError(f"invalid presentation data for {cls.__name__}")
    if isinstance(event, presentation.ControlsConfigured) and any(
        not isinstance(item.get("id"), str) for item in event.controls
    ):
        raise ValueError("control presentation requires text ids")
    return event


def _matches_record(value, cls):
    hints = get_type_hints(cls)
    return all(_matches_value(getattr(value, field.name), hints[field.name])
               for field in fields(cls))


def _matches_value(value, hint):
    if hint is Any:
        return True
    origin = get_origin(hint)
    args = get_args(hint)
    if origin in (Union, UnionType):
        return any(_matches_value(value, option) for option in args)
    if origin is list:
        return type(value) is list and all(_matches_value(item, args[0]) for item in value)
    if origin is dict:
        return type(value) is dict and all(
            _matches_value(key, args[0]) and _matches_value(item, args[1])
            for key, item in value.items()
        )
    if origin is tuple:
        return type(value) is tuple and (
            all(_matches_value(item, args[0]) for item in value) if len(args) == 2 and args[1] is Ellipsis
            else len(value) == len(args) and all(
                _matches_value(item, expected) for item, expected in zip(value, args)
            )
        )
    if isinstance(hint, type) and is_dataclass(hint):
        return isinstance(value, hint) and _matches_record(value, hint)
    return type(value) is hint


class Publisher:
    """Workflow-local publisher, never passed to another module."""
    def __init__(self, port):
        self._port = port

    def _publish(self, event):
        self._port.publish("kayden.conversation", "updates", presentation_data(event))

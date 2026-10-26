"""Presentation commands and events used by local widgets."""

from dataclasses import dataclass

from kayden.protocols.events import ToolResult


# Commands from a widget are translated into module protocol calls by its attachment.


@dataclass(frozen=True)
class SubmitMessage:
    text: str


@dataclass(frozen=True)
class InterruptTurn:
    pass


@dataclass(frozen=True)
class SelectModel:
    model: str


@dataclass(frozen=True)
class ApplyModuleSelections:
    selections: dict


@dataclass(frozen=True)
class StartCapture:
    pass


@dataclass(frozen=True)
class FinishCapture:
    pass


@dataclass(frozen=True)
class CancelCapture:
    pass


@dataclass(frozen=True)
class InvokeControl:
    control_id: str
    value: object = None
    address: dict | None = None


@dataclass(frozen=True)
class ResolvePermission:
    request_id: str
    allow: bool


# Events are translated from module protocol notifications for local widgets.


@dataclass(frozen=True)
class IdentityConfigured:
    assistant_name: str


@dataclass(frozen=True)
class ModelsConfigured:
    models: list[dict[str, str]]
    selected_model: str


@dataclass(frozen=True)
class ModulesConfigured:
    modules: list[dict]


@dataclass(frozen=True)
class CaptureConfigured:
    available: bool
    label: str = "Capture"


@dataclass(frozen=True)
class UserMessage:
    text: str


@dataclass(frozen=True)
class AssistantText:
    text: str


@dataclass(frozen=True)
class StatusChanged:
    text: str


@dataclass(frozen=True)
class ToolActivityStarted:
    call_id: str
    name: str
    arguments: dict
    description: str | None = None


@dataclass(frozen=True)
class ToolActivityFinished:
    call_id: str
    name: str
    result: ToolResult
    description: str | None = None


@dataclass(frozen=True)
class TurnFinished:
    interrupted: bool = False


@dataclass(frozen=True)
class CaptureStateChanged:
    state: str


@dataclass(frozen=True)
class DraftChanged:
    text: str


@dataclass(frozen=True)
class ControlsConfigured:
    controls: list[dict]


@dataclass(frozen=True)
class PermissionRequested:
    request_id: str
    operation_id: str
    label: str
    arguments: dict
    effects: tuple[str, ...]
    origin: str
    explicit: bool
    preview_kind: str | None = None
    preview_title: str | None = None
    preview_content: str | None = None


FrontendCommand = (
    SubmitMessage
    | InterruptTurn
    | SelectModel
    | ApplyModuleSelections
    | StartCapture
    | FinishCapture
    | CancelCapture
    | InvokeControl
    | ResolvePermission
)

FrontendEvent = (
    IdentityConfigured
    | ModelsConfigured
    | ModulesConfigured
    | CaptureConfigured
    | UserMessage
    | AssistantText
    | StatusChanged
    | ToolActivityStarted
    | ToolActivityFinished
    | TurnFinished
    | CaptureStateChanged
    | DraftChanged
    | ControlsConfigured
    | PermissionRequested
)

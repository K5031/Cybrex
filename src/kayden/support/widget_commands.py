"""Commands handled locally by bundled widget attachments."""

from dataclasses import dataclass

from kayden.protocols.presentation import PresentationCommand


@dataclass(frozen=True)
class ApplyModuleSelections:
    selections: dict


@dataclass(frozen=True)
class InvokeControl:
    control_id: str
    value: object = None
    address: dict | None = None


WidgetCommand = PresentationCommand | ApplyModuleSelections | InvokeControl

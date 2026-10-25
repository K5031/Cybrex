"""Optional local builders; only their data registrations reach the runtime."""

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable

from kayden_runtime.permissions import OperationDefinition
from kayden_runtime import Contribution
from .protocols import Controls
from kayden.modules.tools_service.protocols import ToolProvider


CONTROL_KINDS = {"button", "toggle", "selection"}
CONTROL_PLACEMENTS = {"header", "composer", "menu"}


@dataclass(frozen=True)
class ControlContribution:
    """A generic user control owned and handled by its contributing module."""

    id: str
    label: str
    kind: str
    invoke: Callable[[object], object] = field(repr=False, compare=False)
    value: object = None
    enabled: bool = True
    icon: str | None = None
    placement: str = "header"
    options: tuple[dict, ...] = ()
    operation: OperationDefinition | None = field(
        default=None,
        repr=False,
        compare=False,
    )

    def __post_init__(self):
        if not isinstance(self.id, str) or "." not in self.id:
            raise ValueError("control contribution id must be a namespaced string")
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("control contribution label must be non-empty text")
        if self.kind not in CONTROL_KINDS:
            raise ValueError(f"unsupported control kind: {self.kind}")
        if self.placement not in CONTROL_PLACEMENTS:
            raise ValueError(f"unsupported control placement: {self.placement}")
        if not callable(self.invoke):
            raise TypeError("control contribution handler must be callable")
        if self.kind == "toggle" and not isinstance(self.value, bool):
            raise TypeError("toggle contribution value must be boolean")
        if self.operation is not None and not isinstance(
            self.operation,
            OperationDefinition,
        ):
            raise TypeError("control operation must be an OperationDefinition")

    def descriptor(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind,
            "value": self.value,
            "enabled": self.enabled,
            "icon": self.icon,
            "placement": self.placement,
            "options": [dict(option) for option in self.options],
        }

    def registration(self):
        from .serialization import application_errors
        def invoke(value=None):
            self.invoke(value)
        return Contribution(Controls, "controls", self.id, self.descriptor(),
                            {"invoke": application_errors(invoke)}, policies={
            "invoke": lambda args, kwargs: self.operation_for(kwargs),
        })

    def operation_for(self, arguments):
        if set(arguments) != {"value"}:
            raise ValueError("control arguments must contain only value")
        return self.operation or OperationDefinition(
            f"control.{self.id}", self.label
        )

@dataclass(frozen=True)
class ToolContribution:
    """A model-callable tool registered without exposing its provider."""

    id: str
    name: str
    schema: dict
    invoke: Callable[[dict], str] = field(repr=False, compare=False)
    operation: Callable[[dict], OperationDefinition] = field(
        repr=False,
        compare=False,
    )
    describe: Callable[[dict, str, object | None], str | None] = field(
        repr=False,
        compare=False,
    )

    def __post_init__(self):
        if not isinstance(self.id, str) or "." not in self.id:
            raise ValueError("tool contribution id must be namespaced text")
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("tool contribution name must be non-empty text")
        if not isinstance(self.schema, dict):
            raise TypeError("tool contribution schema must be a mapping")
        try:
            schema_name = self.schema["function"]["name"]
        except (KeyError, TypeError) as error:
            raise ValueError("tool contribution has an invalid schema") from error
        if schema_name != self.name:
            raise ValueError("tool contribution name must match its schema")
        if not all(callable(value) for value in (
            self.invoke,
            self.operation,
            self.describe,
        )):
            raise TypeError("tool contribution handlers must be callable")

    def descriptor(self) -> dict:
        return deepcopy(self.schema)

    def registration(self):
        from .events import ToolResult
        from .serialization import application_errors
        def describe(arguments, state, result=None):
            return self.describe(arguments, state, ToolResult(**result) if result else None)
        return Contribution(ToolProvider, "tools", self.id,
                            {"name": self.name, "schema": self.descriptor()}, {
            "execute": application_errors(lambda arguments: self.invoke(arguments), (ValueError, TypeError, KeyError)),
            "describe": describe,
        }, policies={"execute": lambda args, kwargs: self.operation(kwargs["arguments"])})

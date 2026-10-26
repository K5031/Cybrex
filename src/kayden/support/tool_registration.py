"""Optional tool registration functions for assistant-facing providers."""

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable

from kayden_runtime import Contribution, OperationDefinition

from kayden.protocols.events import ToolResult
from kayden.support.assistant_serialization import application_errors
from kayden.protocols.tools import ToolProvider


def default_operation(name: str, arguments: dict) -> OperationDefinition:
    label = " ".join(name.split("_")).capitalize() or "Tool operation"
    return OperationDefinition(id=f"tool.{name}", label=label)


def default_activity(name: str, arguments: dict, state: str,
                     result: ToolResult | None = None) -> str | None:
    return None


@dataclass(frozen=True)
class ToolContribution:
    """A model-callable tool registered without exposing its provider."""

    id: str
    name: str
    schema: dict
    invoke: Callable[[dict], str] = field(repr=False, compare=False)
    operation: Callable[[dict], OperationDefinition] = field(
        repr=False, compare=False,
    )
    describe: Callable[[dict, str, object | None], str | None] = field(
        repr=False, compare=False,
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
            self.invoke, self.operation, self.describe,
        )):
            raise TypeError("tool contribution handlers must be callable")

    def descriptor(self) -> dict:
        return deepcopy(self.schema)

    def registration(self):
        def describe(arguments, state, result=None):
            return self.describe(arguments, state, ToolResult(**result) if result else None)
        return Contribution(ToolProvider, "tools", self.id,
                            {"name": self.name, "schema": self.descriptor()}, {
            "execute": application_errors(lambda arguments: self.invoke(arguments),
                                           (ValueError, TypeError, KeyError)),
            "describe": describe,
        }, policies={"execute": lambda args, kwargs: self.operation(kwargs["arguments"])})


def tool_contributions(namespace: str, schemas: list[dict], execute,
                       *, operation=default_operation,
                       describe=default_activity):
    """Build registrations from explicit callbacks, without a module base class."""
    result = []
    for schema in schemas:
        name = schema["function"]["name"]
        result.append(ToolContribution(
            id=f"{namespace}.{name}", name=name, schema=schema,
            invoke=lambda arguments, key=name: execute(key, arguments),
            operation=lambda arguments, key=name: operation(key, arguments),
            describe=lambda arguments, state, result=None, key=name: describe(
                key, arguments, state, result,
            ),
        ).registration())
    return result

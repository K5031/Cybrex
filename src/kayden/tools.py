"""Public convenience for publishing Kayden model-callable tools."""

from kayden.protocols.tools import ToolProvider as ToolProvider
from kayden_runtime import ApplicationError, Contribution, OperationDefinition


def tool(id: str, schema: dict, execute, *, describe=None, operation=None) -> Contribution:
    """Build one ToolProvider contribution from a schema and handler.

    ``execute`` receives one arguments dict. ``describe`` optionally receives
    ``(arguments, state, result)``. ``operation`` may be an OperationDefinition
    or a function of arguments returning one.
    """
    if not callable(execute):
        raise TypeError("tool execute handler must be callable")
    if describe is not None and not callable(describe):
        raise TypeError("tool description handler must be callable")
    if operation is not None and not isinstance(operation, OperationDefinition) and not callable(operation):
        raise TypeError("tool operation must be an OperationDefinition or callable")
    if not isinstance(schema, dict) or schema.get("type") != "function":
        raise ValueError("tool schema must describe a function")
    function = schema.get("function")
    if not isinstance(function, dict) or not isinstance(function.get("name"), str) or not function["name"]:
        raise ValueError("tool schema requires a function name")
    name = function["name"]
    label = " ".join(name.split("_")).capitalize() or "Tool operation"

    def invoke(*, arguments):
        try:
            return execute(arguments)
        except (ValueError, TypeError, KeyError) as error:
            raise ApplicationError(str(error)) from None

    def activity(*, arguments, state, result=None):
        return describe(arguments, state, result) if describe else None

    def policy(_args, kwargs):
        if callable(operation):
            return operation(kwargs["arguments"])
        return operation or OperationDefinition(f"tool.{name}", label)

    return Contribution(ToolProvider, "tools", id, {"name": name, "schema": schema},
                        {"execute": invoke, "describe": activity},
                        policies={"execute": policy})

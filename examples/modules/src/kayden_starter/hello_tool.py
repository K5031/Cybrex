"""One model-callable tool using the published tool helper."""

from kayden.tools import ToolProvider, tool
from kayden_runtime import Offer


class Module:
    def offers(self):
        return (Offer(ToolProvider, {}),)

    def contributions(self):
        return (tool(
            "starter.greeting.hello_tool",
            {"type": "function", "function": {
                "name": "hello_person", "description": "Greet a person by name.",
                "parameters": {"type": "object", "properties": {
                    "name": {"type": "string"}}, "required": ["name"],
                    "additionalProperties": False},
            }},
            self.execute,
        ),)

    def execute(self, arguments):
        name = arguments.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name must be non-empty text")
        return f"Hello, {name}."

from datetime import datetime

from kayden_runtime import KaydenModule, offer
from kayden.protocols.tools import ToolProvider
from kayden.support.tool_registration import tool_contributions


class Module(KaydenModule):
    def offers(self):
        return (offer(ToolProvider, self),)

    def contributions(self):
        return tool_contributions(__name__, self.schemas(), self.execute,
                                  describe=self.describe_activity)

    def schemas(self) -> list[dict]:
        return [{
            "type": "function",
            "function": {
                "name": "current_time",
                "description": "Get the current local date, time, and UTC offset.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            },
        }]

    def describe_activity(self, name, arguments, state, result=None):
        if state == "running":
            return "Checking the time"
        if state == "failed":
            return "Couldn’t check the time"
        return "Checked the time"

    def execute(self, name: str, arguments: dict) -> str:
        if name != "current_time":
            raise ValueError(f"Unknown tool: {name}")
        if arguments:
            raise ValueError("current_time takes no arguments")
        return datetime.now().astimezone().isoformat(timespec="seconds")

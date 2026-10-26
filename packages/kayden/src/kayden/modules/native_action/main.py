import json
from typing import Callable, Iterator

from dataclasses import asdict
from kayden.support.assistant_serialization import inference_event
from kayden.protocols.events import (
    ActionEvent,
    CoreReasoningDelta,
    CoreTextDelta,
    CoreToolCall,
    CoreUsage,
    TextDelta,
    ToolFinished,
    ToolResult,
    ToolStarted,
    TurnRequest,
    UsageReported,
)
from kayden_runtime import KaydenModule, Requirement
from kayden.protocols.inference import Inference
from kayden.protocols.tools import ToolCatalog
from kayden.support.turn_registration import turn_offer
from kayden.support.logging import get_logger


class Module(KaydenModule):
    """Use the core's native function-calling protocol to run tools."""

    requirements = {"inference": Requirement(Inference), "tools": Requirement(ToolCatalog)}

    def offers(self):
        return (turn_offer(self.run, lambda: self._port),)

    def __init__(self, max_rounds: int = 8):
        self.max_rounds = max_rounds
        self.log = get_logger("Action")

    def run(
        self,
        turn: TurnRequest,
        runtime,
        should_interrupt: Callable[[], bool] | None = None,
    ) -> Iterator[ActionEvent]:
        if should_interrupt and should_interrupt():
            runtime.call("inference", "interrupt")
            return
        runtime = runtime.interruptible(should_interrupt)
        messages = list(turn.messages)
        schemas = runtime.call("tools", "schemas")
        if not runtime.call("inference", "configuration")["supports_tools"]:
            schemas = []

        for round_number in range(self.max_rounds + 1):
            if should_interrupt and should_interrupt():
                return

            content = ""
            reasoning = ""
            calls = []
            response = runtime.call("inference", "stream", messages=messages,
                                    tools=schemas or None)
            try:
                for data in response:
                    event = inference_event(data)
                    if isinstance(event, CoreTextDelta):
                        content += event.text
                        yield TextDelta(event.text)
                    elif isinstance(event, CoreReasoningDelta):
                        reasoning += event.text
                    elif isinstance(event, CoreToolCall):
                        calls.append(event)
                    elif isinstance(event, CoreUsage):
                        yield UsageReported(event.usage)
            finally:
                response.close()

            if should_interrupt and should_interrupt():
                return
            if not calls:
                return
            if round_number == self.max_rounds:
                yield TextDelta(" [tool limit reached]")
                return

            tool_calls = [
                {
                    "id": call.call_id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in calls
            ]
            assistant_message = {
                "role": "assistant",
                "content": content or None,
                "tool_calls": tool_calls,
            }
            if reasoning:
                assistant_message["reasoning_content"] = reasoning
            messages.append(assistant_message)

            for call in calls:
                if should_interrupt and should_interrupt():
                    return
                try:
                    arguments = json.loads(call.arguments)
                    if not isinstance(arguments, dict):
                        raise ValueError("tool arguments must be a JSON object")
                except (json.JSONDecodeError, ValueError, TypeError) as error:
                    result = ToolResult(f"Tool error: {error}", is_error=True)
                    arguments = {}
                else:
                    description = runtime.call("tools", "describe_activity",
                        name=call.name, arguments=arguments, state="running")
                    yield ToolStarted(
                        call.call_id,
                        call.name,
                        arguments,
                        description,
                    )
                    result = ToolResult(**runtime.call("tools", "execute",
                        name=call.name, arguments=arguments))

                state = "failed" if result.is_error else "finished"
                description = runtime.call("tools", "describe_activity",
                    name=call.name, arguments=arguments, state=state, result=asdict(result))
                yield ToolFinished(
                    call.call_id,
                    call.name,
                    result,
                    description,
                )
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.call_id,
                    "content": result.content,
                })

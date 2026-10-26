import unittest

from kayden.protocols.events import CoreTextDelta, CoreToolCall, TextDelta, ToolFinished, ToolStarted, TurnRequest
from kayden_runtime import KaydenModule, offer
from kayden.support.inference_registration import inference_offer
from kayden.protocols.tools import ToolProvider
from kayden.support.tool_registration import tool_contributions
from kayden.modules.native_action import Module as NativeAction
from kayden.modules.tools_service import Module as ToolService
from kayden.application.host import Runtime


class _EchoTool(KaydenModule):
    def offers(self):
        return (offer(ToolProvider, self),)

    def contributions(self):
        return tool_contributions(__name__, self.schemas(), self.execute,
                                  describe=self.describe_activity)

    def __init__(self):
        self.calls = []

    def schemas(self):
        return [{"type": "function", "function": {
            "name": "echo", "description": "Echo text",
            "parameters": {"type": "object", "properties": {"text": {"type": "string"}}},
        }}]

    def execute(self, name, arguments):
        self.calls.append((name, arguments))
        return arguments["text"]

    def describe_activity(self, name, arguments, state, result=None):
        return f"Echo {state}: {arguments.get('text', '')}".strip()


class _ScriptedCore(KaydenModule):
    def offers(self):
        return (inference_offer(self.stream, self.interrupt, lambda: None),)

    def __init__(self, *responses):
        self.responses = iter(responses)
        self.messages = []
        self.tools = []
        self.interrupted = False

    def stream(
        self,
        messages,
        tools=None,
        should_interrupt=None,
        max_output_tokens=None,
    ):
        self.messages.append(list(messages))
        self.tools.append(tools)
        yield from next(self.responses)

    def interrupt(self):
        self.interrupted = True


def _turn():
    return TurnRequest([
        {"role": "system", "content": "test"},
        {"role": "user", "content": "say hi"},
    ])


def _run(action, core, tools, should_interrupt=None):
    with Runtime({
        "action": action,
        "core": core,
        "tools": ToolService(),
        **{f"provider-{index}": tool for index, tool in enumerate(tools)},
    }) as host:
        return list(action.run(
            _turn(), host.communication.port("action"), should_interrupt=should_interrupt
        ))


class NativeActionTests(unittest.TestCase):
    def test_executes_tool_and_continues_model(self):
        core = _ScriptedCore(
            [CoreToolCall("call_1", "echo", '{"text": "hello"}')],
            [CoreTextDelta("hello")],
        )
        tool = _EchoTool()

        events = _run(NativeAction(), core, [tool])

        self.assertEqual("".join(e.text for e in events if isinstance(e, TextDelta)), "hello")
        self.assertEqual(tool.calls, [("echo", {"text": "hello"})])
        self.assertTrue(any(isinstance(e, ToolStarted) for e in events))
        self.assertTrue(any(isinstance(e, ToolFinished) for e in events))
        started = next(e for e in events if isinstance(e, ToolStarted))
        finished = next(e for e in events if isinstance(e, ToolFinished))
        self.assertEqual(started.description, "Echo running: hello…")
        self.assertEqual(finished.description, "Echo finished: hello")
        self.assertEqual(core.messages[1][-1], {
            "role": "tool", "tool_call_id": "call_1", "content": "hello",
        })

    def test_bad_arguments_are_returned_to_model_as_tool_error(self):
        core = _ScriptedCore(
            [CoreToolCall("call_1", "echo", "not json")],
            [CoreTextDelta("Could not run that.")],
        )
        tool = _EchoTool()

        events = _run(NativeAction(), core, [tool])

        self.assertEqual(tool.calls, [])
        self.assertTrue(any(isinstance(e, ToolFinished) and e.result.is_error for e in events))
        self.assertIn("Tool error:", core.messages[1][-1]["content"])

    def test_multiple_tool_calls_are_executed_before_next_model_request(self):
        core = _ScriptedCore(
            [CoreToolCall("call_1", "echo", '{"text": "one"}'),
             CoreToolCall("call_2", "echo", '{"text": "two"}')],
            [CoreTextDelta("done")],
        )
        tool = _EchoTool()

        events = _run(NativeAction(), core, [tool])

        self.assertEqual(tool.calls, [("echo", {"text": "one"}), ("echo", {"text": "two"})])
        self.assertEqual([e.call_id for e in events if isinstance(e, ToolStarted)], ["call_1", "call_2"])
        self.assertEqual(core.messages[1][-2:], [
            {"role": "tool", "tool_call_id": "call_1", "content": "one"},
            {"role": "tool", "tool_call_id": "call_2", "content": "two"},
        ])

    def test_tool_round_limit_stops_without_executing_an_extra_call(self):
        core = _ScriptedCore(
            [CoreToolCall("call_1", "echo", '{"text": "one"}')],
            [CoreToolCall("call_2", "echo", '{"text": "two"}')],
        )
        tool = _EchoTool()

        events = _run(NativeAction(max_rounds=1), core, [tool])

        self.assertEqual(tool.calls, [("echo", {"text": "one"})])
        self.assertEqual(len(core.messages), 2)
        self.assertEqual("".join(e.text for e in events if isinstance(e, TextDelta)), " [tool limit reached]")

    def test_interrupt_before_request_stops_the_core(self):
        core = _ScriptedCore([CoreTextDelta("should not appear")])

        events = _run(
            NativeAction(),
            core,
            [],
            should_interrupt=lambda: True,
        )

        self.assertEqual(events, [])
        self.assertTrue(core.interrupted)
        self.assertEqual(core.messages, [])

    def test_empty_tool_runtime_does_not_advertise_tools(self):
        core = _ScriptedCore([CoreTextDelta("ok")])

        events = _run(NativeAction(), core, [])

        self.assertEqual("".join(e.text for e in events if isinstance(e, TextDelta)), "ok")
        self.assertEqual(core.tools, [None])


if __name__ == "__main__":
    unittest.main()

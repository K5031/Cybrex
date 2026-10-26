import threading

from kayden.protocols.events import CoreTextDelta, CoreToolCall
from kayden.protocols.presentation import (
    AssistantText,
    DraftChanged,
    FinishCapture,
    StartCapture,
    SubmitMessage,
    TurnFinished,
    UserMessage,
)
from kayden_runtime import KaydenModule, Requirement, offer
from kayden.support.inference_registration import inference_offer
from kayden.protocols.tools import ToolProvider
from kayden.support.tool_registration import tool_contributions
from kayden.protocols.conversation import Conversation as ConversationProtocol, Controls
from kayden.support.conversation_attachments import (
    capture_offer, frontend_task, output_offer, presentation_composition_subscription, presentation_subscription,
)
from kayden.modules.native_action import Module as NativeAction
from kayden.modules.cloud_context import Module as CloudContext
from kayden.modules.continuity import Module as Continuity
from kayden.modules.tools_service import Module as Tools
from kayden.modules.conversation import Module as Conversation
from kayden.application.host import Runtime


class Core(KaydenModule):
    model = "test"
    reports_usage = True

    def offers(self):
        return (inference_offer(self.stream, self.interrupt, lambda: self.model,
                                reports_usage=self.reports_usage,
                                supports_tools=getattr(self, "supports_tools", True)),)

    def __init__(self):
        self.calls = 0

    def stream(self, messages, tools=None, should_interrupt=None, max_output_tokens=None):
        self.calls += 1
        if self.calls == 1:
            yield CoreToolCall("call", "echo", '{"text":"hello"}')
        else:
            yield CoreTextDelta("hello back")

    def interrupt(self):
        pass


class Tool(KaydenModule):
    def offers(self):
        return (offer(ToolProvider, self),)

    def contributions(self):
        return tool_contributions(__name__, self.schemas(), self.execute)

    def schemas(self):
        return [{"type": "function", "function": {
            "name": "echo", "parameters": {"type": "object"},
        }}]

    def execute(self, name, arguments):
        return arguments["text"]


class UI(KaydenModule):
    communication_mode = "dynamic"
    requirements = {"conversation": Requirement(ConversationProtocol),
                    "controls": Requirement(Controls, many=True)}
    host_services = frozenset({"apply_composition", "refresh_contributions"})

    def subscriptions(self):
        def connection():
            return getattr(self, "_connection", None)
        return (presentation_subscription(connection),
                presentation_composition_subscription(lambda: self._port, connection))

    def tasks(self):
        return (frontend_task(self._port, self.run, None,
                              lambda connection: setattr(self, "_connection", connection)),)

    def __init__(self):
        self.events = []

    def run(self, api):
        finished = threading.Event()

        def receive(event):
            self.events.append(event)
            if isinstance(event, TurnFinished):
                finished.set()
        unsubscribe = api.subscribe(receive)
        try:
            finished.clear()
            api.send(SubmitMessage("hello"))
            assert finished.wait(2), self.events
        finally:
            unsubscribe()


class Output(KaydenModule):
    def offers(self):
        return (output_offer(self.send, lambda message: None,
                             self.interrupt, self.flush),)

    def __init__(self):
        self.text = ""

    def send(self, text):
        self.text += text

    def interrupt(self):
        pass

    def flush(self):
        pass


def test_default_workflow_runs_with_arbitrary_instance_names(tmp_path):
    memory = Continuity(database_path=tmp_path / "memory.sqlite3")
    ui, first, second = UI(), Output(), Output()
    with Runtime({
        "window": ui, "intelligence": Core(), "budget": CloudContext(),
        "knowledge": memory, "agent": NativeAction(), "tool-service": Tools(),
        "echo-tool": Tool(), "conversation": Conversation(),
        "speakers": first, "log": second,
    }) as runtime:
        runtime.run()
        assert "".join(event.text for event in ui.events if isinstance(event, AssistantText)) == "hello back"
        assert first.text == second.text == "hello back"
        with runtime.communication.publication():
            assert memory.recent()[-1]["content"] == "hello back"


def test_consolidation_still_works_through_contract_clients(tmp_path):
    class Budget(CloudContext):
        def needs_compaction(self, view):
            return len(view.messages) > 2

        def retained_message_count(self, view):
            return 2

    class Consolidating(Core):
        def stream(self, messages, tools=None, should_interrupt=None, max_output_tokens=None):
            if tools is None:
                yield CoreTextDelta(
                    "<conversation_summary>Current conversation.</conversation_summary>"
                    "<long_term_memory>The user likes tests.</long_term_memory>"
                    "<historical_summary>Earlier weather discussion.</historical_summary>"
                )
            else:
                yield CoreTextDelta("retained answer")

    memory = Continuity(database_path=tmp_path / "memory.sqlite3")
    memory.append([
        {"role": "user", "content": "Earlier weather"},
        {"role": "assistant", "content": "It was rainy."},
        {"role": "user", "content": "Later"},
        {"role": "assistant", "content": "Fine"},
    ])
    with Runtime({"ui": UI(), "workflow": Conversation(), "core": Consolidating(),
                  "budget": Budget(), "memory": memory, "action": NativeAction(),
                  "tools": Tools()}) as runtime:
        runtime.run()
        with runtime.communication.publication():
            assert "user likes tests" in memory.view().long_term_memory
            assert "Earlier weather" in memory.recall("weather")


def test_workflow_can_be_replaced_while_the_ui_connection_stays_open(tmp_path):
    first_done, second_done, release_ui = threading.Event(), threading.Event(), threading.Event()
    errors = []

    class StayingUI(UI):
        def run(self, api):
            self.api = api
            current_user = None

            def receive(event):
                nonlocal current_user
                self.events.append(event)
                if isinstance(event, UserMessage):
                    current_user = event.text
                if isinstance(event, TurnFinished):
                    if current_user == "first":
                        first_done.set()
                    elif current_user == "second":
                        second_done.set()
            unsubscribe = api.subscribe(receive)
            try:
                api.send(SubmitMessage("first"))
                assert release_ui.wait(3)
            finally:
                unsubscribe()

    ui, old = StayingUI(), Conversation()
    memory = Continuity(database_path=tmp_path / "memory.sqlite3")
    with Runtime({"ui": ui, "workflow": old, "model": Core(), "context": CloudContext(),
                  "memory": memory, "action": NativeAction(), "tools": Tools(), "echo": Tool()}) as runtime:
        def replace():
            try:
                assert first_done.wait(2)
                replacement = Conversation()
                runtime.swap({"workflow": replacement})
                assert old.stopping.is_set()
                ui.api.send(SubmitMessage("second"))
                assert second_done.wait(2)
            except BaseException as error:
                errors.append(error)
            finally:
                release_ui.set()

        thread = threading.Thread(target=replace)
        thread.start()
        try:
            runtime.run()
        finally:
            release_ui.set()
            thread.join(3)
        assert not errors
        with runtime.communication.publication():
            assert [entry["content"] for entry in memory.recent() if entry["role"] == "user"] == ["first", "second"]


def test_manual_capture_still_creates_a_draft_without_submitting(tmp_path):
    class Capture(KaydenModule):
        capture_label = "Mic"

        def offers(self):
            return (capture_offer(self.capture_label, self.start_capture,
                                  self.finish_capture, self.cancel_capture),)

        def start_capture(self):
            pass

        def finish_capture(self):
            return "spoken draft"

        def cancel_capture(self):
            pass

    class CaptureUI(UI):
        def run(self, api):
            draft = threading.Event()

            def receive(event):
                self.events.append(event)
                if isinstance(event, DraftChanged):
                    draft.set()
            unsubscribe = api.subscribe(receive)
            try:
                api.send(StartCapture())
                api.send(FinishCapture())
                assert draft.wait(2)
            finally:
                unsubscribe()

    memory = Continuity(database_path=tmp_path / "memory.sqlite3")
    ui = CaptureUI()
    with Runtime({"ui": ui, "workflow": Conversation(), "core": Core(),
                  "context": CloudContext(), "memory": memory, "action": NativeAction(),
                  "tools": Tools(), "microphone": Capture()}) as runtime:
        runtime.run()
        with runtime.communication.publication():
            assert not memory.recent()
            assert any(isinstance(event, DraftChanged) and event.text == "spoken draft" for event in ui.events)


def test_text_only_inference_does_not_receive_tools(tmp_path):
    class TextCore(Core):
        reports_usage = False
        supports_tools = False

        def stream(self, messages, tools=None, should_interrupt=None, max_output_tokens=None):
            assert tools is None
            yield CoreTextDelta("local answer")

    class SelfCounting(CloudContext):
        usage_mode = "self"

    ui = UI()
    with Runtime({"ui": ui, "conversation": Conversation(), "core": TextCore(),
                  "context": SelfCounting(), "action": NativeAction(), "tools": Tools(),
                  "memory": Continuity(database_path=tmp_path / "memory.sqlite3")}) as runtime:
        runtime.run()
    assert any(isinstance(event, AssistantText) and event.text == "local answer" for event in ui.events)

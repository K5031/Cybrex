"""Conversation regressions exercised through the sole composition runtime."""

from copy import deepcopy
import queue
import threading
from unittest.mock import patch
from helpers import ControlModule, ControlConsumer, control_connection

import pytest

from kayden.support.control_registration import ControlContribution
from kayden.protocols.events import TextDelta, ToolFinished, ToolResult, ToolStarted, UsageReported
from kayden.application.frontend import (
    ApplyModuleSelections, InvokeControl, PermissionRequested, ResolvePermission,
    SelectModel, StatusChanged,
    SubmitMessage, ToolActivityFinished, ToolActivityStarted, TurnFinished,
)
from kayden_runtime import DataSubscription, KaydenModule, Requirement
from kayden.protocols.inference import Inference
from kayden.support.inference_registration import inference_offer
from kayden.support.context_registration import (
    context_offer, estimate_tokens, retained_message_count, within_token_budget,
)
from kayden.support.memory_registration import memory_offer
from kayden.protocols.memory_types import ConsolidationResult, MemoryView
from kayden.support.turn_registration import turn_offer
from kayden.protocols.tools import ToolCatalog
from kayden.protocols.conversation import Conversation as ConversationProtocol, Controls
from kayden.support.conversation_attachments import (
    frontend_task, input_task, output_offer, presentation_composition_subscription, presentation_subscription,
)
from kayden.modules.conversation import Module as Conversation
from kayden.modules.tools_service import Module as ToolService
from kayden.application.configuration import CompositionManager
from kayden.application.host import Runtime
from kayden_runtime.permissions import InvocationContext, OperationDefinition


class Core(KaydenModule):
    reports_usage = True

    def offers(self):
        return (inference_offer(
            self.stream, self.interrupt, lambda: self.model,
            available_models=self.available_models, select_model=self.select_model,
            reports_usage=self.reports_usage,
        ),)

    def __init__(self, model="old"):
        self.model, self.interruptions, self.stopped = model, 0, False

    def available_models(self):
        return [{"id": value, "name": value} for value in ("old", "new")]

    def select_model(self, model):
        if model not in {"old", "new"}:
            raise ValueError("unknown model")
        self.model = model

    def stream(self, messages, tools=None, should_interrupt=None, max_output_tokens=None):
        return iter(())

    def interrupt(self):
        self.interruptions += 1

    def stop(self):
        self.stopped = True


class Context(KaydenModule):
    usage_mode = "reported"
    keep_recent_messages = 12

    @property
    def requirements(self):
        return {"inference": Requirement(Inference, attributes={"usage": self.usage_mode})}

    def offers(self):
        return (context_offer(
            prepare=self.prepare, needs_compaction=self.needs_compaction,
            retained_message_count=self.retained_message_count,
            estimate_tokens=self.estimate_tokens, within_token_budget=self.within_token_budget,
            compacted=self.compacted, report_usage=self.report_usage, reset=self.reset,
            configuration=lambda: {
                "usage_mode": self.usage_mode, "keep_recent_messages": self.keep_recent_messages,
                "summary_target_tokens": None, "durable_memory_tokens": None,
                "historical_summary_tokens": None,
            },
        ),)

    def __init__(self):
        self.reported = []

    def prepare(self, view):
        return view.messages

    def report_usage(self, prompt_tokens):
        self.reported.append(prompt_tokens)

    def needs_compaction(self, view):
        return False

    def retained_message_count(self, view):
        return retained_message_count(view, self.keep_recent_messages)

    estimate_tokens = staticmethod(estimate_tokens)

    def within_token_budget(self, text, limit):
        return within_token_budget(self.estimate_tokens, text, limit)

    def compacted(self, view):
        pass

    def reset(self):
        pass


class Memory(KaydenModule):
    def offers(self):
        return (memory_offer(
            append=self.append, recall=self.recall, view=self.view,
            recent=self.recent, plan_compaction=self.plan_compaction,
            prepare_compaction=self.prepare_compaction,
            parse_compaction=self.parse_compaction,
            commit_compaction=self.commit_compaction,
        ),)

    def __init__(self, messages=()):
        self.messages, self.recorded, self.queries = deepcopy(list(messages)), [], []

    def append(self, messages):
        self.recorded.extend(messages)
        self.messages.extend(messages)

    def view(self):
        return MemoryView("", list(self.messages), "likes concise answers")

    def recall(self, query):
        self.queries.append(query)
        return ""

    def recent(self, limit=50):
        return self.messages[-limit:]

    def plan_compaction(self, keep_recent):
        return None

    def prepare_compaction(self, plan, summary_target_tokens=None,
                           memory_target_tokens=None, historical_target_tokens=None,
                           retry_reason=None):
        return []

    def parse_compaction(self, output):
        return ConsolidationResult(summary=output.strip())

    def commit_compaction(self, plan, result):
        return False


class Action(KaydenModule):
    requirements = {"inference": Requirement(Inference), "tools": Requirement(ToolCatalog)}

    def offers(self):
        return (turn_offer(self.run, lambda: self._port),)

    def __init__(self):
        self.calls = []

    def run(self, turn, runtime, should_interrupt=None):
        self.calls.append((turn, runtime))
        yield ToolStarted("one", "clock", {}, "Checking time…")
        yield ToolFinished("one", "clock", ToolResult("noon"), "Checked time")
        yield TextDelta("hello ")
        yield UsageReported({"prompt_tokens": 17})
        yield TextDelta("world")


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

    def __init__(self, script=None):
        self.script, self.events = script, []
        self.condition = threading.Condition()

    def wait_for(self, event_type, *, after=0, count=1):
        with self.condition:
            assert self.condition.wait_for(
                lambda: sum(isinstance(event, event_type) for event in self.events[after:]) >= count,
                timeout=2,
            ), self.events

    def run(self, api):
        def receive(event):
            with self.condition:
                self.events.append(event)
                self.condition.notify_all()
        unsubscribe = api.subscribe(receive)
        try:
            if self.script:
                self.script(self, api)
            else:
                baseline = len(self.events)
                api.send(SubmitMessage("question"))
                self.wait_for(TurnFinished, after=baseline)
        finally:
            unsubscribe()


def host_for(ui, **replacements):
    modules = {"ui": ui, "model": Core(), "context": Context(), "memory": Memory(),
               "action": Action(), "tools": ToolService(), "workflow": Conversation()}
    modules.update(replacements)
    return Runtime(modules)


def test_workflow_builds_context_and_persists_reply_without_recalling_each_turn():
    ui, memory, action, context = UI(), Memory([{"role": "assistant", "content": "earlier"}]), Action(), Context()
    with patch("kayden.modules.conversation.main.load_system_prompt", return_value="system"):
        with host_for(ui, memory=memory, action=action, context=context) as host:
            host.run()
            with host.communication.publication():
                assert memory.recorded == [{"role": "user", "content": "question"},
                                           {"role": "assistant", "content": "hello world"}]
                assert not memory.queries
                assert context.reported == [17]
                turn, port = action.calls[0]
                assert turn.messages == [
                    {"role": "system", "content": "system\n\nLong-term memory:\nlikes concise answers"},
                    {"role": "assistant", "content": "earlier"},
                    {"role": "user", "content": "question"},
                ]
                assert not hasattr(port, "modules")
                workflow = host.modules["workflow"]
                assert not any(hasattr(workflow, name) for name in ("api", "communication", "permissions", "swap_modules"))
    assert any(isinstance(event, ToolActivityStarted) for event in ui.events)
    assert any(isinstance(event, ToolActivityFinished) for event in ui.events)


def test_self_counting_context_does_not_accept_provider_usage():
    class SelfContext(Context):
        usage_mode = "self"
    core, context = Core(), SelfContext()
    core.reports_usage = False
    with host_for(UI(), model=core, context=context) as host:
        host.run()
        with host.communication.publication():
            assert context.reported == []


def test_model_selection_routes_through_workflow_contract():
    def select(ui, api):
        api.send(SelectModel("new"))
        assert any(isinstance(event, StatusChanged) and event.text == "Model: new" for event in ui.events)
    core = Core()
    with host_for(UI(select), model=core) as host:
        host.run()
        assert core.model == "new"


def test_permission_prompt_round_trips_through_conversation_protocol():
    result = []
    operation = OperationDefinition("test.confirm", "Confirm", default_decision="ask")

    def interact(ui, api):
        worker = threading.Thread(target=lambda: result.append(
            host.permissions.authorize(operation, {"target": "one"}, InvocationContext("model"))
        ))
        worker.start()
        try:
            ui.wait_for(PermissionRequested)
            prompt = next(event for event in ui.events if isinstance(event, PermissionRequested))
            assert prompt.arguments == {"target": "one"}
            api.send(ResolvePermission(prompt.request_id, True))
        finally:
            worker.join(1)
        assert not worker.is_alive()

    with host_for(UI(interact)) as host:
        host.run()
    assert result == [True]


def test_headless_module_consumes_conversation_updates_with_ordinary_subscription():
    finished = threading.Event()
    received = []

    class Observer(KaydenModule):
        communication_mode = "dynamic"
        requirements = {"conversation": Requirement(ConversationProtocol)}

        def subscriptions(self):
            def receive(envelope):
                received.append(envelope["payload"])
                if envelope["payload"]["type"] == "TurnFinished":
                    finished.set()
            return (DataSubscription("conversation", "updates", receive),)

    modules = {
        "observer": Observer(), "model": Core(), "context": Context(),
        "memory": Memory(), "action": Action(), "tools": ToolService(),
        "workflow": Conversation(),
    }
    with Runtime(modules) as host:
        port = host.communication.port("observer")
        port.call("conversation", "connect")
        port.call("conversation", "submit", message="question")
        assert finished.wait(2)
    assert any(item["type"] == "AssistantText" for item in received)


def test_new_submission_interrupts_then_queues_next_turn():
    started = threading.Event()

    class Interruptible(Action):
        def run(self, turn, runtime, should_interrupt=None):
            self.calls.append(turn)
            if len(self.calls) == 1:
                yield TextDelta("partial")
                started.set()
                assert _wait_for_cancel(should_interrupt)
            else:
                yield TextDelta("second reply")

    def interact(ui, api):
        api.send(SubmitMessage("first"))
        assert started.wait(1)
        with pytest.raises(RuntimeError, match="cannot change model"):
            api.send(SelectModel("new"))
        api.send(SubmitMessage("second"))
        ui.wait_for(TurnFinished, count=2)

    action, core, ui = Interruptible(), Core(), UI(interact)
    with host_for(ui, action=action, model=core) as host:
        host.run()
        with host.communication.publication():
            assert len(action.calls) == 2
            assert core.interruptions >= 1
    assert [event.interrupted for event in ui.events if isinstance(event, TurnFinished)] == [True, False]


def _wait_for_cancel(cancel):
    import time
    deadline = time.monotonic() + 2
    while not cancel() and time.monotonic() < deadline:
        threading.Event().wait(.001)
    return cancel()


class SpeechInput(KaydenModule):
    requirements = {"conversation": Requirement(ConversationProtocol, optional=True)}

    def tasks(self):
        return (input_task(self._port, self.get_input),)

    def __init__(self):
        self.values = queue.Queue()
        self.stopped = False

    def get_input(self):
        value = self.values.get()
        if value is None:
            raise EOFError
        return value

    def has_input(self):
        return not self.values.empty()

    def stop(self):
        self.stopped = True
        self.values.put(None)


class Output(KaydenModule):
    def offers(self):
        return (output_offer(self.send, lambda message: None,
                             self.interrupt, self.flush),)

    def __init__(self):
        self.events, self.stopped = [], False

    def send(self, text):
        self.events.append(("send", text))

    def flush(self):
        self.events.append(("flush", None))

    def interrupt(self):
        self.events.append(("interrupt", None))

    def stop(self):
        self.stopped = True


def test_voice_input_and_output_use_owned_tasks_and_mediated_requests():
    speech, output, memory = SpeechInput(), Output(), Memory()
    def listen(ui, api):
        speech.values.put("spoken question")
        ui.wait_for(TurnFinished)
    with host_for(UI(listen), microphone=speech, speech=output, memory=memory) as host:
        host.run()
        with host.communication.publication():
            assert memory.recorded[0] == {"role": "user", "content": "spoken question"}
            assert output.events == [("interrupt", None), ("send", "hello "),
                                     ("send", "world"), ("flush", None)]
    assert speech.stopped and output.stopped


def test_continuous_input_worker_moves_to_replacement():
    old, new, memory = SpeechInput(), SpeechInput(), Memory()
    def listen(ui, api):
        new.values.put("new microphone")
        ui.wait_for(TurnFinished)
    with host_for(UI(listen), microphone=old, memory=memory) as host:
        host.swap({"microphone": new})
        assert old.stopped
        host.run()
        with host.communication.publication():
            assert memory.recorded[0]["content"] == "new microphone"


def test_ui_can_disable_all_auxiliary_outputs_without_stopping_workflow():
    first, second = Output(), Output()
    def disable(ui, api):
        api.send(ApplyModuleSelections({"speaker": [], "console": []}))
        api.send(SubmitMessage("still works"))
        ui.wait_for(TurnFinished)
    with host_for(UI(disable), speaker=first, console=second) as host:
        host.manager = CompositionManager({
            "speaker": {"package": "kayden.sherpa_tts"},
            "console": {"package": "kayden.terminal_output"},
        })
        host.run()
        assert "speaker" not in host.modules and "console" not in host.modules
        assert first.stopped and second.stopped
        assert host.modules["workflow"].is_running


def test_ui_connections_can_detach_and_reattach_without_owning_host():
    ui = UI(lambda ui, api: None)
    with host_for(ui) as host:
        host.run()
        assert host.modules["workflow"].is_running
        assert ui._connection is None
        host.run()
        assert host.modules["workflow"].is_running
        assert ui._connection is None


def test_swap_waits_for_whole_turn_before_stopping_inference():
    started, release, swapped = threading.Event(), threading.Event(), threading.Event()
    errors = []

    class Blocking(Action):
        def run(self, turn, runtime, should_interrupt=None):
            started.set()
            assert release.wait(2)
            yield TextDelta("done")

    old, new = Core(), Core("new")
    def interact(ui, api):
        def replace():
            try:
                assert started.wait(1)
                host.swap({"model": new})
                swapped.set()
            except BaseException as error:
                errors.append(error)
        thread = threading.Thread(target=replace)
        api.send(SubmitMessage("question"))
        thread.start()
        try:
            assert started.wait(1)
            assert not swapped.wait(.05)
            assert not old.stopped
            release.set()
            ui.wait_for(TurnFinished)
            assert swapped.wait(1)
        finally:
            release.set()
            thread.join(2)
    with host_for(UI(interact), model=old, action=Blocking()) as host:
        host.run()
        assert host.modules["model"] is new and old.stopped
    assert not errors


def test_swap_waits_for_contributed_control_handler():
    started, release, swapped = threading.Event(), threading.Event(), threading.Event()
    class Controls(ControlModule):
        def __init__(self):
            self.stopped = False
        def contributions(self):
            def invoke(value):
                started.set()
                assert release.wait(2)
            return [ControlContribution("test.blocking", "Block", "button", invoke).registration()]
        def stop(self):
            self.stopped = True
    old, new, errors = Controls(), Controls(), []
    with Runtime({"controls": old, "control-client": ControlConsumer()}) as host:
        connection = control_connection(host)
        connection.send(InvokeControl("controls/test.blocking"))
        assert started.wait(1)
        def replace():
            try:
                host.swap({"controls": new})
                swapped.set()
            except BaseException as error:
                errors.append(error)
        thread = threading.Thread(target=replace)
        thread.start()
        try:
            assert not swapped.wait(.05)
            assert not old.stopped
            release.set()
            assert swapped.wait(1)
        finally:
            release.set()
            thread.join(2)
        assert old.stopped
    assert not errors

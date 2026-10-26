import queue
import threading
from contextlib import closing

from kayden.config import load_system_prompt
from kayden.protocols.events import (
    CoreTextDelta,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnRequest,
    UsageReported,
)
from kayden.application.frontend import (
    AssistantText,
    CancelCapture,
    CaptureConfigured,
    CaptureStateChanged,
    ControlsConfigured,
    DraftChanged,
    FinishCapture,
    IdentityConfigured,
    InterruptTurn,
    ModelsConfigured,
    ModulesConfigured,
    PermissionRequested,
    ResolvePermission,
    SelectModel,
    StartCapture,
    StatusChanged,
    SubmitMessage,
    ToolActivityFinished,
    ToolActivityStarted,
    TurnFinished,
    UserMessage,
)
from kayden.support.logging import get_logger
from kayden.protocols.inference import Inference as INFERENCE
from kayden.protocols.memory import Memory as MEMORY
from kayden.protocols.context import Context as CONTEXT
from kayden.protocols.turn import Turn as TURN
from kayden.protocols.conversation import Capture as CAPTURE, Output as OUTPUT, Conversation, Controls
from kayden_runtime import CompositionSubscription, Diagnostics, PermissionPrompt, Requirement
from .clients import Client
from kayden.support.assistant_serialization import Publisher, application_errors, presentation_event


log = get_logger("Application")
_STOP = object()

def _build_turn(system_prompt, context, memories, user_input):
    if memories:
        system_prompt += f"\n\nLong-term memory:\n{memories}"
    return TurnRequest(messages=[
        {"role": "system", "content": system_prompt},
        *context,
        {"role": "user", "content": user_input},
    ])


def _restore_transcript(frontend, memory):
    open_turn = False
    for message in memory.recent(50):
        role = message.get("role")
        content = message.get("content")
        if not isinstance(content, str):
            continue
        if role == "user":
            if open_turn:
                frontend._publish(TurnFinished(interrupted=True))
            frontend._publish(UserMessage(content))
            open_turn = True
        elif role == "assistant":
            frontend._publish(AssistantText(content))
            frontend._publish(TurnFinished())
            open_turn = False
    if open_turn:
        frontend._publish(TurnFinished(interrupted=True))


def _compact_context(
    context,
    memory,
    core,
    frontend,
    interrupted,
    finished_status="Ready",
):
    if interrupted.is_set():
        return
    view = memory.view()
    if not context.needs_compaction(view):
        return
    retention = getattr(context, "retained_message_count", None)
    keep_recent = (
        retention(view)
        if retention
        else min(len(view.messages), max(2, int(context.keep_recent_messages)))
    )
    plan = memory.plan_compaction(keep_recent)
    if plan is None:
        return

    frontend._publish(StatusChanged("[context] consolidating memory"))
    summary_target = getattr(context, "summary_target_tokens", None)
    memory_target = getattr(context, "durable_memory_tokens", None)
    historical_target = getattr(context, "historical_summary_tokens", None)
    consolidation_output_tokens = max(
        512,
        sum(
            limit
            for limit in (summary_target, memory_target, historical_target)
            if isinstance(limit, int) and limit > 0
        ) + 256,
    )
    failed_markers = ("[request failed", "[api error", "[connection dropped")
    result = None
    retry_reason = None
    for attempt in range(2):
        output = ""
        request = memory.prepare_compaction(
            plan,
            summary_target,
            memory_target,
            historical_target,
            retry_reason,
        )
        try:
            for event in core.stream(
                request,
                tools=None,
                should_interrupt=interrupted.is_set,
                max_output_tokens=consolidation_output_tokens,
            ):
                if isinstance(event, CoreTextDelta):
                    output += event.text
        except Exception:
            log.exception("Memory consolidation failed")
            break

        if interrupted.is_set() or output.lower().startswith(failed_markers):
            break
        try:
            candidate = memory.parse_compaction(output)
        except (TypeError, ValueError) as error:
            retry_reason = str(error)
            log.warning("Rejected memory consolidation: %s", retry_reason)
            continue

        problems = []
        if not context.within_token_budget(candidate.summary, summary_target):
            problems.append(f"conversation summary exceeds {summary_target} tokens")
        if (
            candidate.memory is not None
            and not context.within_token_budget(candidate.memory, memory_target)
        ):
            problems.append(f"long-term memory exceeds {memory_target} tokens")
        if (
            candidate.historical_summary is not None
            and not context.within_token_budget(
                candidate.historical_summary, historical_target
            )
        ):
            problems.append(
                f"historical summary exceeds {historical_target} tokens"
            )
        if problems:
            retry_reason = "; ".join(problems)
            log.warning("Rejected memory consolidation: %s", retry_reason)
            continue
        result = candidate
        break

    if not interrupted.is_set() and result is not None:
        if memory.commit_compaction(plan, result):
            context.compacted(memory.view())
            log.info(
                "consolidated memory into %d summary, %d memory, and %d "
                "historical characters",
                len(result.summary),
                len(result.memory or ""),
                len(result.historical_summary or ""),
            )
    frontend._publish(StatusChanged(finished_status))


class Module:
    """The default conversation workflow, assembled through capability contracts."""

    requirements = {
        "core": Requirement(INFERENCE),
        "context": Requirement(CONTEXT),
        "memory": Requirement(MEMORY),
        "action": Requirement(TURN),
        "input": Requirement(CAPTURE, optional=True),
        "output": Requirement(OUTPUT, many=True),
        "controls": Requirement(Controls, many=True),
    }
    host_services = frozenset({"setting", "catalog"})
    communication_mode = "dynamic"

    def subscriptions(self):
        def changed(_event):
            frontend = self._current_frontend()
            if frontend:
                self._configure_models(frontend)
                self._configure_modules(frontend)
                self._refresh_controls(frontend)
                capture = self._optional("input")
                if capture:
                    self._configure_capture(frontend, capture)
                else:
                    frontend._publish(CaptureConfigured(False))
        return (CompositionSubscription(changed),)

    def __init__(self):
        self._port = None
        self.system_prompt = load_system_prompt()
        self.pending = queue.Queue()
        self.busy = threading.Event()
        self._dequeued = threading.Event()
        self.interrupted = threading.Event()
        self.stopping = threading.Event()
        self.capture_busy = threading.Event()
        self.capture_threads = []
        self._started = False
        self._frontend = None
        self._frontend_condition = threading.Condition()
        self._idle_condition = threading.Condition()
        self._prompt_lock = threading.Lock()
        self._prompt_gate = threading.Lock()
        self._prompts = {}

    def offers(self):
        from kayden_runtime import offer
        return (offer(Conversation, self, handlers={
            "command": application_errors(lambda command: self.command(presentation_event(command, command=True))),
            "connect": application_errors(self.connect),
        }), offer(PermissionPrompt, None, handlers={"ask": self.ask_permission}),
            offer(Diagnostics, None, handlers={"report": self.report_diagnostic}))

    def attach(self, port):
        self._port = port

    def _optional(self, name):
        return Client(self._port, name) if self._port.available(name) else None

    def activate(self):
        self._started = True

    def tasks(self):
        from kayden_runtime import Task
        return (Task(self._worker),)

    def can_detach(self):
        return (not self.busy.is_set() and not self._dequeued.is_set()
                and self.pending.empty() and not self.capture_busy.is_set())

    def cancel(self):
        self.stopping.set()
        self.interrupted.set()
        self.pending.put(_STOP)
        with self._prompt_lock:
            for event, _state in self._prompts.values():
                event.set()
        with self._frontend_condition:
            self._frontend_condition.notify_all()
        with self._idle_condition:
            self._idle_condition.notify_all()

    def command(self, command):
        self._handle_frontend_command(command)

    def connect(self):
        with self._frontend_condition:
            if self._frontend is not None:
                return
            connection = Publisher(self._port)
            self._frontend = connection
            self._frontend_condition.notify_all()
        self._configure_frontend(connection)

    def disconnect(self):
        with self._frontend_condition:
            self._frontend = None
            self._frontend_condition.notify_all()
        with self._prompt_lock:
            for event, _state in self._prompts.values():
                event.set()

    def ask_permission(self, prompt):
        with self._prompt_gate:
            return self._ask_permission(prompt)

    def _ask_permission(self, prompt):
        with self._frontend_condition:
            frontend = self._frontend
        if frontend is None or self.stopping.is_set():
            return False
        event, state = threading.Event(), {"allow": False}
        with self._prompt_lock:
            self._prompts[prompt["request_id"]] = (event, state)
        try:
            frontend._publish(PermissionRequested(
                prompt["request_id"], prompt["operation_id"], prompt["label"],
                prompt["arguments"], tuple(prompt["effects"]), prompt["origin"],
                prompt["explicit"], prompt["preview_kind"],
                prompt["preview_title"], prompt["preview_content"],
            ))
            while not event.wait(.1):
                if self.stopping.is_set() or self._current_frontend() is None:
                    return False
            return state["allow"] and not self.stopping.is_set()
        finally:
            with self._prompt_lock:
                self._prompts.pop(prompt["request_id"], None)

    def resolve_permission(self, request_id, allow):
        if not isinstance(allow, bool):
            raise TypeError("permission response must be boolean")
        with self._prompt_lock:
            if request_id not in self._prompts:
                raise ValueError("permission request is no longer active")
            event, state = self._prompts[request_id]
            state["allow"] = allow
            event.set()

    def report_diagnostic(self, message):
        frontend = self._current_frontend()
        if frontend is not None:
            frontend._publish(StatusChanged(message))

    @property
    def is_running(self):
        return self._started and not self.stopping.is_set()

    def _current_frontend(self):
        with self._frontend_condition:
            return self._frontend

    def _wait_for_frontend(self):
        with self._frontend_condition:
            while self._frontend is None and not self.stopping.is_set():
                self._frontend_condition.wait()
            return self._frontend

    def wait_until_idle(self):
        with self._idle_condition:
            while self.busy.is_set() and not self.stopping.is_set():
                self._idle_condition.wait()

    def _handle_frontend_command(self, command):
        if isinstance(command, SubmitMessage):
            self.submit(command.text)
        elif isinstance(command, InterruptTurn):
            self.interrupt()
        elif isinstance(command, SelectModel):
            self.select_model(command.model)
        elif isinstance(command, StartCapture):
            self.start_capture()
        elif isinstance(command, FinishCapture):
            self.finish_capture()
        elif isinstance(command, CancelCapture):
            self.cancel_capture()
        elif isinstance(command, ResolvePermission):
            self.resolve_permission(command.request_id, command.allow)
        else:
            raise TypeError(f"unsupported frontend command: {type(command).__name__}")

    def _configure_frontend(self, frontend):
        memory = Client(self._port, "memory")
        frontend._publish(IdentityConfigured(
            self._port.host("setting", "assistant_name", "Kayden")
        ))

        self._configure_models(frontend)
        self._configure_modules(frontend)

        _restore_transcript(frontend, memory)

        speech_input = self._optional("input")
        if speech_input:
            self._configure_capture(frontend, speech_input)
        else:
            frontend._publish(CaptureConfigured(False))
        self._refresh_controls(frontend)

    def _refresh_controls(self, frontend=None):
        frontend = frontend or self._current_frontend()
        if frontend:
            frontend._publish(ControlsConfigured([
                {**item["descriptor"], "id": item["id"], "address": item}
                for item in self._port.discover("controls", "controls")
            ]))

    def _configure_models(self, frontend):
        core = Client(self._port, "core")
        model_name = (
            getattr(core, "model", None)
            or getattr(core, "model_path", "unknown")
        )
        available_models = getattr(core, "available_models", lambda: [])()
        if available_models:
            frontend._publish(ModelsConfigured(available_models, model_name))
        frontend._publish(StatusChanged(f"Model: {model_name}"))

    def _configure_modules(self, frontend):
        frontend._publish(ModulesConfigured(self._port.host("catalog")))

    def _configure_capture(self, frontend, speech_input):
        frontend._publish(CaptureConfigured(True, speech_input.capture_label))

    def select_model(self, model):
        if self.busy.is_set():
            raise RuntimeError("cannot change model while a response is active")
        core = Client(self._port, "core")
        core.select_model(model)
        frontend = self._current_frontend()
        if frontend:
            frontend._publish(StatusChanged(f"Model: {core.model}"))

    def interrupt(self):
        if not self.busy.is_set():
            return
        self.interrupted.set()
        Client(self._port, "core").interrupt()
        speech_output = self._optional("output")
        if speech_output:
            speech_output.interrupt()

    def submit(self, message, interrupt_active=True):
        if not isinstance(message, str) or not message.strip():
            return
        if self.busy.is_set() and interrupt_active:
            self.interrupt()
        self.pending.put(message.strip())

    def start_capture(self):
        speech_input = self._optional("input")
        frontend = self._current_frontend()
        if (
            speech_input is None
            or frontend is None
            or self.stopping.is_set()
            or self.capture_busy.is_set()
        ):
            return
        if self.busy.is_set():
            self.interrupt()
        try:
            speech_input.start_capture()
        except Exception as error:
            log.exception("Input capture failed to start")
            frontend._publish(StatusChanged(f"[error] {error}"))
            frontend._publish(CaptureStateChanged("idle"))
            return
        frontend._publish(CaptureStateChanged("recording"))

    def finish_capture(self):
        speech_input = self._optional("input")
        frontend = self._current_frontend()
        if (
            speech_input is None
            or frontend is None
            or self.stopping.is_set()
            or self.capture_busy.is_set()
        ):
            return
        self.capture_busy.set()
        frontend._publish(CaptureStateChanged("transcribing"))

        def transcribe():
            try:
                text = speech_input.finish_capture()
                if text and not self.stopping.is_set():
                    frontend._publish(DraftChanged(text))
                elif not self.stopping.is_set():
                    frontend._publish(StatusChanged("[voice] No speech detected"))
            except Exception as error:
                if not self.stopping.is_set():
                    log.exception("Input transcription failed")
                    frontend._publish(StatusChanged(f"[error] {error}"))
            finally:
                self.capture_busy.clear()
                if not self.stopping.is_set():
                    frontend._publish(CaptureStateChanged("idle"))

        thread = threading.Thread(
            target=transcribe,
            name="kayden-input-transcription",
            daemon=True,
        )
        self.capture_threads.append(thread)
        thread.start()

    def cancel_capture(self):
        speech_input = self._optional("input")
        if speech_input is None or self.capture_busy.is_set():
            return
        try:
            speech_input.cancel_capture()
        except Exception:
            log.exception("Input capture failed to cancel")
        frontend = self._current_frontend()
        if frontend:
            frontend._publish(CaptureStateChanged("idle"))

    def _process_turn(self, user_input, frontend):
        core = Client(self._port, "core")
        context = Client(self._port, "context")
        memory = Client(self._port, "memory")
        action = Client(self._port, "action")
        speech_output = self._optional("output")
        report_usage = getattr(context, "usage_mode", None) == "reported"

        self.interrupted.clear()
        if self.stopping.is_set():
            self.interrupted.set()
            return
        frontend._publish(UserMessage(user_input))
        if speech_output:
            speech_output.interrupt()

        _compact_context(
            context,
            memory,
            core,
            frontend,
            self.interrupted,
            "Thinking…",
        )
        memory_view = memory.view()
        prior_context = context.prepare(memory_view)
        memory.append([{"role": "user", "content": user_input}])
        memories = memory_view.long_term_memory
        turn = _build_turn(self.system_prompt, prior_context, memories, user_input)
        reply = ""
        prompt_tokens = None

        with closing(action.run(turn, should_interrupt=self.interrupted.is_set)) as events:
            for event in events:
                if isinstance(event, TextDelta):
                    frontend._publish(AssistantText(event.text))
                    if speech_output:
                        speech_output.send(event.text)
                    reply += event.text
                elif isinstance(event, ToolStarted):
                    frontend._publish(ToolActivityStarted(
                        event.call_id,
                        event.name,
                        event.arguments,
                        event.description,
                    ))
                elif isinstance(event, ToolFinished):
                    frontend._publish(ToolActivityFinished(
                        event.call_id,
                        event.name,
                        event.result,
                        event.description,
                    ))
                elif isinstance(event, UsageReported):
                    reported = event.usage.get("prompt_tokens")
                    if isinstance(reported, int):
                        prompt_tokens = reported

        was_interrupted = self.interrupted.is_set()
        if speech_output:
            if was_interrupted:
                speech_output.interrupt()
            else:
                speech_output.flush()
        frontend._publish(TurnFinished(was_interrupted))

        if report_usage and isinstance(prompt_tokens, int):
            context.report_usage(prompt_tokens)
        if reply or not was_interrupted:
            memory.append([{"role": "assistant", "content": reply}])
        _compact_context(context, memory, core, frontend, self.interrupted)

    def _worker(self):
        while not self.stopping.is_set():
            user_input = self.pending.get()
            if user_input is _STOP:
                return
            self._dequeued.set()
            frontend = self._wait_for_frontend()
            if frontend is None:
                return
            with self._port.activity():
                self.busy.set()
                try:
                    self._process_turn(user_input, frontend)
                except Exception as error:
                    log.exception("Turn failed")
                    frontend._publish(StatusChanged(f"[error] {error}"))
                    frontend._publish(TurnFinished(self.interrupted.is_set()))
                finally:
                    self._dequeued.clear()
                    self.busy.clear()
                    self.interrupted.clear()
                    with self._idle_condition:
                        self._idle_condition.notify_all()

    def stop(self):
        self.cancel()
        for thread in self.capture_threads:
            thread.join(timeout=2)

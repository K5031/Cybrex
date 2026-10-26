"""Optional functions for connecting assistant inputs, outputs, and UIs."""

import logging
import threading

from kayden_runtime import ApplicationError, CompositionSubscription, DataSubscription, Task, offer

from kayden.protocols.presentation import StatusChanged
from kayden.support.widget_commands import ApplyModuleSelections, InvokeControl
from .widget_session import WidgetSession
from kayden.protocols.conversation import Capture, Output
from .assistant_serialization import application_errors, presentation_data, presentation_event


log = logging.getLogger(__name__)


def input_task(port, get_input):
    def produce():
        while True:
            try:
                text = get_input()
                if text and port.available("conversation"):
                    port.call("conversation", "submit", message=text, interrupt_active=False)
            except (EOFError, RuntimeError):
                return
    return Task(produce)


def capture_offer(label, start, finish, cancel):
    return offer(Capture, None, handlers={
        "capture_label": lambda: label,
        "start_capture": application_errors(start),
        "finish_capture": application_errors(finish),
        "cancel_capture": application_errors(cancel),
    })


def output_offer(send, status, interrupt, flush):
    return offer(Output, None, handlers={
        "send": lambda token: send(token),
        "status": lambda message: status(message),
        "interrupt": interrupt,
        "flush": flush,
    })


def presentation_subscription(connection):
    def receive(envelope):
        current = connection()
        if current is not None:
            try:
                event = presentation_event(envelope["payload"])
            except (KeyError, TypeError, ValueError) as error:
                # Presentation is an extensible protocol payload. A widget only
                # consumes the variants it understands; later updates must live.
                log.warning("Ignored unsupported presentation update %r: %s",
                            envelope.get("payload", {}).get("type"), error)
                return
            current._publish(event)
    return DataSubscription("conversation", "updates", receive)


def presentation_composition_subscription(get_port, connection):
    def changed(_event):
        port = get_port()
        if connection() is not None and port.available("conversation"):
            port.call("conversation", "connect")
    return CompositionSubscription(changed)


def frontend_task(port, run, stop, connection_changed):
    def attached():
        def dispatch(command):
            if isinstance(command, InvokeControl):
                def invoke():
                    try:
                        if command.address is None or command.address.get("id") != command.control_id:
                            raise PermissionError("control is not from this module's displayed snapshot")
                        port.invoke_user_action("controls", command.address, "invoke", value=command.value)
                        port.host("refresh_contributions")
                    except Exception as error:
                        connection._publish(StatusChanged(f"[error] {error}"))
                threading.Thread(target=invoke, daemon=True).start()
            elif isinstance(command, ApplyModuleSelections):
                port.host("apply_composition", command.selections)
            else:
                try:
                    port.call("conversation", "command", command=presentation_data(command))
                except ApplicationError as error:
                    raise RuntimeError(error.payload) from None
        connection = WidgetSession(dispatch)
        connection_changed(connection)
        try:
            port.call("conversation", "connect")
            run(connection)
        finally:
            try:
                try:
                    port.call("conversation", "disconnect")
                except RuntimeError:
                    pass
            finally:
                connection._close()
                connection_changed(None)
    return Task(attached, main_thread=True, stop=stop)

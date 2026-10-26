"""Local event replay for a widget attachment; no runtime-owned connection."""

from dataclasses import replace
import threading
from typing import Callable

from kayden.protocols.presentation import ControlsConfigured, PresentationEvent
from kayden.support.widget_commands import InvokeControl, WidgetCommand


class WidgetSession:
    """Translate a widget's local command/event interface at its module boundary."""

    def __init__(self, command_handler: Callable[[WidgetCommand], None]):
        self._command_handler = command_handler
        self._listener = None
        self._pending = []
        self._lock = threading.RLock()
        self._closed = False
        self._controls = {}

    def send(self, command: WidgetCommand) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("widget session is closed")
            if isinstance(command, InvokeControl) and command.address is None:
                command = replace(command, address=self._controls.get(command.control_id))
        self._command_handler(command)

    def subscribe(
        self,
        listener: Callable[[PresentationEvent], None],
    ) -> Callable[[], None]:
        if not callable(listener):
            raise TypeError("widget event listener must be callable")
        with self._lock:
            if self._closed:
                raise RuntimeError("widget session is closed")
            if self._listener is not None:
                raise RuntimeError("widget session already has a subscriber")
            self._listener = listener
            pending = self._pending
            self._pending = []
        for event in pending:
            listener(event)

        def unsubscribe():
            with self._lock:
                if self._listener is listener:
                    self._listener = None

        return unsubscribe

    def _publish(self, event: PresentationEvent) -> None:
        with self._lock:
            if self._closed:
                return
            if isinstance(event, ControlsConfigured):
                self._controls = {item["id"]: item.get("address") for item in event.controls}
            listener = self._listener
            if listener is None:
                self._pending.append(event)
                return
        listener(event)

    def _close(self) -> None:
        with self._lock:
            self._closed = True
            self._listener = None
            self._pending = []

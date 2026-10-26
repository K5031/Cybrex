"""Optional conversion for the default turn stream protocol."""

from kayden_runtime import current_context, offer
from kayden.protocols.events import TurnRequest
from kayden.support.assistant_serialization import stream_data
from kayden.protocols.turn import Turn


def turn_offer(run, get_port):
    def events(messages):
        token = current_context().cancellation
        iterator = run(TurnRequest(messages), get_port(), should_interrupt=token.cancelled)
        try:
            for event in iterator:
                yield stream_data(event)
        finally:
            close = getattr(iterator, "close", None)
            if close:
                close()
    return offer(Turn, None, handlers={"run": events})

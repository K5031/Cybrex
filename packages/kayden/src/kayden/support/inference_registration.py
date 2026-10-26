"""Optional conversion between inference implementations and their data protocol."""

from kayden_runtime import current_context, offer
from kayden.support.assistant_serialization import application_errors, stream_data
from kayden.protocols.inference import Inference


def available_model(model, display_name=None):
    if not isinstance(model, str) or not model:
        return []
    return [{"id": model, "name": display_name or model}]


def select_available_model(model, current):
    if model != current:
        raise ValueError(f"model '{model}' is unavailable")


def inference_offer(stream, interrupt, get_model, *, get_display_name=None,
                    get_model_path=None, available_models=None, select_model=None,
                    reports_usage=False, supports_tools=True):
    available_models = available_models or (
        lambda: available_model(get_model(), get_display_name() if get_display_name else None)
    )
    select_model = select_model or (lambda model: select_available_model(model, get_model()))

    def configuration():
        return {
            "model": get_model(),
            "model_path": get_model_path() if get_model_path else None,
            "reports_usage": reports_usage,
            "supports_tools": supports_tools,
        }

    def events(messages, tools=None, max_output_tokens=None):
        token = current_context().cancellation
        iterator = stream(messages, tools=tools, should_interrupt=token.cancelled,
                          max_output_tokens=max_output_tokens)
        try:
            for event in iterator:
                yield stream_data(event)
        finally:
            close = getattr(iterator, "close", None)
            if close:
                close()
    return offer(Inference, None, attributes={
        "usage": "reported" if reports_usage else "self",
    }, handlers={
        "stream": events,
        "interrupt": interrupt,
        "available_models": available_models,
        "select_model": application_errors(select_model),
        "configuration": configuration,
    })

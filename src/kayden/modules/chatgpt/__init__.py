"""Load implementation only when its factory is requested."""
__all__ = ["Module"]


def __getattr__(name):
    if name == "Module":
        from .main import Module
        return Module
    raise AttributeError(name)

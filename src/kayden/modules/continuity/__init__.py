__all__ = ["ContinuityStore", "Module"]


def __getattr__(name):
    if name == "Module":
        from .main import Module
        return Module
    if name == "ContinuityStore":
        from .store import ContinuityStore
        return ContinuityStore
    raise AttributeError(name)

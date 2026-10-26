"""Application bootstrap around the neutral, category-independent host."""

from kayden_runtime import Runtime as HostRuntime


class Runtime(HostRuntime):
    @classmethod
    def from_config(cls, values=None):
        from kayden.application.configuration import load_runtime
        return load_runtime(values)

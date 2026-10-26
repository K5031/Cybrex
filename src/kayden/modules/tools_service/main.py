"""Aggregate discoverable tools without owning any contributing modules."""

import logging

from kayden.protocols.tools import ToolCatalog, ToolProvider
from kayden.protocols.events import ToolResult
from kayden_runtime import ApplicationError, KaydenModule, Requirement, offer
from dataclasses import asdict
from kayden_runtime import PermissionDenied


log = logging.getLogger(__name__)


class Module(KaydenModule):
    requirements = {"providers": Requirement(ToolProvider, many=True)}

    def offers(self):
        return (offer(ToolCatalog, self, handlers={
            "execute": lambda name, arguments: asdict(self.execute(name, arguments)),
            "describe_activity": lambda name, arguments, state, result=None: self.describe_activity(
                name, arguments, state, ToolResult(**result) if result else None),
        }),)

    def validate(self, port):
        self._index(port.discover("providers", "tools"))

    @staticmethod
    def _index(descriptors):
        indexed = {}
        for descriptor in descriptors:
            name = descriptor["descriptor"]["name"]
            if name in indexed:
                raise ValueError(f"duplicate tool name: {name}")
            indexed[name] = descriptor
        return indexed

    def _tools(self):
        return self._index(self._port.discover("providers", "tools"))

    def schemas(self):
        return [descriptor["descriptor"]["schema"]
                for descriptor in self._tools().values()]

    def execute(self, name, arguments):
        if not isinstance(arguments, dict):
            return ToolResult("Tool error: arguments must be an object", True)
        descriptor = self._tools().get(name)
        if descriptor is None:
            return ToolResult(f"Tool error: unknown tool '{name}'", True)
        try:
            result = self._port.invoke("providers", descriptor, "execute", arguments=arguments)
            return ToolResult(str(result))
        except ApplicationError as error:
            return ToolResult(f"Tool error: {error.payload}", True)
        except (PermissionDenied, ValueError, TypeError, KeyError) as error:
            return ToolResult(f"Tool error: {error}", True)
        except Exception:
            log.exception("Tool execution failed: %s", name)
            return ToolResult("Tool error: execution failed", True)

    def describe_activity(self, name, arguments, state, result=None):
        descriptor = self._tools().get(name)
        description = None
        if descriptor is not None:
            try:
                description = self._port.invoke("providers", descriptor, "describe",
                    arguments=arguments, state=state, result=asdict(result) if result else None)
            except Exception:
                log.exception("Tool activity description failed: %s", name)
                pass
        if not isinstance(description, str) or not description.strip():
            label = name.replace("_", " ").capitalize()
            description = {"running": f"Running {label}…",
                           "finished": f"Finished {label}",
                           "failed": f"{label} failed"}[state]
        description = " ".join(description.split())
        if state == "running" and not description.endswith(("…", "...")):
            description += "…"
        if state == "failed" and result:
            detail = " ".join(result.content.removeprefix("Tool error: ").split())[:120]
            if detail and detail.casefold() not in description.casefold():
                description += f" — {detail}"
        return description[:240]

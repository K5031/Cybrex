"""Public, category-independent module declarations."""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Callable, Mapping

from .protocols import Definition, normalize_protocol, validate


@dataclass(frozen=True)
class Capability:
    """Frozen normalized protocol, not a nominal application type adapter."""
    definition: Definition

    def __post_init__(self):
        if not isinstance(self.definition, Definition):
            raise TypeError("capabilities require a normalized Python protocol")

    @property
    def id(self):
        return self.definition.name

    @property
    def version(self):
        return self.definition.version

    @property
    def operations(self):
        return tuple(operation.name for operation in self.definition.operations)


@dataclass(frozen=True)
class Requirement:
    contract: Capability
    optional: bool = False
    many: bool = False
    minimum: int = 0
    attributes: Mapping[str, object] = field(default_factory=dict)
    operations: tuple[str, ...] | None = None

    def __post_init__(self):
        object.__setattr__(self, "contract", capability(self.contract))
        if self.operations is not None:
            object.__setattr__(self, "operations", tuple(self.operations))
            if set(self.operations) - set(self.contract.operations):
                raise ValueError("requirement operation restriction is outside its protocol")
        if self.minimum < 0 or (not self.many and self.minimum):
            raise ValueError("minimum is only valid for many requirements")
        object.__setattr__(self, "attributes", MappingProxyType(dict(self.attributes)))


@dataclass(frozen=True)
class Offer:
    contract: Capability
    handlers: Mapping[str, Callable]
    attributes: Mapping[str, object] = field(default_factory=dict)
    policies: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "contract", capability(self.contract))
        if set(self.handlers) != set(self.contract.operations):
            raise ValueError(f"incomplete handlers for {self.contract.id}")
        if not all(callable(value) for value in self.handlers.values()):
            raise TypeError("offer handlers must be callable")
        if set(self.policies) - set(self.contract.operations):
            raise ValueError("operation policy is outside its contract")
        for name in ("handlers", "attributes", "policies"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))


def offer(contract, provider, *, attributes=None, handlers=None):
    """Export the complete protocol; private implementation signatures may differ."""
    contract = capability(contract)
    overrides = handlers or {}
    exported = {name: overrides[name] if name in overrides else getattr(provider, name)
                for name in contract.operations}
    return Offer(
        contract,
        exported,
        attributes=attributes or {},
    )


def capability(declaration):
    if isinstance(declaration, Capability):
        return declaration
    definition = normalize_protocol(declaration)
    return Capability(definition)


@dataclass(frozen=True)
class DataSubscription:
    via: str
    event: str
    handler: Callable


@dataclass(frozen=True)
class DiscoverySubscription:
    via: str
    kind: str
    handler: Callable


@dataclass(frozen=True)
class Contribution:
    protocol: object
    kind: str
    id: str
    data: object
    handlers: Mapping[str, Callable]
    policies: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self):
        contract = capability(self.protocol)
        kinds = dict(contract.definition.contributions)
        if self.kind not in kinds:
            raise ValueError("undeclared contribution kind")
        descriptor, actions = kinds[self.kind]
        action_definition = Definition(contract.id, contract.version, actions, (), ())
        action_capability = Capability(action_definition)
        exported = Offer(action_capability, self.handlers, policies=self.policies)
        object.__setattr__(self, "protocol", contract)
        object.__setattr__(self, "data", validate(descriptor, self.data, "descriptor"))
        object.__setattr__(self, "handlers", exported.handlers)
        object.__setattr__(self, "policies", exported.policies)

    def action_offer(self):
        actions = dict(self.protocol.definition.contributions)[self.kind][1]
        definition = Definition(self.protocol.id, self.protocol.version, actions, (), ())
        return Offer(Capability(definition),
                     self.handlers, policies=self.policies)


@dataclass(frozen=True)
class Task:
    run: Callable[[], None]
    main_thread: bool = False
    stop: Callable[[], None] | None = None

    def __post_init__(self):
        if not callable(self.run) or (self.stop is not None and not callable(self.stop)):
            raise TypeError("task entrypoints must be callable")


@dataclass(frozen=True)
class CompositionChanged:
    generation: int


@dataclass(frozen=True)
class CompositionSubscription:
    """Subscribe to host composition publication, not application events."""
    handler: Callable


@dataclass(frozen=True)
class ContributionSnapshot:
    revision: int
    descriptors: tuple[dict, ...]


@dataclass(frozen=True)
class Outcome:
    value: object = None
    error: Exception | None = None


class KaydenModule:
    """Optional defaults; modules need not inherit this class."""

    requirements = {}
    communication_mode = "static"

    def offers(self):
        return ()

    def contributions(self):
        return ()

    def subscriptions(self):
        return ()

    def contribution_subscriptions(self):
        return ()

    def attach(self, port):
        self._port = port

    def tasks(self):
        return ()

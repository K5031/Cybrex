"""Category-independent resolution, scoped routing, and module ownership."""

from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
import itertools
import logging
import threading
import time
from types import MappingProxyType

from .module import (
    CompositionChanged, CompositionSubscription, Contribution, ContributionSnapshot, DataSubscription, DiscoverySubscription,
    Offer, Outcome, Requirement, capability,
)
from .protocols import (
    _CONTEXT, ApplicationError, BoundaryError, Cancelled, CancellationToken,
    ExecutionContext, Limits, ProviderError, ValidatedStream, freeze, validate,
    definition_difference,
)
from .permissions import InvocationContext, PermissionDenied


@dataclass(frozen=True)
class Registration:
    id: str
    owner: int
    module: object
    offers: tuple[Offer, ...]
    requirements: dict


@dataclass(frozen=True)
class Snapshot:
    modules: object
    bindings: object
    contributions: object
    subscriptions: object


class Service:
    """Contract-only convenience client. It never contains a provider object."""

    def __init__(self, port, requirement):
        self._port = port
        self._requirement = requirement

    def __bool__(self):
        return self._port.available(self._requirement)

    def __getattr__(self, name):
        requirement = self._port.requirement(self._requirement)
        if name in requirement.contract.operations:
            return lambda *args, **kwargs: self._port.call(
                self._requirement, name, *args, **kwargs
            )
        raise AttributeError(name)


class ManyService(Service):
    """Explicit group client for a declared many-provider requirement."""

    def __getattr__(self, name):
        requirement = self._port.requirement(self._requirement)
        if name not in requirement.contract.operations:
            raise AttributeError(name)

        def invoke(*args, **kwargs):
            outcomes = self._port.request_all(self._requirement, name, *args, **kwargs)
            for outcome in outcomes.values():
                if outcome.error is not None:
                    raise outcome.error
            return {key: outcome.value for key, outcome in outcomes.items()}
        return invoke


class Port:
    def __init__(self, composition, owner, *, interrupt=None, staged=None):
        self.__composition = composition
        self.__owner = owner
        self.__interrupt = interrupt
        self._staged = staged

    def _registration(self):
        if self._staged is not None:
            for registration in self._staged.modules.values():
                if registration.owner == self.__owner:
                    return registration
        return self.__composition.registration(self.__owner)

    def requirement(self, name):
        registration = self._registration()
        try:
            return registration.requirements[name]
        except KeyError as error:
            raise PermissionError(f"{registration.id} did not require {name!r}") from error

    def available(self, name):
        if self._staged is not None:
            self.requirement(name)
            return bool(self._staged.bindings[(self.__owner, name)])
        with self.__composition.activity():
            self.requirement(name)
            return bool(self.__composition.snapshot.bindings[(self.__owner, name)])

    def service(self, name):
        requirement = self.requirement(name)
        return (ManyService if requirement.many else Service)(self, name)

    def interruptible(self, callback):
        return Port(self.__composition, self.__owner, interrupt=callback)

    def cancellable(self, token):
        if not isinstance(token, CancellationToken):
            raise TypeError("expected runtime CancellationToken")
        return self.interruptible(token.cancelled)

    def publish(self, protocol, event, payload):
        if self._staged is not None:
            raise RuntimeError("emission is unavailable during preparation")
        self.__composition.publish(self.__owner, protocol, event, payload)

    def discover(self, via, kind):
        self._registration()
        return self.__composition.data_descriptors(self.__owner, via, kind, self._staged)

    def invoke(self, via, address, operation, **kwargs):
        if self._staged is not None:
            raise RuntimeError("invocation is unavailable during preparation")
        return self.__composition.invoke_data(self.__owner, via, address, operation,
                                              kwargs, self.__interrupt)

    def invoke_user_action(self, via, address, operation, **kwargs):
        """Invoke a displayed action from a trusted, cooperative user-input module."""
        if self._staged is not None:
            raise RuntimeError("invocation is unavailable during preparation")
        return self.__composition.invoke_data(
            self.__owner, via, address, operation, kwargs, self.__interrupt,
            invocation=InvocationContext("user", True),
        )

    def call(self, via, operation, *args, **kwargs):
        if self._staged is not None:
            raise RuntimeError("requests are unavailable during preparation")
        requirement = self.requirement(via)
        if requirement.many:
            raise ValueError("use request_all for a many-provider requirement")
        return self.__composition.call(
            self.__owner, via, operation, args, kwargs, self.__interrupt
        )

    def request_all(self, via, operation, *args, **kwargs):
        if self._staged is not None:
            raise RuntimeError("requests are unavailable during preparation")
        requirement = self.requirement(via)
        if not requirement.many:
            raise ValueError("request_all requires a many-provider requirement")
        return self.__composition.call_all(
            self.__owner, via, operation, args, kwargs, self.__interrupt
        )

    @contextmanager
    def activity(self):
        if self._staged is not None:
            raise RuntimeError("activity is unavailable during preparation")
        with self.__composition.activity():
            self._registration()
            yield

    def host(self, operation, *args, **kwargs):
        registration = self._registration()
        if operation not in getattr(registration.module, "host_services", ()):
            raise PermissionError(f"{registration.id} may not use host service {operation}")
        if self._staged is not None:
            raise RuntimeError("host operations are unavailable during preparation")
        return self.__composition.host_service(self.__owner, operation, *args, **kwargs)


class _Stream:
    def __init__(self, iterator, scope):
        self.iterator = iterator
        self.scope = scope
        self.closed = False
        self.thread = threading.get_ident()

    def __iter__(self):
        return self

    @property
    def result(self):
        return self.iterator.result

    def cancel(self):
        self.iterator.cancel()

    def __next__(self):
        if self.closed:
            raise StopIteration
        if threading.get_ident() != self.thread:
            raise RuntimeError("consume a stream on the thread that requested it")
        try:
            return deepcopy(next(self.iterator))
        except StopIteration:
            self.close()
            raise
        except BaseException:
            try:
                self.close()
            except Exception:
                logging.getLogger(__name__).exception("Stream cleanup failed after termination")
            raise

    def close(self):
        if not self.closed:
            if threading.get_ident() != self.thread:
                raise RuntimeError("close a stream on the thread that requested it")
            self.closed = True
            try:
                close = getattr(self.iterator, "close", None)
                if close:
                    close()
            finally:
                self.scope.__exit__(None, None, None)


class Composition:
    def __init__(self, host_service=None, authorize=None, *, limits=None):
        self.snapshot = Snapshot({}, {}, (), {})
        self.host_service = host_service or self._no_host
        self.authorize = authorize
        self.generation = 0
        self._condition = threading.Condition(threading.RLock())
        self._local = threading.local()
        self._owners = itertools.count(1)
        self._active = 0
        self._changing = False
        self._failed = {}
        self._notification_lock = threading.RLock()
        self._revision = 0
        self.limits = limits if limits is not None else Limits()
        if not isinstance(self.limits, Limits):
            raise TypeError("expected runtime Limits")
        self._calls = itertools.count(1)
        self._active_tokens = set()
        self._event_sequences = {}

    @staticmethod
    def _no_host(*args, **kwargs):
        raise LookupError("no host services are attached")

    def stage(self, modules, bindings=None):
        explicit = bindings or {}
        registrations = {}
        identities = {}
        instances = set()

        def register(contract, instance_id):
            previous, source = identities.setdefault(contract.id, (contract, instance_id))
            if previous != contract:
                path = definition_difference(previous.definition, contract.definition)
                raise ValueError(f"inconsistent protocol definition: {contract.id} at {path}; "
                                 f"declared by {source} and {instance_id}")

        for instance_id, module in modules.items():
            if not isinstance(instance_id, str) or not instance_id:
                raise ValueError("instance ID must be non-empty text")
            if id(module) in instances:
                raise ValueError("each instance ID must own a distinct module object")
            instances.add(id(module))
            offers = tuple(getattr(module, "offers", lambda: ())())
            for exported in offers:
                if not isinstance(exported, Offer):
                    raise TypeError("offers() must return Offer values")
                register(exported.contract, instance_id)
            if len({offer.contract.id for offer in offers}) != len(offers):
                raise ValueError(f"{instance_id} offers one contract more than once")
            requirements = dict(getattr(module, "requirements", {}))
            for requirement in requirements.values():
                if not isinstance(requirement, Requirement):
                    raise TypeError("requirements must contain Requirement values")
                register(requirement.contract, instance_id)
            old = self.snapshot.modules.get(instance_id)
            owner = old.owner if old and old.module is module else next(self._owners)
            registrations[instance_id] = Registration(
                instance_id, owner, module, offers, MappingProxyType(requirements)
            )
        unknown_consumers = set(explicit) - set(registrations)
        if unknown_consumers:
            raise ValueError(f"bindings reference missing consumers: {sorted(unknown_consumers)}")
        resolved = {}
        contributions = []
        subscriptions = {}
        for registration in registrations.values():
            selected = explicit.get(registration.id, {})
            unknown = set(selected) - set(registration.requirements)
            if unknown:
                raise ValueError(f"{registration.id}: unknown requirements {sorted(unknown)}")
            for name, requirement in registration.requirements.items():
                candidates = []
                for provider in registrations.values():
                    if provider.owner in self._failed:
                        continue
                    for exported in provider.offers:
                        if exported.contract != requirement.contract:
                            continue
                        if all(exported.attributes.get(key) == value
                               for key, value in requirement.attributes.items()):
                            candidates.append((provider.id, exported))
                if name in selected:
                    requested = selected[name]
                    requested = requested if isinstance(requested, list) else [requested]
                    if len(set(requested)) != len(requested):
                        raise ValueError(f"{registration.id}.{name}: duplicate binding")
                    eligible = {instance_id for instance_id, _ in candidates}
                    if set(requested) - eligible:
                        raise ValueError(f"{registration.id}.{name}: incompatible explicit binding")
                    candidates = [(key, value) for key, value in candidates if key in requested]
                minimum = requirement.minimum if requirement.many else (0 if requirement.optional else 1)
                if len(candidates) < minimum or (not requirement.many and len(candidates) > 1):
                    raise ValueError(
                        f"{registration.id}.{name} requires {requirement.contract.id}: "
                        f"expected {'many' if requirement.many else 'one'} provider; "
                        f"candidates={[key for key, _ in candidates]}"
                    )
                resolved[(registration.owner, name)] = tuple(sorted(candidates))

            mode = getattr(registration.module, "communication_mode", "static")
            if mode not in {"static", "dynamic"}:
                raise ValueError(f"unsupported reception mode: {mode}")
            provided = tuple(getattr(registration.module, "contributions", lambda: ())())
            local_ids = set()
            for contribution in provided:
                if not isinstance(contribution, Contribution):
                    raise TypeError("contributions() must return data Contribution registrations")
                if not any(item.contract == contribution.protocol for item in registration.offers):
                    raise PermissionError("contribution protocol is not provided by its owner")
                contribution = replace(contribution)
                freeze(contribution.data, limits=self.limits)
                if not isinstance(contribution.id, str) or "." not in contribution.id:
                    raise ValueError("local contribution IDs must be namespaced")
                if contribution.id in local_ids:
                    raise ValueError(f"duplicate contribution ID: {contribution.id}")
                local_ids.add(contribution.id)
                contributions.append((registration.id, contribution))
            for subscription in getattr(registration.module, "subscriptions", lambda: ())():
                if mode != "dynamic":
                    raise PermissionError("static modules cannot subscribe")
                if isinstance(subscription, CompositionSubscription):
                    if not callable(subscription.handler):
                        raise TypeError("composition handler must be callable")
                    subscriptions.setdefault(CompositionChanged, []).append((registration.owner, subscription.handler))
                    continue
                if isinstance(subscription, DataSubscription):
                    if not callable(subscription.handler):
                        raise TypeError("subscription handler must be callable")
                    requirement = registration.requirements.get(subscription.via)
                    if (requirement is None or
                            subscription.event not in dict(requirement.contract.definition.events)):
                        raise PermissionError("undeclared protocol event subscription")
                    for source, _ in resolved[(registration.owner, subscription.via)]:
                        key = ("data_event", registrations[source].owner,
                               requirement.contract.id, subscription.event)
                        subscriptions.setdefault(key, []).append((registration.owner, subscription.handler))
                    continue
                raise TypeError("subscriptions require DataSubscription or CompositionSubscription")
            for subscription in getattr(registration.module, "contribution_subscriptions", lambda: ())():
                if mode != "dynamic":
                    raise PermissionError("static modules cannot subscribe")
                if isinstance(subscription, DiscoverySubscription):
                    requirement = registration.requirements.get(subscription.via)
                    if (not callable(subscription.handler) or requirement is None or
                            subscription.kind not in dict(requirement.contract.definition.contributions)):
                        raise PermissionError("undeclared protocol discovery subscription")
                    key = ("data_contributions", registration.owner, subscription.via, subscription.kind)
                    subscriptions.setdefault(key, []).append((registration.owner, subscription.handler))
                    continue
                raise TypeError("discovery subscriptions require DiscoverySubscription")
        return Snapshot(
            MappingProxyType(registrations), MappingProxyType(resolved),
            tuple(contributions), MappingProxyType(subscriptions),
        )

    @contextmanager
    def activity(self):
        depth = getattr(self._local, "depth", 0)
        with self._condition:
            if depth == 0:
                while self._changing:
                    self._condition.wait()
            self._active += 1
            self._local.depth = depth + 1
        try:
            yield
        finally:
            with self._condition:
                self._local.depth -= 1
                self._active -= 1
                self._condition.notify_all()

    @contextmanager
    def publication(self, timeout=10):
        if getattr(self._local, "depth", 0):
            raise RuntimeError("cannot change the composition inside an active request")
        deadline = time.monotonic() + timeout
        with self._condition:
            while self._changing:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("another composition change is active")
                self._condition.wait(remaining)
            self._changing = True
            try:
                while self._active:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("active requests have not reached a safe boundary")
                    self._condition.wait(remaining)
                yield
            finally:
                self._changing = False
                self._condition.notify_all()

    def activate(self, snapshot):
        with self.publication():
            self.snapshot = snapshot
            self.generation += 1

    def registration(self, owner):
        for registration in self.snapshot.modules.values():
            if registration.owner == owner:
                if owner in self._failed:
                    raise RuntimeError(f"module {registration.id} is unavailable: task failed")
                return registration
        raise RuntimeError("module registration is no longer active")

    def port(self, instance_id):
        return Port(self, self.snapshot.modules[instance_id].owner)

    def _targets(self, owner, via, operation):
        registration = self.registration(owner)
        if via not in registration.requirements:
            raise PermissionError(f"{registration.id} did not require {via}")
        requirement = registration.requirements[via]
        names = requirement.contract.operations
        if operation not in names:
            raise PermissionError(f"operation {operation} is not in {requirement.contract.id}")
        if requirement.operations is not None and operation not in requirement.operations:
            raise PermissionError(f"operation {operation} is restricted by {via}")
        targets = self.snapshot.bindings[(owner, via)]
        for instance_id, _ in targets:
            self.registration(self.snapshot.modules[instance_id].owner)
        return targets

    def _invoke(self, exported, operation, args, kwargs, interrupt, *, requester=None, provider=None, invocation=None):
        return self._invoke_data(exported, operation, args, kwargs, interrupt,
                                 requester=requester, provider=provider, invocation=invocation)

    def _invoke_data(self, exported, name, args, kwargs, interrupt, *, requester, provider, invocation=None):
        operation = exported.contract.definition.operation(name)
        arguments = operation.arguments(args, kwargs, self.limits)
        parent = _CONTEXT.get()
        cancellation = CancellationToken(parent.cancellation if parent else None, interrupt)
        context = ExecutionContext(requester, provider, next(self._calls), cancellation)
        with self._condition:
            self._active_tokens.add(cancellation)
        previous = _CONTEXT.set(context)
        previous_interrupt = getattr(self._local, "interrupt", None)
        self._local.interrupt = cancellation.cancelled
        streaming = False
        try:
            cancellation.check()
            policy = exported.policies.get(name)
            if policy is not None:
                definition = policy((), deepcopy(arguments)) if callable(policy) else policy
                if self.authorize is None:
                    raise PermissionError("operation requires a permission broker")
                previous_permission = getattr(self._local, "permission_context", None)
                self._local.permission_context = invocation
                try:
                    self.authorize(definition, {"args": (), "kwargs": deepcopy(arguments)})
                finally:
                    self._local.permission_context = previous_permission
            cancellation.check()
            try:
                result = exported.handlers[name](**deepcopy(arguments))
            except ApplicationError as error:
                cancellation.check()
                if operation.error is None:
                    raise ProviderError("undeclared application error") from None
                raise ApplicationError(validate(operation.error, error.payload, "error", limits=self.limits)) from None
            except (BoundaryError, Cancelled, ProviderError, PermissionDenied):
                raise
            except Exception:
                cancellation.check()
                logging.getLogger(__name__).exception(
                    "Protocol provider failed: requester=%s provider=%s protocol=%s operation=%s call_id=%s",
                    requester, provider, exported.contract.id, name, context.call_id,
                )
                raise ProviderError("protocol provider failed") from None
            if cancellation.cancelled():
                if isinstance(result, Iterator):
                    close = getattr(result, "close", None)
                    if close:
                        try:
                            close()
                        except Exception:
                            logging.getLogger(__name__).exception("Cancelled provider cleanup failed")
                cancellation.check()
            if operation.mode == "stream":
                if not isinstance(result, Iterator):
                    raise BoundaryError("stream operation did not return an iterator")
                wrapped = ValidatedStream(result, operation, context, self.limits)
                wrapped.release = lambda: self._release_token(cancellation)
                streaming = True
                return wrapped
            return validate(operation.output, result, "result", limits=self.limits)
        finally:
            _CONTEXT.reset(previous)
            self._local.interrupt = previous_interrupt
            if not streaming:
                self._release_token(cancellation)

    def _release_token(self, token):
        with self._condition:
            self._active_tokens.discard(token)

    def cancel_active(self):
        with self._condition:
            tokens = tuple(self._active_tokens)
        for token in tokens:
            token.cancel()

    def call(self, owner, via, operation, args, kwargs, interrupt=None):
        scope = self.activity()
        scope.__enter__()
        try:
            targets = self._targets(owner, via, operation)
            if len(targets) != 1:
                raise LookupError(f"{via} is unavailable")
            result = self._invoke(targets[0][1], operation, args, kwargs, interrupt,
                                  requester=self.registration(owner).id, provider=targets[0][0])
            if isinstance(result, Iterator):
                return _Stream(result, scope)
            copied = deepcopy(result)
        except BaseException:
            scope.__exit__(None, None, None)
            raise
        scope.__exit__(None, None, None)
        return copied

    def call_all(self, owner, via, operation, args, kwargs, interrupt=None):
        with self.activity():
            result = {}
            for instance_id, exported in self._targets(owner, via, operation):
                scope = self.activity()
                scope.__enter__()
                streaming = False
                try:
                    value = self._invoke(exported, operation, args, kwargs, interrupt,
                                         requester=self.registration(owner).id, provider=instance_id)
                    if isinstance(value, Iterator):
                        streaming = True
                        result[instance_id] = Outcome(_Stream(value, scope))
                    else:
                        result[instance_id] = Outcome(deepcopy(value))
                except Exception as error:
                    result[instance_id] = Outcome(error=error)
                finally:
                    if not streaming:
                        scope.__exit__(None, None, None)
            return result

    def call_governance(self, contract, operation, **kwargs):
        """Call one optional runtime-governance provider through a validated offer."""
        target = capability(contract)
        with self.activity():
            matches = [
                (instance_id, offer)
                for instance_id, registration in self.snapshot.modules.items()
                for offer in registration.offers
                if offer.contract == target
            ]
            if len(matches) != 1:
                raise LookupError(f"expected one provider of {target.id}, found {len(matches)}")
            instance_id, exported = matches[0]
            if exported.policies.get(operation) is not None:
                raise PermissionError("governance calls cannot request authorization")
            return deepcopy(self._invoke(
                exported, operation, (), kwargs, None,
                requester="kayden-runtime", provider=instance_id,
            ))

    def notify(self, event):
        """Publish a host event only to declared dynamic subscribers."""
        with self.activity():
            for subscriber, handler in self.snapshot.subscriptions.get(type(event), ()):
                self._deliver(subscriber, handler, event)

    def publish_contribution_changes(self):
        with self.activity(), self._notification_lock:
            owners = {registration.owner for registration in self.snapshot.modules.values()}
            self._event_sequences = {key: value for key, value in self._event_sequences.items()
                                     if key[1] in owners}
            self._revision += 1
            for key, subscribers in self.snapshot.subscriptions.items():
                if isinstance(key, tuple) and key[0] == "data_contributions":
                    snapshot = ContributionSnapshot(self._revision, self.data_descriptors(*key[1:]))
                    for owner, handler in subscribers:
                        self._deliver(owner, handler, snapshot)
                    continue

    def publish(self, owner, protocol, event, payload):
        with self.activity(), self._notification_lock:
            registration = self.registration(owner)
            exported = next((item for item in registration.offers if item.contract.id == protocol), None)
            if exported is None:
                raise PermissionError("undeclared protocol event emission")
            node = dict(exported.contract.definition.events).get(event)
            if node is None:
                raise PermissionError("undeclared event emission")
            try:
                data = validate(node, payload, f"event.{event}", limits=self.limits)
            except BoundaryError:
                logging.getLogger(__name__).warning("Invalid event from %s: %s.%s",
                                                    registration.id, protocol, event)
                raise
            key = ("data_event", owner, protocol, event)
            self._event_sequences[key] = self._event_sequences.get(key, 0) + 1
            envelope = {"source": registration.id, "protocol": protocol, "event": event,
                        "sequence": self._event_sequences[key], "payload": data}
            for subscriber, handler in self.snapshot.subscriptions.get(key, ()):
                self._deliver(subscriber, handler, envelope)

    def data_descriptors(self, owner, via, kind, staged=None):
        snapshot = staged or self.snapshot
        registration = next((r for r in snapshot.modules.values() if r.owner == owner), None)
        if registration is None:
            raise RuntimeError("module registration is no longer active")
        requirement = registration.requirements.get(via)
        if (requirement is None or
                kind not in dict(requirement.contract.definition.contributions)):
            raise PermissionError("undeclared contribution discovery")
        eligible = {key for key, _ in snapshot.bindings[(owner, via)]}
        result = []
        for instance_id, contribution in snapshot.contributions:
            if (instance_id in eligible and
                    contribution.protocol == requirement.contract and contribution.kind == kind):
                result.append({"id": f"{instance_id}/{contribution.id}",
                               "owner": snapshot.modules[instance_id].owner,
                               "protocol": requirement.contract.id, "kind": kind,
                               "descriptor": deepcopy(contribution.data)})
        return tuple(result)

    def invoke_data(self, owner, via, address, operation, kwargs, interrupt, *, invocation=None):
        scope = self.activity()
        scope.__enter__()
        try:
            freeze(address, limits=self.limits)
            if (type(address) is not dict or type(address.get("kind")) is not str or
                    type(address.get("owner")) is not int):
                raise BoundaryError("invalid contribution address")
            current = next((item for item in self.data_descriptors(owner, via, address["kind"])
                            if all(item.get(key) == address.get(key) for key in ("id", "owner", "protocol", "kind"))), None)
            if current is None:
                raise PermissionError("stale or invisible contribution address")
            instance_id = next(key for key, registration in self.snapshot.modules.items()
                               if registration.owner == current["owner"])
            contribution = next(item for key, item in self.snapshot.contributions
                                if key == instance_id and f"{key}/{item.id}" == current["id"])
            exported = contribution.action_offer()
            if operation not in exported.handlers:
                raise PermissionError("undeclared contribution operation")
            result = self._invoke(exported, operation, (), kwargs, interrupt,
                                  requester=self.registration(owner).id, provider=instance_id, invocation=invocation)
            if isinstance(result, Iterator):
                return _Stream(result, scope)
            copied = deepcopy(result)
        except BaseException:
            scope.__exit__(None, None, None)
            raise
        scope.__exit__(None, None, None)
        return copied

    def _deliver(self, owner, handler, event):
        if owner in self._failed:
            return
        try:
            self.registration(owner)
            handler(deepcopy(event))
        except Exception:
            self._failed[owner] = True
            logging.getLogger(__name__).exception("Module subscription failed: owner=%s", owner)

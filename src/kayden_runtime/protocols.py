"""Python-authored protocol declarations compiled to immutable structural data.

No application vocabulary or application class identity participates in matching.
Declaration imports/annotation evaluation are trusted Python, not a sandbox.
"""

from collections import abc
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
import inspect
import logging
import math
import sys
import threading
import types
import typing as t

if sys.version_info >= (3, 14):
    import annotationlib

from .permissions import PermissionDenied


_MISSING = object()
_CONTEXT = ContextVar("kayden_execution_context", default=None)
T = t.TypeVar("T")
D = t.TypeVar("D")
A = t.TypeVar("A")


class DeclarationError(ValueError):
    """An unsupported or inconsistent public declaration."""


class BoundaryError(ValueError):
    """Data failed validation; never contains a provider exception object."""


class Cancelled(RuntimeError):
    pass


class ProviderError(RuntimeError):
    pass


class ApplicationError(Exception):
    def __init__(self, payload):
        super().__init__("declared application error")
        self.payload = payload


class Event(t.Generic[T]):
    """A declaration marker, not an event payload wrapper."""


class Contributions(t.Generic[D, A]):
    """A descriptor and private action-shape declaration."""


class Data:
    """Explicit bounded plain-data tree, never an arbitrary Python object.

    For externally defined extensible formats. Prefer records for known fields;
    this marker still enforces the host's scalar/container and resource limits.
    """


@dataclass(frozen=True)
class Range:
    minimum: int | float | None = None
    maximum: int | float | None = None


@dataclass(frozen=True)
class Length:
    minimum: int = 0
    maximum: int | None = None


@dataclass(frozen=True)
class Doc:
    text: str


@dataclass(frozen=True)
class Limits:
    depth: int = 32
    nodes: int = 100_000
    bytes: int = 8 * 1024 * 1024

    def __post_init__(self):
        if any(type(v) is not int or v < 1 for v in (self.depth, self.nodes, self.bytes)):
            raise ValueError("limits must be positive integers")


def freeze(value, *, limits=Limits()):
    """Validate/copy supported data into a typed immutable tree, before deepcopy."""
    active = set()
    remaining = [limits.nodes, limits.bytes]

    def walk(item, depth):
        remaining[0] -= 1
        if depth > limits.depth or remaining[0] < 0:
            raise BoundaryError("data depth/node limit exceeded")
        kind = type(item)
        if item is None:
            return ("none",)
        if kind in (bool, int, float, str, bytes):
            if kind is float and not math.isfinite(item):
                raise BoundaryError("non-finite float")
            if kind in (str, bytes) and len(item) > remaining[1]:
                raise BoundaryError("data byte limit exceeded")
            try:
                size = ((item.bit_length() + 7) // 8 if kind is int else
                        len(item.encode("utf-8")) if kind is str else
                        len(item) if kind is bytes else 8)
            except UnicodeEncodeError:
                raise BoundaryError("invalid Unicode string") from None
            remaining[1] -= size
            if remaining[1] < 0:
                raise BoundaryError("data byte limit exceeded")
            return (kind.__name__, item)
        if kind not in (dict, list, tuple):
            raise BoundaryError(f"unsupported payload type: {kind.__name__}")
        if len(item) > remaining[0]:
            raise BoundaryError("data node limit exceeded")
        if id(item) in active:
            raise BoundaryError("cyclic data")
        active.add(id(item))
        try:
            if kind is dict:
                if any(type(key) is not str for key in item):
                    raise BoundaryError("mapping keys must be strings")
                return ("dict", tuple((walk(key, depth + 1), walk(item[key], depth + 1))
                                      for key in sorted(item)))
            return (kind.__name__, tuple(walk(part, depth + 1) for part in item))
        finally:
            active.remove(id(item))
    return walk(value, 0)


def thaw(value):
    kind = value[0]
    if kind == "none":
        return None
    if kind == "dict":
        return {thaw(k): thaw(v) for k, v in value[1]}
    if kind in ("tuple", "list"):
        parts = [thaw(v) for v in value[1]]
        return tuple(parts) if kind == "tuple" else parts
    return value[1]


def validate(node, value, path="payload", *, limits=Limits()):
    frozen = freeze(value, limits=limits)

    def check(shape, item, where):
        tag = shape[0]
        if tag == "data":
            return  # freeze already validated and bounded the complete tree.
        if tag == "annotated":
            check(shape[1], item, where)
            for constraint in shape[2]:
                low, high = thaw(constraint[1]), thaw(constraint[2])
                actual = len(item) if constraint[0] == "length" else item
                if (low is not None and actual < low) or (high is not None and actual > high):
                    raise BoundaryError(f"{where}: {constraint[0]} constraint failed")
        elif tag == "union":
            for alternative in shape[1]:
                try:
                    check(alternative, item, where)
                    return
                except BoundaryError:
                    pass
            raise BoundaryError(f"{where}: no union member matches")
        elif tag == "literal":
            if freeze(item) not in shape[1]:
                raise BoundaryError(f"{where}: invalid literal")
        elif tag == "record":
            if type(item) is not dict:
                raise BoundaryError(f"{where}: expected record")
            members = {name: (field, required) for name, field, required in shape[1]}
            if set(item) - set(members):
                raise BoundaryError(f"{where}: unknown record fields")
            for name, (field, required) in members.items():
                if name not in item:
                    if required:
                        raise BoundaryError(f"{where}.{name}: missing field")
                else:
                    check(field, item[name], f"{where}.{name}")
        elif tag in ("list", "dict", "tuple", "tuple_all"):
            expected = dict if tag == "dict" else list if tag == "list" else tuple
            if type(item) is not expected:
                raise BoundaryError(f"{where}: expected {expected.__name__}")
            if tag == "tuple":
                if len(item) != len(shape[1]):
                    raise BoundaryError(f"{where}: tuple length mismatch")
                for i, (field, part) in enumerate(zip(shape[1], item)):
                    check(field, part, f"{where}[{i}]")
            else:
                for key, part in (item.items() if tag == "dict" else enumerate(item)):
                    check(shape[1], part, f"{where}[{key}]")
        else:
            expected = {"none": type(None), "bool": bool, "int": int,
                        "float": float, "str": str, "bytes": bytes}[tag]
            if type(item) is not expected:
                raise BoundaryError(f"{where}: expected {tag}")
    check(node, value, path)
    return thaw(frozen)


def protocol(*, name, version, description=None):
    if type(name) is not str or not name.strip() or type(version) is not str or not version:
        raise DeclarationError("protocol name/version must be nonempty strings")
    # A snapshot of the author's namespace supports local forward references;
    # no frame is retained and no consumer/provider implementation is consulted.
    frame = inspect.currentframe()
    try:
        namespace = dict(frame.f_back.f_locals)
    finally:
        del frame

    def decorate(cls):
        cls.__kayden_protocol__ = (name, version)
        cls.__kayden_namespace__ = namespace
        return cls
    return decorate


def _method(mode, function=None, *, errors=_MISSING, description=None):
    def decorate(fn):
        fn.__kayden_operation__ = (mode, errors)
        return fn
    return decorate(function) if function is not None else decorate


def request(function=None, *, errors=_MISSING, description=None):
    return _method("request", function, errors=errors, description=description)


def stream(function=None, *, errors=_MISSING, description=None):
    return _method("stream", function, errors=errors, description=description)


def _annotations(obj):
    """Read own annotations, including deferred ones, without requiring private types."""
    try:
        if sys.version_info >= (3, 14):
            return annotationlib.get_annotations(obj, format=annotationlib.Format.FORWARDREF)
        return inspect.get_annotations(obj)
    except Exception as error:
        raise DeclarationError(f"unresolved annotation on {obj.__name__}: {error}") from error


def _hints(obj, namespace, names=None):
    try:
        module = vars(sys.modules[obj.__module__])
        target = obj
        if names is not None:
            target = types.SimpleNamespace(__annotations__={
                key: value for key, value in _annotations(obj).items() if key in names
            })
        return t.get_type_hints(target, globalns=module, localns=namespace, include_extras=True)
    except Exception as error:
        raise DeclarationError(f"unresolved annotation on {obj.__name__}: {error}") from error


class _Compiler:
    def __init__(self, namespace):
        self.namespace = namespace
        self.active = set()
        self.nodes = 0

    def type(self, value, path):
        self.nodes += 1
        if self.nodes > 10_000 or len(self.active) > 32:
            raise DeclarationError(f"{path}: declaration size/depth limit")
        if value in (None, type(None)):
            return ("none",)
        if value in (bool, int, float, str, bytes):
            return (value.__name__,)
        if id(value) in self.active:
            raise DeclarationError(f"{path}: recursive type")
        self.active.add(id(value))
        try:
            return self._type(value, path)
        finally:
            self.active.remove(id(value))

    def _type(self, value, path):
        if value is Data:
            return ("data",)
        origin, args = t.get_origin(value), t.get_args(value)
        if origin is t.Annotated:
            base = self.type(args[0], path)
            constraints = {}
            for extra in args[1:]:
                if type(extra) is Doc:
                    continue
                if type(extra) is Range:
                    kind, low, high = "range", extra.minimum, extra.maximum
                    if base[0] not in ("int", "float") or any(
                        bound is not None and (type(bound) not in (int, float) or
                                               (type(bound) is float and not math.isfinite(bound)))
                        for bound in (low, high)
                    ):
                        raise DeclarationError(f"{path}: invalid Range")
                elif type(extra) is Length:
                    kind, low, high = "length", extra.minimum, extra.maximum
                    if type(low) is not int or base[0] not in ("str", "bytes", "list", "dict", "record", "tuple", "tuple_all") or any(
                        bound is not None and (type(bound) is not int or bound < 0)
                        for bound in (low, high)
                    ):
                        raise DeclarationError(f"{path}: invalid Length")
                else:
                    raise DeclarationError(f"{path}: unsupported Annotated metadata")
                if kind in constraints or (low is not None and high is not None and low > high):
                    raise DeclarationError(f"{path}: conflicting {kind} constraints")
                constraints[kind] = (kind, freeze(low), freeze(high))
            return ("annotated", base, tuple(sorted(constraints.values()))) if constraints else base
        if origin in (t.Union, types.UnionType):
            members = set()
            for arg in args:
                node = self.type(arg, path)
                members.update(node[1] if node[0] == "union" else (node,))
            return next(iter(members)) if len(members) == 1 else ("union", tuple(sorted(members, key=repr)))
        if origin is t.Literal:
            if any(type(arg) not in (type(None), bool, int, str, bytes) for arg in args):
                raise DeclarationError(f"{path}: unsupported Literal")
            return ("literal", tuple(sorted({freeze(arg) for arg in args}, key=repr)))
        if t.is_typeddict(value):
            hints = _hints(value, self.namespace)
            fields = []
            for name, annotation in sorted(hints.items()):
                required = name in value.__required_keys__
                outer_metadata = ()
                if t.get_origin(annotation) is t.Annotated:
                    annotation, *outer_metadata = t.get_args(annotation)
                wrapper = t.get_origin(annotation)
                if wrapper in tuple(getattr(t, key, None) for key in ("Required", "NotRequired")) and wrapper is not None:
                    required = wrapper is getattr(t, "Required", None)
                    annotation = t.get_args(annotation)[0]
                if outer_metadata:
                    annotation = t.Annotated[(annotation, *outer_metadata)]
                fields.append((name, self.type(annotation, f"{path}.{name}"), required))
            return ("record", tuple(fields))
        if origin in (list, dict, tuple):
            if not args:
                # tuple[()] is an explicitly empty tuple, unlike bare tuple.
                if origin is tuple and value is not tuple and value is not t.Tuple:
                    return ("tuple", ())
                raise DeclarationError(f"{path}: unparameterized container")
            if origin is dict:
                if len(args) != 2 or args[0] is not str:
                    raise DeclarationError(f"{path}: only string mapping keys are supported")
                return ("dict", self.type(args[1], path))
            if origin is list:
                return ("list", self.type(args[0], path))
            if len(args) == 2 and args[1] is Ellipsis:
                return ("tuple_all", self.type(args[0], path))
            return ("tuple", tuple(self.type(arg, path) for arg in args))
        alias_type = getattr(t, "TypeAliasType", None)
        if alias_type is not None and isinstance(value, alias_type):
            return self.type(value.__value__, path)
        raise DeclarationError(f"{path}: unsupported type annotation")

    def operation(self, name, fn):
        if inspect.iscoroutinefunction(fn) or inspect.isasyncgenfunction(fn):
            raise DeclarationError(f"{name}: async operations are not supported")
        mode, error = fn.__kayden_operation__
        hints = _hints(fn, self.namespace, set(_annotations(fn)) - {"self"})
        params = []
        signature_options = ({"annotation_format": annotationlib.Format.FORWARDREF}
                             if sys.version_info >= (3, 14) else {})
        parameters = list(inspect.signature(fn, **signature_options).parameters.values())
        if not parameters or parameters[0].name != "self":
            raise DeclarationError(f"{name}: expected declaration receiver self")
        for p in parameters[1:]:
            if p.kind is not inspect.Parameter.KEYWORD_ONLY or p.name not in hints:
                raise DeclarationError(f"{name}.{p.name}: annotated keyword-only parameter required")
            node = self.type(hints[p.name], f"{name}.{p.name}")
            try:
                default = None if p.default is inspect.Parameter.empty else freeze(validate(node, p.default))
            except BoundaryError as error:
                raise DeclarationError(f"{name}.{p.name}: invalid default: {error}") from error
            params.append((p.name, node, default))
        if "return" not in hints:
            raise DeclarationError(f"{name}: missing return annotation")
        result, item = hints["return"], None
        if mode == "stream":
            origin, args = t.get_origin(result), t.get_args(result)
            if origin is abc.Iterator and len(args) == 1:
                item, result = args[0], type(None)
            elif origin is abc.Generator and len(args) == 3 and args[1] in (None, type(None)):
                item, result = args[0], args[2]
            else:
                raise DeclarationError(f"{name}: expected Iterator or Generator[Item, None, Result]")
        return Operation(name, mode, tuple(sorted(params)), self.type(result, f"{name}.return"),
                         self.type(item, f"{name}.item") if mode == "stream" else None,
                         self.type(error, f"{name}.error") if error is not _MISSING else None)

    def shape(self, cls):
        if not isinstance(cls, type) or not getattr(cls, "_is_protocol", False):
            raise DeclarationError("declarations must be typing.Protocol classes")
        if id(cls) in self.active:
            raise DeclarationError("recursive protocol shape")
        self.active.add(id(cls))
        operations, events, contributions, seen = {}, {}, {}, {}
        try:
            for base in reversed(cls.__mro__):
                if base in (object, t.Protocol, t.Generic):
                    continue
                fields = _annotations(base)
                hints = _hints(base, self.namespace, {key for key in fields if not key.startswith("_")}) if fields else {}
                for name in sorted(set(fields) | set(base.__dict__)):
                    if name.startswith("_"):
                        continue
                    if name in fields:
                        origin, args = t.get_origin(hints[name]), t.get_args(hints[name])
                        if origin is Event and len(args) == 1:
                            signature = ("event", self.type(args[0], name))
                            events[name] = signature[1]
                        elif origin is Contributions and len(args) == 2:
                            actions, nested_events, nested_contributions = self.shape(args[1])
                            if nested_events or nested_contributions:
                                raise DeclarationError(f"{name}: contribution actions must be operations")
                            signature = ("contribution", self.type(args[0], name), actions)
                            contributions[name] = signature[1:]
                        else:
                            raise DeclarationError(f"{name}: unknown public declaration member")
                    else:
                        fn = base.__dict__[name]
                        if not inspect.isfunction(fn) or not hasattr(fn, "__kayden_operation__"):
                            raise DeclarationError(f"{name}: public members require operation metadata")
                        signature = ("operation", self.operation(name, fn))
                        operations[name] = signature[1]
                    if name in seen and seen[name] != signature:
                        raise DeclarationError(f"{name}: conflicting inherited declaration")
                    seen[name] = signature
            return tuple(sorted(operations.values(), key=lambda op: op.name)), tuple(sorted(events.items())), tuple(sorted(contributions.items()))
        finally:
            self.active.remove(id(cls))


@dataclass(frozen=True)
class Operation:
    name: str
    mode: str
    parameters: tuple
    output: tuple
    item: tuple | None
    error: tuple | None

    def arguments(self, args, kwargs, limits):
        if args:
            raise BoundaryError(f"{self.name}: use keyword-only request fields")
        freeze(kwargs, limits=limits)
        if set(kwargs) - {p[0] for p in self.parameters}:
            raise BoundaryError(f"{self.name}: unknown request fields")
        result = {}
        for name, node, default in self.parameters:
            if name not in kwargs:
                if default is None:
                    raise BoundaryError(f"{self.name}.{name}: missing request field")
                value = thaw(default)
            else:
                value = kwargs[name]
            result[name] = validate(node, value, f"{self.name}.{name}", limits=limits)
        freeze(result, limits=limits)
        return result


@dataclass(frozen=True)
class Definition:
    name: str
    version: str
    operations: tuple
    events: tuple
    contributions: tuple
    profile: int = 1

    def operation(self, name):
        for operation in self.operations:
            if operation.name == name:
                return operation
        raise KeyError(name)


def definition_difference(left, right):
    """A stable public-path diagnostic without rendering source or type objects."""
    for field in ("version", "profile"):
        if getattr(left, field) != getattr(right, field):
            return field
    first, second = {op.name: op for op in left.operations}, {op.name: op for op in right.operations}
    if first.keys() != second.keys():
        return "operations.names"
    for name, operation in first.items():
        other = second[name]
        for field in ("mode", "parameters", "output", "item", "error"):
            if getattr(operation, field) != getattr(other, field):
                return f"operations.{name}.{field}"
    for field in ("events", "contributions"):
        if getattr(left, field) != getattr(right, field):
            return field
    return "definition"


def normalize_protocol(cls):
    identity = getattr(cls, "__dict__", {}).get("__kayden_protocol__")
    if identity is None:
        raise DeclarationError("missing @protocol name/version declaration")
    namespace = {**getattr(cls, "__kayden_namespace__", {}), **vars(cls)}
    operations, events, contributions = _Compiler(namespace).shape(cls)
    return Definition(*identity, operations, events, contributions)


class CancellationToken:
    def __init__(self, parent=None, predicate=None):
        self._event = threading.Event()
        self._parent = parent
        self._predicate = predicate

    def cancel(self):
        self._event.set()

    def cancelled(self):
        return self._event.is_set() or bool(self._parent and self._parent.cancelled()) or bool(self._predicate and self._predicate())

    def check(self):
        if self.cancelled():
            raise Cancelled("operation cancelled")

    def wait(self, timeout=None):
        import time
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.cancelled():
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                return False
            self._event.wait(.02 if remaining is None else min(.02, remaining))
        return True


@dataclass(frozen=True)
class ExecutionContext:
    requester: str
    provider: str
    call_id: int
    cancellation: CancellationToken


def current_context():
    context = _CONTEXT.get()
    if context is None:
        raise RuntimeError("no active protocol invocation")
    return context


class ValidatedStream:
    def __init__(self, iterator, operation, context, limits):
        self.iterator, self.operation, self.context, self.limits = iterator, operation, context, limits
        self.completed = False
        self._result = None

    def __iter__(self):
        return self

    def __next__(self):
        token = _CONTEXT.set(self.context)
        try:
            self.context.cancellation.check()
            try:
                item = next(self.iterator)
            except StopIteration as end:
                self.context.cancellation.check()
                self._result = validate(self.operation.output, end.value, "stream.result", limits=self.limits)
                self.completed = True
                raise
            except ApplicationError as error:
                self.context.cancellation.check()
                if self.operation.error is None:
                    raise ProviderError("undeclared application error") from None
                raise ApplicationError(validate(self.operation.error, error.payload, "stream.error", limits=self.limits)) from None
            except (BoundaryError, Cancelled, ProviderError, PermissionDenied):
                raise
            except Exception:
                self.context.cancellation.check()
                logging.getLogger(__name__).exception(
                    "Stream provider failed: requester=%s provider=%s operation=%s call_id=%s",
                    self.context.requester, self.context.provider,
                    self.operation.name, self.context.call_id,
                )
                raise ProviderError("stream provider failed") from None
            self.context.cancellation.check()
            return validate(self.operation.item, item, "stream.item", limits=self.limits)
        finally:
            _CONTEXT.reset(token)

    @property
    def result(self):
        if not self.completed:
            raise RuntimeError("stream has no successful terminal result")
        return deepcopy(self._result)

    def cancel(self):
        self.context.cancellation.cancel()

    def close(self):
        if not self.completed:
            self.cancel()
        token = _CONTEXT.set(self.context)
        try:
            close = getattr(self.iterator, "close", None)
            if close:
                try:
                    close()
                except Exception:
                    self.completed = False
                    logging.getLogger(__name__).exception(
                        "Stream cleanup failed: requester=%s provider=%s operation=%s call_id=%s",
                        self.context.requester, self.context.provider,
                        self.operation.name, self.context.call_id,
                    )
                    raise ProviderError("stream cleanup failed") from None
        finally:
            _CONTEXT.reset(token)
            release = getattr(self, "release", None)
            if release:
                release()

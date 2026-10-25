from __future__ import annotations

from typing import Annotated, Any, Generator, Iterator, Literal, Optional, Protocol, TypedDict, Union
import sys
from types import ModuleType
import typing

import pytest

from kayden_runtime import (
    BoundaryError, DeclarationError, Doc, Length, Limits, Offer, Range, Requirement,
    normalize_protocol, protocol, request, stream,
)
from kayden_runtime.protocols import freeze, validate


class FutureResult(TypedDict):
    description: str
    value: Annotated[float, Range(0.0, 100.0), Doc("measured quantity")]


def contract(annotation, *, version="1", default=0, name="example.test"):
    @protocol(name=name, version=version)
    class Example(Protocol):
        @request
        def read(self, *, amount: annotation = default) -> None: ...
    return Example


def test_structural_identity_ignores_prose_names_and_alias_spellings():
    from protocol_fixtures import consumer, provider
    assert consumer.Reader is not provider.Temperature
    assert consumer.LocalReading is not provider.Reading
    assert normalize_protocol(consumer.Reader) == normalize_protocol(provider.Temperature)
    assert normalize_protocol(consumer.LocalFeed) == normalize_protocol(provider.Feed)
    assert normalize_protocol(contract(Optional[int])) == normalize_protocol(contract(int | None))
    assert normalize_protocol(contract(Union[str, int])) == normalize_protocol(contract(int | str))
    assert normalize_protocol(contract(Annotated[int, Doc("a")])) == normalize_protocol(contract(int))
    assert normalize_protocol(contract(typing.List[int], default=[])) == normalize_protocol(contract(list[int], default=[]))


def test_postponed_annotations_resolve_record_constraints_and_documentation_fields():
    @protocol(name="example.future", version="1")
    class Future(Protocol):
        @request
        def read(self) -> FutureResult: ...

    operation = normalize_protocol(Future).operation("read")
    assert validate(operation.output, {"description": "text", "value": 20.0})["value"] == 20.0
    for bad in ({"value": 20.0}, {"description": "text", "value": 101.0},
                {"description": 4, "value": 20.0}, {"description": "text", "value": 20}):
        with pytest.raises(BoundaryError):
            validate(operation.output, bad)


@pytest.mark.parametrize("postponed", [False, True])
def test_class_annotations_include_events_contributions_and_inherited_fields(monkeypatch, postponed):
    module = ModuleType("example_annotations")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    source = '''
from typing import Protocol
from kayden_runtime import Contributions, Event, protocol, request

class Actions(Protocol):
    @request
    def invoke(self: "PrivateReceiverNotImported", *, value: str) -> None: ...

@protocol(name="example.annotations", version="1")
class Base(Protocol):
    _cache: "PrivateTypeNotImported"
    changed: Event[str]
    actions: Contributions[str, Actions]

@protocol(name="example.annotations", version="1")
class Inherited(Base, Protocol):
    pass

@protocol(name="example.annotations", version="1")
class Conflicting(Base, Protocol):
    changed: Event[int]

@protocol(name="example.unresolved", version="1")
class Unresolved(Protocol):
    changed: Event["UnknownPublicPayload"]
'''
    if postponed:
        source = "from __future__ import annotations\n" + source
    # Do not inherit this test file's future import: exercise Python 3.14+
    # deferred evaluation as well as legacy stringized annotations.
    exec(compile(source, "<protocol-annotations>", "exec", dont_inherit=True), vars(module))
    definition = normalize_protocol(module.Base)
    assert definition.events == (("changed", ("str",)),)
    descriptor, actions = dict(definition.contributions)["actions"]
    assert descriptor == ("str",)
    assert [operation.name for operation in actions] == ["invoke"]
    assert normalize_protocol(module.Inherited) == definition
    with pytest.raises(DeclarationError, match="conflicting inherited"):
        normalize_protocol(module.Conflicting)
    with pytest.raises(DeclarationError, match="unresolved"):
        normalize_protocol(module.Unresolved)


@pytest.mark.skipif(sys.version_info < (3, 14), reason="Deferred annotations require Python 3.14+")
def test_deferred_private_names_need_not_resolve(monkeypatch):
    module = ModuleType("example_deferred_private")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    source = '''
from typing import Protocol
from kayden_runtime import Event, protocol, request

@protocol(name="example.private", version="1")
class Private(Protocol):
    _cache: UnimportedPrivateType
    changed: Event[str]
    @request
    def read(self: UnimportedPrivateReceiver) -> str: ...
'''
    exec(compile(source, "<deferred-private>", "exec", dont_inherit=True), vars(module))
    definition = normalize_protocol(module.Private)
    assert definition.events == (("changed", ("str",)),)
    assert definition.operation("read").output == ("str",)


@pytest.mark.parametrize("annotation,default", [
    (Any, 0), (object, 0), (dict, {}), (dict[int, str], {}),
    (Annotated[int, "unknown metadata"], 0), (Literal[1.5], 1.5),
    (Annotated[str, Range(0, 1)], ""), (Annotated[int, Range(2, 1)], 0),
    (Annotated[bytes, Length(-1)], b""),
    (Annotated[int, Range(0), Range(1)], 2),
])
def test_unsupported_or_contradictory_types_reject(annotation, default):
    with pytest.raises(DeclarationError):
        normalize_protocol(contract(annotation, default=default))


def test_recursive_records_reject_and_unknown_forward_reference_is_actionable():
    class Recursive(TypedDict):
        child: Recursive

    with pytest.raises(DeclarationError, match="recursive|unresolved"):
        normalize_protocol(contract(Recursive, default={}))
    with pytest.raises(DeclarationError, match="unresolved"):
        normalize_protocol(contract("not_a_resolved_type"))


@pytest.mark.parametrize("changed", [
    lambda: contract(float, default=0.0),
    lambda: contract(int, default=1),
    lambda: contract(Annotated[int, Range(0, 10)]),
    lambda: contract(int, version="2"),
])
def test_operational_changes_affect_definition(changed):
    assert normalize_protocol(contract(int)) != normalize_protocol(changed())


def test_default_values_and_definition_are_frozen():
    original = []
    declaration = contract(list[int], default=original)
    required = Requirement(declaration)
    original.append(7)
    assert required.contract.definition.operation("read").arguments((), {}, Limits()) == {"amount": []}
    assert normalize_protocol(declaration) != required.contract.definition


def test_keyword_parameter_order_and_docs_do_not_matter_but_defaults_do():
    @protocol(name="example.order", version="1")
    class First(Protocol):
        @request
        def read(self, *, a: int, b: str = "x") -> None: ...

    @protocol(name="example.order", version="1", description="New words")
    class Second(Protocol):
        @request(description="Other words")
        def read(self, *, b: str = "x", a: int) -> None: ...

    assert normalize_protocol(First) == normalize_protocol(Second)


def test_missing_annotations_positional_and_async_methods_reject():
    @protocol(name="example.bad", version="1")
    class Bad(Protocol):
        @request
        def read(self, value: str) -> str: ...

    @protocol(name="example.async", version="1")
    class Async(Protocol):
        @request
        async def read(self) -> str: ...

    for declaration in (Bad, Async):
        with pytest.raises(DeclarationError):
            normalize_protocol(declaration)


def test_iterator_and_generator_with_null_result_are_equivalent():
    @protocol(name="example.stream", version="1")
    class First(Protocol):
        @stream
        def read(self) -> Iterator[float]: ...

    @protocol(name="example.stream", version="1")
    class Second(Protocol):
        @stream
        def read(self) -> Generator[float, None, None]: ...

    assert normalize_protocol(First) == normalize_protocol(Second)


def test_closed_records_optional_keys_unions_literals_and_bytes():
    class Record(TypedDict, total=False):
        a: str

    @protocol(name="example.types", version="1")
    class Types(Protocol):
        @request
        def read(self, *, data: Annotated[bytes, Length(1, 4)], record: Record,
                 mode: Literal[True, 1, "one"], choice: int | str) -> tuple[str, ...]: ...

    op = normalize_protocol(Types).operation("read")
    assert op.arguments((), {"data": b"pcm", "record": {}, "mode": True, "choice": "x"}, Limits())
    with pytest.raises(BoundaryError, match="unknown record"):
        op.arguments((), {"data": b"pcm", "record": {"unexpected": "x"}, "mode": 1, "choice": 1}, Limits())
    with pytest.raises(BoundaryError):
        op.arguments((), {"data": b"", "record": {}, "mode": 1.0, "choice": 1}, Limits())
    assert freeze(True) != freeze(1) != freeze(1.0)


def test_resource_limits_cycles_and_objects_are_checked_before_copy():
    cyclic = []
    cyclic.append(cyclic)
    for data in (cyclic, {1: "bad"}, object(), float("nan"), float("inf")):
        with pytest.raises(BoundaryError):
            freeze(data)
    for data, limits in ((b"large", Limits(bytes=2)), ([[[1]]], Limits(depth=1)),
                         ([1, 2, 3], Limits(nodes=2))):
        with pytest.raises(BoundaryError, match="limit"):
            freeze(data, limits=limits)


@pytest.mark.skipif(not hasattr(typing, "NotRequired"), reason="Python 3.11+ feature")
def test_required_wrappers_override_postponed_raw_key_sets():
    class Record(TypedDict):
        optional: typing.NotRequired[str]
        required: typing.Required[str]

    @protocol(name="example.keys", version="1")
    class Keys(Protocol):
        @request
        def read(self, *, record: Record) -> None: ...

    op = normalize_protocol(Keys).operation("read")
    assert op.arguments((), {"record": {"required": "yes"}}, Limits())
    with pytest.raises(BoundaryError, match="missing field"):
        op.arguments((), {"record": {}}, Limits())


def test_unknown_public_members_and_inheritance_conflicts_are_not_silently_ignored():
    class Base(Protocol):
        @request
        def read(self) -> int: ...

    @protocol(name="example.inherited", version="1")
    class Changed(Base, Protocol):
        @request
        def read(self) -> str: ...

    with pytest.raises(DeclarationError, match="inherited"):
        normalize_protocol(Changed)

    @protocol(name="example.unknown", version="1")
    class Unknown(Protocol):
        unexpected = 4

    with pytest.raises(DeclarationError, match="unexpected"):
        normalize_protocol(Unknown)


def test_private_annotations_and_receiver_details_do_not_affect_public_definition():
    @protocol(name="example.private", version="1")
    class First(Protocol):
        _cache: "ImplementationOnlyTypeNotImported"

        @request
        def read(self: "DifferentPrivateReceiver") -> int: ...

    @protocol(name="example.private", version="1")
    class Second(Protocol):
        @request
        def read(self) -> int: ...

    assert normalize_protocol(First) == normalize_protocol(Second)


def test_invalid_defaults_are_declaration_errors_and_erased_union_duplicates_match():
    with pytest.raises(DeclarationError, match="invalid default"):
        normalize_protocol(contract(int, default="not an int"))
    combined = Union[Annotated[int, Doc("only documentation")], int]
    assert normalize_protocol(contract(combined)) == normalize_protocol(contract(int))


@pytest.mark.skipif(not hasattr(typing, "NotRequired"), reason="Python 3.11+ feature")
def test_annotated_requiredness_and_inherited_total_flags():
    class Base(TypedDict, total=False):
        inherited: str

    class Record(Base):
        optional: Annotated[typing.NotRequired[str], Doc("wording")]
        required: str

    @protocol(name="example.wrapped", version="1")
    class Wrapped(Protocol):
        @request
        def read(self, *, record: Record) -> None: ...

    operation = normalize_protocol(Wrapped).operation("read")
    assert operation.arguments((), {"record": {"required": "yes"}}, Limits())
    with pytest.raises(BoundaryError, match="missing field"):
        operation.arguments((), {"record": {}}, Limits())

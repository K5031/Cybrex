"""Application migration regressions beyond the standalone non-AI proof."""
import ast
from importlib.util import resolve_name
from pathlib import Path
import subprocess
import sys
import threading
import pytest
from kayden_runtime import BoundaryError, KaydenModule, Requirement, normalize_protocol
from kayden_runtime.protocols import Limits, validate
from kayden.protocols.inference import Inference
from kayden.application.frontend import AssistantText, InvokeControl, StatusChanged, SubmitMessage, TurnFinished
from kayden.support.control_registration import ControlContribution
from kayden.modules.conversation import Module as Conversation
from kayden.modules.cloud_context import Module as Context
from kayden.modules.continuity import Module as Memory
from kayden.modules.native_action import Module as Action
from kayden.modules.tools_service import Module as Tools
from kayden.application.host import Runtime
from helpers import ControlModule, ControlConsumer, control_connection
from protocol_fixtures.assistant_provider import EngineAgreement, Provider


def test_independent_provider_replaces_bundled_provider_with_unchanged_workflow(tmp_path):
    from test_workflow_composition import Core, UI
    class Window(UI):
        def run(self, api):
            done = threading.Event()
            self.events = []
            def receive(event):
                self.events.append(event)
                if isinstance(event, TurnFinished):
                    done.set()
            unsubscribe = api.subscribe(receive)
            try:
                api.send(SubmitMessage("before"))
                assert done.wait(2)
                host.swap({"engine": Provider()})
                done.clear()
                api.send(SubmitMessage("after"))
                assert done.wait(2)
            finally:
                unsubscribe()
    class Original(Core):
        def stream(self, *args, **kwargs):
            from kayden.protocols.events import CoreTextDelta
            yield CoreTextDelta("original answer")
    window = Window()
    assert Inference is not EngineAgreement
    assert normalize_protocol(Inference) == normalize_protocol(EngineAgreement)
    with Runtime({"window": window, "workflow": Conversation(), "engine": Original(),
                  "context": Context(), "memory": Memory(database_path=tmp_path / "memory.sqlite3"),
                  "action": Action(), "tools": Tools()}) as host:
        host.run()
        assert all(exported.contract.definition is not None
                   for registered in host.communication.snapshot.modules.values()
                   for exported in registered.offers)
    assert [event.text for event in window.events if isinstance(event, AssistantText)] == ["original answer", "independent answer"]


def test_callbacks_and_private_classes_cannot_cross_bundled_protocol_boundary():
    class Caller(KaydenModule):
        requirements = {"engine": Requirement(Inference)}
    with Runtime({"caller": Caller(), "provider": Provider()}) as host:
        port = host.communication.port("caller")
        with pytest.raises(BoundaryError, match="unsupported payload"):
            port.call("engine", "stream", messages=[], should_interrupt=lambda: False)
        with pytest.raises(BoundaryError, match="unsupported payload"):
            port.call("engine", "stream", messages=[{"content": object()}])


@pytest.mark.parametrize("bad", [object(), lambda: None, {1: "bad"}, float("nan")])
def test_explicit_data_marker_is_bounded_plain_data_not_any(bad):
    with pytest.raises(BoundaryError):
        validate(("data",), {"nested": [bad]})


def test_explicit_data_marker_copies_and_limits_complete_tree():
    value = {"metadata": [1, True, None], "binary": b"pcm"}
    copied = validate(("data",), value)
    copied["metadata"].append("local")
    assert value["metadata"] == [1, True, None]
    with pytest.raises(BoundaryError, match="byte limit"):
        validate(("data",), value, limits=Limits(bytes=2))
    cyclic = []
    cyclic.append(cyclic)
    with pytest.raises(BoundaryError, match="cyclic"):
        validate(("data",), cyclic)


def test_control_click_cannot_target_a_replacement_using_stale_display_address():
    called = []
    class Controls(ControlModule):
        def contributions(self):
            return [ControlContribution("example.control", "Run", "button",
                lambda value: called.append(value)).registration()]
    with Runtime({"controls": Controls(), "control-client": ControlConsumer()}) as host:
        connection = control_connection(host)
        old = connection._controls["controls/example.control"]
        host.swap({"controls": Controls()})
        denied = threading.Event()
        connection.subscribe(lambda event: denied.set() if isinstance(event, StatusChanged) else None)
        connection.send(InvokeControl("controls/example.control", address=old))
        assert denied.wait(1)
    assert called == []


def test_no_platform_application_catalogue_or_legacy_routing_paths_remain():
    root = Path(__file__).resolve().parents[1]
    for name in ("capabilities", "communication", "events", "interfaces", "contributions", "frontend_api", "module", "permissions"):
        assert not (root / "packages/kayden/src/kayden" / f"{name}.py").exists()
    assert not (root / "packages/kayden/src/kayden/runtime/composition.py").exists()
    for path in (root / "packages/runtime/src/kayden_runtime").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("kayden.")
    from kayden_runtime.composition import Port
    assert all(not hasattr(Port, name) for name in ("read", "request", "emit", "contributions"))


def test_bundled_modules_do_not_import_sibling_implementations():
    root = Path(__file__).resolve().parents[1] / "packages/kayden/src/kayden"
    modules = root / "modules"
    for path in modules.rglob("*.py"):
        relative = path.relative_to(modules)
        owner = relative.parts[0].removesuffix(".py")
        package = ".".join(("kayden", "modules", *relative.parts[:-1]))
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.ImportFrom):
                name = (
                    resolve_name("." * node.level + (node.module or ""), package)
                    if node.level else node.module or ""
                )
                names.extend(
                    f"{name}.{alias.name}" if node.module is None else name
                    for alias in node.names
                )
            elif isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            for name in names:
                if name.startswith("kayden.modules."):
                    assert name.split(".")[2] == owner, f"{path}: imports sibling {name}"

    for path in (root / "protocols").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
            elif isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            assert not any(name.startswith("kayden.modules") for name in names), path


def test_bundled_modules_use_the_public_runtime_import_surface():
    modules = Path(__file__).resolve().parents[1] / "packages/kayden/src/kayden/modules"
    for path in modules.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("kayden_runtime."), path
            elif isinstance(node, ast.Import):
                assert all(not name.name.startswith("kayden_runtime.") for name in node.names), path


def test_bundled_protocol_specs_import_without_executable_modules():
    script = """
import sys
from kayden.protocols import context, conversation, inference, memory, tools, turn
assert not any(name.startswith('kayden.modules.') for name in sys.modules)
"""
    subprocess.run([sys.executable, "-c", script], check=True, capture_output=True)


def test_output_failure_closes_nested_streams_before_replacement(tmp_path):
    from test_workflow_composition import Core, Output, UI
    from kayden.protocols.events import CoreTextDelta
    closed = threading.Event()
    class Engine(Core):
        def stream(self, *args, **kwargs):
            try:
                yield CoreTextDelta("partial")
                yield CoreTextDelta("unused")
            finally:
                closed.set()
    class BrokenOutput(Output):
        def send(self, text):
            raise RuntimeError("speaker failed")
    class Window(UI):
        def run(self, api):
            done = threading.Event()
            unsubscribe = api.subscribe(lambda event: done.set() if isinstance(event, TurnFinished) else None)
            try:
                api.send(SubmitMessage("test"))
                assert done.wait(2)
                assert closed.wait(1)
                host.swap({"engine": Provider()})
            finally:
                unsubscribe()
    with Runtime({"window": Window(), "workflow": Conversation(), "engine": Engine(),
                  "context": Context(), "memory": Memory(database_path=tmp_path / "memory.sqlite3"),
                  "action": Action(), "tools": Tools(), "output": BrokenOutput()}) as host:
        host.run()

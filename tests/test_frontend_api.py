import threading
import unittest
from helpers import ControlModule, ControlConsumer, control_connection

from kayden.support.control_registration import ControlContribution
from kayden.protocols.presentation import (
    ControlsConfigured,
    PermissionRequested,
    ResolvePermission,
    StatusChanged,
    SubmitMessage,
)
from kayden.support.widget_commands import InvokeControl
from kayden.support.widget_session import WidgetSession
from kayden.support.conversation_attachments import presentation_subscription
from kayden_runtime.permissions import InvocationContext, OperationDefinition, OperationPreview
from kayden.application.host import Runtime


class WidgetSessionTests(unittest.TestCase):
    def test_unknown_presentation_update_does_not_disable_later_updates(self):
        events = []
        session = WidgetSession(lambda command: None)
        session.subscribe(events.append)
        receive = presentation_subscription(lambda: session).handler
        with self.assertLogs("kayden.support.conversation_attachments", level="WARNING") as logs:
            receive({"payload": {"type": "NewProviderEvent", "data": {"detail": "ok"}}})
            receive({"payload": {"type": "StatusChanged", "data": {}}})
            receive({"payload": {"type": "StatusChanged", "data": {"text": 7}}})
        receive({"payload": {"type": "StatusChanged", "data": {"text": "Ready"}}})
        self.assertEqual(events, [StatusChanged("Ready")])
        self.assertIn("NewProviderEvent", logs.output[0])

    def test_replays_configuration_events_published_before_subscription(self):
        commands, events = [], []
        api = WidgetSession(commands.append)
        api._publish(StatusChanged("Ready"))
        unsubscribe = api.subscribe(events.append)
        api.send(SubmitMessage("hello"))
        unsubscribe()
        self.assertEqual(events, [StatusChanged("Ready")])
        self.assertEqual(commands, [SubmitMessage("hello")])

    def test_module_control_is_routed_by_id_and_refreshed_from_owner(self):
        state = {"muted": False}
        changed = threading.Event()

        class Input(ControlModule):

            def contributions(self):
                def invoke(value):
                    state["muted"] = value
                    changed.set()
                return [ControlContribution(
                    id="input.test.mute", label="Mute", kind="toggle",
                    value=state["muted"], invoke=invoke,
                ).registration()]

        with Runtime({"input": Input(), "control-client": ControlConsumer()}) as host:
            connection = control_connection(host)
            events = []
            connection.subscribe(events.append)
            host.refresh_contributions()
            connection.send(InvokeControl("input/input.test.mute", True))
            self.assertTrue(changed.wait(1))
            with host.communication.publication():
                controls = [event for event in events if isinstance(event, ControlsConfigured)]
                self.assertEqual(controls[0].controls[0]["id"], "input/input.test.mute")
                self.assertFalse(controls[0].controls[0]["value"])
                self.assertTrue(controls[-1].controls[0]["value"])

    def test_control_contributions_require_namespaced_ids(self):
        with self.assertRaisesRegex(ValueError, "namespaced"):
            ControlContribution("mute", "Mute", "toggle", lambda value: None, value=False)

    def test_invoke_control_is_a_typed_frontend_command(self):
        commands = []
        api = WidgetSession(commands.append)
        api.send(InvokeControl("input/input.test.mute", True))
        self.assertEqual(commands, [InvokeControl("input/input.test.mute", True)])

    def test_sensitive_control_is_authorized_before_its_handler_runs(self):
        called = []

        class Input(ControlModule):

            def contributions(self):
                return [ControlContribution(
                    id="input.test.erase", label="Erase", kind="button",
                    invoke=lambda value: called.append(value),
                    operation=OperationDefinition(
                        "input.test.erase", "Erase input data", default_decision="deny",
                    ),
                ).registration()]

        with Runtime({"input": Input(), "control-client": ControlConsumer()}) as host:
            connection = control_connection(host)
            events, denied = [], threading.Event()

            def receive(event):
                events.append(event)
                if isinstance(event, StatusChanged):
                    denied.set()
            connection.subscribe(receive)
            connection.send(InvokeControl("input/input.test.erase"))
            self.assertTrue(denied.wait(1))
            self.assertIn("permission denied", events[-1].text)
        self.assertEqual(called, [])

    def test_permission_request_round_trips_through_frontend_api(self):
        operation = OperationDefinition(
            "tool.test.confirm", "Confirm test", effects=frozenset({"test.write"}),
            default_decision="ask",
            preview=OperationPreview(kind="diff", title="Proposed changes", content="-old\n+new"),
        )
        with Runtime({"control-client": ControlConsumer()}) as host:
            connection = control_connection(host)
            received, completed = [], []
            published = threading.Event()

            def receive(event):
                if isinstance(event, PermissionRequested):
                    received.append(event)
                    published.set()
            connection.subscribe(receive)
            thread = threading.Thread(target=lambda: completed.append(
                host.permissions.authorize(operation, {"target": "one"}, InvocationContext("model"))
            ))
            thread.start()
            try:
                self.assertTrue(published.wait(1))
                request = received[0]
                self.assertEqual(request.arguments, {"target": "one"})
                self.assertEqual(request.origin, "model")
                self.assertEqual(request.preview_kind, "diff")
                self.assertEqual(request.preview_content, "-old\n+new")
                connection.send(ResolvePermission(request.request_id, True))
            finally:
                thread.join(1)
            self.assertFalse(thread.is_alive())
            self.assertEqual(completed, [True])

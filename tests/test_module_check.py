import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from kayden.application.module_check import check_configured_module, check_module
from kayden.protocols.tools import ToolProvider
from kayden_runtime import Contribution, Offer
from test_composition import Consumer, Provider


def test_isolated_check_validates_bundled_tool_and_frontend_without_starting_them():
    tool = check_module("kayden.clock")
    frontend = check_module("kayden.tui")
    assert tool["tools"] == ["current_time"]
    assert ("conversation", "kayden.conversation") in frontend["requirements"]
    assert "external providers" in frontend["scope"]


def test_isolated_check_reports_bad_tool_schema_and_stops_module():
    class Broken:
        stopped = False

        def offers(self):
            return (Offer(ToolProvider, {}),)

        def contributions(self):
            return (Contribution(ToolProvider, "tools", "example.bad", {
                "name": "bad", "schema": {"type": "function", "function": {"name": "bad"}},
            }, {"execute": lambda arguments: "ok",
                "describe": lambda arguments, state, result=None: None}),)

        def stop(self):
            self.stopped = True

    instance = Broken()
    with patch("kayden.application.module_check.construct", return_value=instance):
        with pytest.raises(ValueError, match="parameters must be an object schema"):
            check_module("example.bad")
    assert instance.stopped


def test_config_check_validates_real_bindings_without_activation(tmp_path):
    provider = Provider()
    class Factory:
        def __init__(self, value):
            self.value = value

        def __call__(self):
            return self.value

    entries = {
        "example.weather": SimpleNamespace(load=lambda: Factory(provider)),
        "example.client": SimpleNamespace(load=lambda: Consumer),
    }
    path = Path(tmp_path) / "composition.toml"
    path.write_text('modules = ["example.weather", "example.client"]\n')
    with patch("kayden.application.configuration.packages", return_value=entries):
        report = check_configured_module("example.weather", path)
    assert report["offers"] == ["example.weather"]
    assert provider.stopped


def test_config_check_reports_missing_provider(tmp_path):
    entries = {"example.client": SimpleNamespace(load=lambda: Consumer)}
    path = Path(tmp_path) / "composition.toml"
    path.write_text('modules = ["example.client"]\n')
    with patch("kayden.application.configuration.packages", return_value=entries):
        with pytest.raises(ValueError, match="requires example.weather"):
            check_configured_module("example.client", path)


def test_starter_request_module_runs_standalone():
    source = Path(__file__).resolve().parents[1] / "examples/modules/src"
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(filter(None, (
        str(source), environment.get("PYTHONPATH"),
    )))
    completed = subprocess.run(
        [sys.executable, "-m", "kayden_starter.request_provider"],
        env=environment, capture_output=True, text=True, check=True,
    )
    assert completed.stdout.strip() == "Hello, Ada."

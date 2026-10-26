import io
import unittest
from unittest.mock import patch

from kayden import cli


class CliTests(unittest.TestCase):
    def test_doctor_reports_devices(self):
        facts = {
            "input": ["2: USB microphone"],
            "input_default": 2,
            "output": ["4: USB speakers"],
            "output_default": (2, 4),
            "errors": [],
        }
        stream = io.StringIO()
        with patch.object(cli, "audio_diagnostics", return_value=facts), patch("sys.stdout", stream):
            result = cli.main(["doctor"])
        self.assertEqual(result, 0)
        self.assertIn("2: USB microphone", stream.getvalue())
        self.assertIn("4: USB speakers", stream.getvalue())

    def test_doctor_fails_when_no_devices_are_visible(self):
        facts = {"input": [], "output": [], "errors": []}
        with patch.object(cli, "audio_diagnostics", return_value=facts), patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main(["doctor"]), 1)

    def test_module_check_command(self):
        with patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(cli.main(["module", "check", "kayden.clock"]), 0)
        self.assertIn("Tools: current_time", output.getvalue())

    def test_module_check_rejects_invalid_options(self):
        with patch("sys.stderr", io.StringIO()) as errors:
            self.assertEqual(cli.main(["module", "check", "kayden.clock", "--options", "[]"]), 1)
        self.assertIn("JSON object", errors.getvalue())

    def test_module_check_verbose_shows_traceback(self):
        with patch("sys.stderr", io.StringIO()) as errors:
            self.assertEqual(cli.main(["module", "check", "kayden.clock", "--options", "[]",
                                       "--verbose"]), 1)
        self.assertIn("Traceback", errors.getvalue())


if __name__ == "__main__":
    unittest.main()

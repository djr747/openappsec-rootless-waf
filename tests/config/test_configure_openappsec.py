import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/image/configure-openappsec.py"


class ConfigureOpenAppsecTests(unittest.TestCase):
    def run_configure(self, debug):
        with tempfile.TemporaryDirectory() as temp_dir:
            seed = Path(temp_dir)
            (seed / "cp-nano-prometheus-conf.json").write_text('{"connection": {}}\n')
            (seed / "cp-nano-prometheus-debug-conf.json").write_text(
                json.dumps(debug) + "\n"
            )
            (seed / "settings.json").write_text('{"agentSettings": []}\n')
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(seed)],
                capture_output=True,
                text=True,
                check=False,
            )
            debug_path = seed / "cp-nano-prometheus-debug-conf.json"
            configured_debug = json.loads(debug_path.read_text())
            return result, configured_debug

    def test_empty_debug_list_is_accepted(self):
        result, configured = self.run_configure({"Debug": []})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(configured["Debug"], [])

    def test_non_list_debug_is_rejected(self):
        result, _ = self.run_configure({"Debug": {}})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Debug must be a list", result.stderr)

    def test_non_object_debug_entry_is_rejected(self):
        result, _ = self.run_configure({"Debug": [None]})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Debug entries must be objects", result.stderr)

    def test_non_object_debug_stream_is_rejected(self):
        result, _ = self.run_configure({"Debug": [{"Streams": [None]}]})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Debug stream entries must be objects", result.stderr)

    def test_missing_debug_list_is_accepted(self):
        result, configured = self.run_configure({})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Debug", configured)

    def test_existing_debug_streams_are_updated(self):
        result, configured = self.run_configure(
            {"Debug": [{"Streams": [{"D_PROMETHEUS": "Info"}]}]}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            configured["Debug"][0]["Streams"][0]["D_PROMETHEUS"], "Trace"
        )


if __name__ == "__main__":
    unittest.main()

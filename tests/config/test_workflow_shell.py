from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


class WorkflowShellTests(unittest.TestCase):
    def test_rootless_connection_steps_fail_fast(self) -> None:
        for relative in (".github/workflows/ci.yml", ".github/workflows/release.yml"):
            workflow = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
            steps = [
                step
                for job in workflow["jobs"].values()
                for step in job.get("steps", [])
                if step.get("name") == "Connect rootless Docker to the runner's systemd user bus"
            ]
            self.assertTrue(steps, relative)
            for step in steps:
                with self.subTest(workflow=relative, step=step["name"]):
                    self.assertTrue(step["run"].startswith("set -Eeuo pipefail\n"), step["run"])

    def test_e2e_helpers_do_not_use_busybox_inside_containers(self) -> None:
        for relative in ("tests/e2e/run.sh", "tests/e2e/lib.sh"):
            text = (ROOT / relative).read_text(encoding="utf-8")
            with self.subTest(relative=relative):
                self.assertNotIn("/bin/busybox", text)


if __name__ == "__main__":
    unittest.main()

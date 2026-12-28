import os
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/vm/prepare-rootless-layout.sh"
PATH_VARIABLES = (
    "WAF_STATE_ROOT",
    "WAF_SECRET_ROOT",
    "WAF_ACME_CONFIG_PATH",
    "WAF_AGENT_TOKEN_FILE",
    "WAF_CROWDSEC_CONFIG_PATH",
)


class PrepareRootlessLayoutTests(unittest.TestCase):
    def run_layout(self, overrides):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            fake_bin = temp / "bin"
            fake_bin.mkdir()
            (temp / "nested").mkdir()
            call_log = temp / "calls.log"
            commands = {
                "id": "#!/bin/sh\ncase \"$1\" in -u|-g) printf '65532\\n' ;; *) printf '65532\\n' ;; esac\n",
                "install": "#!/bin/sh\nprintf 'install %s\\n' \"$*\" >> \"$CALL_LOG\"\n",
                "setfacl": "#!/bin/sh\nprintf 'setfacl %s\\n' \"$*\" >> \"$CALL_LOG\"\n",
                # Keep the pre-fix parent walk finite when given a relative path.
                "dirname": "#!/bin/sh\nprintf '/\\n'\n",
            }
            for name, contents in commands.items():
                command = fake_bin / name
                command.write_text(contents)
                command.chmod(0o755)

            values = {
                "WAF_STATE_ROOT": str(temp / "state"),
                "WAF_SECRET_ROOT": str(temp / "secrets"),
                "WAF_ACME_CONFIG_PATH": str(temp / "acme.json"),
                "WAF_AGENT_TOKEN_FILE": str(temp / "token"),
                "WAF_CROWDSEC_CONFIG_PATH": str(temp / "crowdsec.conf"),
            }
            for name in (
                "WAF_ACME_CONFIG_PATH",
                "WAF_AGENT_TOKEN_FILE",
                "WAF_CROWDSEC_CONFIG_PATH",
            ):
                Path(values[name]).write_text("fixture\n")
            values.update(
                {
                    key: value.replace("{temp}", str(temp))
                    for key, value in overrides.items()
                }
            )
            for name in (
                "WAF_ACME_CONFIG_PATH",
                "WAF_AGENT_TOKEN_FILE",
                "WAF_CROWDSEC_CONFIG_PATH",
            ):
                candidate = Path(values[name])
                if not candidate.is_absolute():
                    candidate = temp / candidate
                elif ".." in candidate.parts:
                    candidate = candidate.resolve()
                candidate.parent.mkdir(parents=True, exist_ok=True)
                candidate.write_text("fixture\n")

            env = os.environ.copy()
            env.update(values)
            env.update(
                {
                    "PATH": str(fake_bin) + os.pathsep + env["PATH"],
                    "WAF_SUBUID_START": "100000",
                    "WAF_RUNTIME_USER": "waf-runtime",
                    "CALL_LOG": str(call_log),
                }
            )
            result = subprocess.run(
                ["bash", str(SCRIPT)],
                cwd=temp,
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            calls = call_log.read_text() if call_log.exists() else ""
            return result, calls

    def assert_rejected_before_mutation(self, variable, value):
        result, calls = self.run_layout({variable: value})
        self.assertNotEqual(result.returncode, 0, (variable, value, result.stdout, result.stderr))
        self.assertRegex(result.stderr, r"absolute|normalized", (variable, value, result.stderr))
        self.assertEqual(calls, "", (variable, value, calls))

    def test_rejects_relative_paths_before_mutation(self):
        for variable in PATH_VARIABLES:
            with self.subTest(variable=variable):
                self.assert_rejected_before_mutation(variable, "relative-path")

    def test_rejects_parent_components_before_mutation(self):
        for variable in PATH_VARIABLES:
            with self.subTest(variable=variable):
                self.assert_rejected_before_mutation(variable, "{temp}/nested/../target")


if __name__ == "__main__":
    unittest.main()

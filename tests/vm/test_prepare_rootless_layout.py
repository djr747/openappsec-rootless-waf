import os
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/vm/prepare-rootless-layout.sh"
PATH_VARIABLES = (
    "WAF_PROJECT_ROOT",
    "WAF_STATE_ROOT",
    "WAF_SECRET_ROOT",
    "WAF_ACME_CONFIG_PATH",
    "WAF_AGENT_TOKEN_FILE",
    "WAF_CROWDSEC_CONFIG_PATH",
)


class PrepareRootlessLayoutTests(unittest.TestCase):
    def run_layout(
        self,
        overrides,
        use_env_file=False,
        env_file_extra="",
        return_context=False,
        env_file_prefix="",
    ):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            fake_bin = temp / "bin"
            fake_bin.mkdir()
            (temp / "nested").mkdir()
            (temp / "state").mkdir()
            (temp / "state/nested").mkdir()
            (temp / "secrets").mkdir()
            (temp / "secrets/nested").mkdir()
            call_log = temp / "calls.log"
            commands = {
                "id": "#!/bin/sh\ncase \"$1\" in -u|-g) printf '65532\\n' ;; *) printf '65532\\n' ;; esac\n",
                "install": "#!/bin/sh\nprintf 'install %s\\n' \"$*\" >> \"$CALL_LOG\"\n",
                "setfacl": "#!/bin/sh\nprintf 'setfacl %s\\n' \"$*\" >> \"$CALL_LOG\"\n",
            }
            for name, contents in commands.items():
                command = fake_bin / name
                command.write_text(contents)
                command.chmod(0o755)

            values = {
                "WAF_PROJECT_ROOT": str(temp / "project"),
                "WAF_STATE_ROOT": str(temp / "state"),
                "WAF_SECRET_ROOT": str(temp / "secrets"),
                "WAF_ACME_CONFIG_PATH": str(temp / "secrets/acme.json"),
                "WAF_AGENT_TOKEN_FILE": str(temp / "secrets/token"),
                "WAF_CROWDSEC_CONFIG_PATH": str(temp / "secrets/crowdsec.conf"),
            }
            project = Path(values["WAF_PROJECT_ROOT"])
            policy = project / "deployment/appsec/local_policy.yaml"
            route_directory = project / "deployment/nginx/conf.d"
            policy.parent.mkdir(parents=True, exist_ok=True)
            route_directory.mkdir(parents=True, exist_ok=True)
            policy.write_text("policy\n")
            (route_directory / "00-shared.conf").write_text("events {}\n")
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
                    "WAF_ALLOWED_PROJECT_ROOT": str(temp / "project"),
                    "WAF_ALLOWED_STATE_ROOT": str(temp / "state"),
                    "WAF_ALLOWED_SECRET_ROOT": str(temp / "secrets"),
                    "CALL_LOG": str(call_log),
                }
            )
            if use_env_file:
                env_file = temp / "deployment.env"
                env_file.write_text(
                    env_file_extra
                    + "\n"
                    + "\n".join(f"{env_file_prefix}{name}={values[name]}" for name in PATH_VARIABLES)
                    + "\n",
                    encoding="utf-8",
                )
                for name in PATH_VARIABLES:
                    env.pop(name, None)
                command = ["bash", str(SCRIPT), "--env-file", str(env_file)]
            else:
                command = ["bash", str(SCRIPT)]
            result = subprocess.run(
                command,
                cwd=temp,
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            calls = call_log.read_text() if call_log.exists() else ""
            if return_context:
                return result, calls, temp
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

    def test_env_file_is_read_as_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            marker = Path(temp_dir) / "env-file-was-executed"
            result, _ = self.run_layout(
                {},
                use_env_file=True,
                env_file_extra=f"WAF_UNRELATED=$(touch {marker})",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(marker.exists())
            self.assertIn("Rootless bind-mount paths prepared", result.stdout)

    def test_env_file_rejects_unsupported_syntax_before_mutation(self):
        cases = (
            (
                "quoted",
                {"WAF_CROWDSEC_CONFIG_PATH": '"{temp}/project/crowdsec.conf"'},
                "",
                "Quoted",
            ),
            ("export", {}, "export ", "Unsupported"),
            (
                "expansion",
                {"WAF_CROWDSEC_CONFIG_PATH": "{temp}/project/$(touch should-not-run).conf"},
                "",
                "expansion",
            ),
        )
        for name, overrides, prefix, message in cases:
            with self.subTest(name=name):
                result, calls = self.run_layout(
                    overrides,
                    use_env_file=True,
                    env_file_prefix=prefix,
                )
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertRegex(result.stderr, message)
                self.assertEqual(calls, "")

    def test_private_configuration_gets_mapped_uid_acl(self):
        result, calls = self.run_layout({})
        self.assertEqual(result.returncode, 0, result.stderr)
        mapped_uid = 100000 + 65531
        self.assertRegex(
            calls,
            rf"setfacl -m u:{mapped_uid}:r-- .*/deployment/appsec/local_policy.yaml",
        )
        self.assertRegex(
            calls,
            rf"setfacl -m u:{mapped_uid}:r-x .*/deployment/nginx/conf.d(?:\n|$)",
        )
        self.assertRegex(
            calls,
            rf"setfacl -m u:{mapped_uid}:r-- .*/deployment/nginx/conf.d/00-shared.conf",
        )
    def test_env_file_rejects_paths_outside_allowed_roots_before_mutation(self):
        result, calls, _ = self.run_layout(
            {"WAF_CROWDSEC_CONFIG_PATH": "{temp}/outside.conf"},
            use_env_file=True,
            return_context=True,
        )
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stderr, "allowed root")
        self.assertEqual(calls, "")

    def test_env_file_rejects_private_files_outside_dedicated_roots(self):
        result, calls = self.run_layout(
            {"WAF_CROWDSEC_CONFIG_PATH": "{temp}/.ssh/id_rsa"},
            use_env_file=True,
        )
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stderr, "allowed root")
        self.assertEqual(calls, "")

    def test_env_file_rejects_each_root_mismatch_before_mutation(self):
        cases = {
            "WAF_PROJECT_ROOT": "{temp}/project/deployment",
            "WAF_STATE_ROOT": "{temp}/state/nested",
            "WAF_SECRET_ROOT": "{temp}/secrets/nested",
        }
        for variable, value in cases.items():
            with self.subTest(variable=variable):
                result, calls = self.run_layout(
                    {variable: value},
                    use_env_file=True,
                )
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertRegex(result.stderr, "must equal its dedicated allowed root")
                self.assertEqual(calls, "")

    def test_env_file_rejects_secret_files_in_project_root(self):
        for variable in (
            "WAF_ACME_CONFIG_PATH",
            "WAF_AGENT_TOKEN_FILE",
            "WAF_CROWDSEC_CONFIG_PATH",
        ):
            with self.subTest(variable=variable):
                result, calls = self.run_layout(
                    {variable: "{temp}/project/private.conf"},
                    use_env_file=True,
                )
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertRegex(result.stderr, "path must be within allowed root")
                self.assertEqual(calls, "")

    def test_parent_traverse_acls_stay_within_allowed_root(self):
        result, calls, temp = self.run_layout({}, return_context=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        mapped_uid = 100000 + 65531
        traverse_paths = [
            line.rsplit(" ", 1)[1]
            for line in calls.splitlines()
            if line.startswith(f"setfacl -m u:{mapped_uid}:--x ")
        ]
        self.assertTrue(traverse_paths, calls)
        for path in traverse_paths:
            self.assertTrue(Path(path).is_relative_to(temp), path)


if __name__ == "__main__":
    unittest.main()

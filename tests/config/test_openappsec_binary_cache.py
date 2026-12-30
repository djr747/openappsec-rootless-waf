from pathlib import Path
import json
import os
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class OpenAppSecBinaryCacheTests(unittest.TestCase):
    def test_binary_helper_exports_and_validates_arm64_installers(self):
        script = ROOT / "scripts/image/build-openappsec.sh"
        self.assertTrue(script.exists(), "missing ARM64 OpenAppSec binary build helper")
        text = script.read_text(encoding="utf-8")
        dockerfile = (ROOT / "docker/waf/Dockerfile").read_text(encoding="utf-8")
        self.assertIn("docker buildx build", text)
        self.assertIn("--platform linux/arm64", text)
        self.assertIn("--target openappsec-binaries", text)
        self.assertIn("type=local,dest=", text)
        self.assertIn("install-cp-nano-agent-cache.sh", text)
        self.assertIn("FROM scratch AS openappsec-binaries", dockerfile)
        self.assertIn(
            "COPY --from=openappsec-arm64-source /output/nano-service-installers/ /output/nano-service-installers/",
            dockerfile,
        )

    def test_binary_helper_passes_every_dockerfile_base_argument(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            log = root / "docker.jsonl"
            output = root / "payload"
            docker = fake_bin / "docker"
            docker.write_text(
                """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

with open(os.environ["FAKE_DOCKER_LOG"], "a", encoding="utf-8") as stream:
    stream.write(json.dumps(sys.argv[1:]) + "\\n")
output_arg = next((arg for arg in sys.argv if arg.startswith("type=local,dest=")), None)
if output_arg:
    destination = Path(output_arg.removeprefix("type=local,dest="))
    installers = destination / "output" / "nano-service-installers"
    (installers / "bin").mkdir(parents=True)
    for name in (
        "install-cp-nano-agent.sh",
        "install-cp-nano-attachment-registration-manager.sh",
        "install-cp-nano-agent-cache.sh",
        "install-cp-nano-service-http-transaction-handler.sh",
        "install-cp-nano-service-prometheus.sh",
    ):
        (installers / name).write_text("fixture", encoding="utf-8")
    (installers / "bin" / "yq").write_text("fixture", encoding="utf-8")
    (installers / "bin" / "yq").chmod(0o755)
""",
                encoding="utf-8",
            )
            docker.chmod(0o755)
            environment = os.environ.copy()
            environment["PATH"] = str(fake_bin) + os.pathsep + environment["PATH"]
            environment["FAKE_DOCKER_LOG"] = str(log)
            result = subprocess.run(
                ["bash", "scripts/image/build-openappsec.sh", "arm64", str(output)],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            command = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
            build_args = [
                command[index + 1]
                for index, argument in enumerate(command)
                if argument == "--build-arg"
            ]
            for name in (
                "OPENAPPSEC_SOURCE_AMD64",
                "OPENAPPSEC_SOURCE_ARM64",
                "OPENAPPSEC_SOURCE_REPOSITORY",
                "DHI_BUILD",
                "GO_BUILD",
                "DHI_RUNTIME",
            ):
                self.assertTrue(
                    any(argument.startswith(f"{name}=") and argument.split("=", 1)[1] for argument in build_args),
                    f"missing non-empty {name} build argument: {command}",
                )


if __name__ == "__main__":
    unittest.main()

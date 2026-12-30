import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class ImageBuildCacheTests(unittest.TestCase):
    def run_build(self, **overrides):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            log = root / "docker.jsonl"
            scripts = {
                "docker": "#!/usr/bin/env python3\nimport json, os, sys\nwith open(os.environ['FAKE_DOCKER_LOG'], 'a') as stream:\n    stream.write(json.dumps(sys.argv[1:]) + '\\n')\n",
                "git": "#!/usr/bin/env python3\nimport os, sys\nif len(sys.argv) > 1 and sys.argv[1] == 'clone':\n    os.makedirs(sys.argv[-1], exist_ok=True)\n",
                "tar": "#!/usr/bin/env python3\nimport os, sys\nif '-C' in sys.argv:\n    target = sys.argv[sys.argv.index('-C') + 1]\n    os.makedirs(target, exist_ok=True)\n    with open(os.path.join(target, 'attachment.txt'), 'w') as stream:\n        stream.write('attachment')\n",
            }
            for name, content in scripts.items():
                path = fake_bin / name
                path.write_text(content)
                path.chmod(0o755)
            environment = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith("DOCKER_")
            }
            environment.update(
                {
                    "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                    "TMPDIR": str(root),
                    "FAKE_DOCKER_LOG": str(log),
                }
            )
            environment.update(overrides)
            result = subprocess.run(
                ["bash", "scripts/image/build.sh", "waf", "example.invalid/waf:test"],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
            )
            commands = []
            if log.exists():
                commands = [json.loads(line) for line in log.read_text().splitlines()]
            return result, commands

    def test_buildx_forwards_gha_cache_and_archive_output(self):
        result, commands = self.run_build(
            DOCKER_BUILDX="1",
            DOCKER_PLATFORMS="linux/arm64",
            DOCKER_PUSH="0",
            DOCKER_CACHE_FROM="type=gha,scope=waf-arm64",
            DOCKER_CACHE_TO="type=gha,mode=max,scope=waf-arm64,ignore-error=true",
            DOCKER_OUTPUT_FILE="/tmp/waf-arm64.tar",
            DOCKER_PROVENANCE="false",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        command = commands[-1]
        self.assertEqual(command[:2], ["buildx", "build"])
        self.assertIn("linux/arm64", command)
        self.assertIn("type=gha,scope=waf-arm64", command)
        self.assertIn("type=gha,mode=max,scope=waf-arm64,ignore-error=true", command)
        self.assertIn("type=docker,dest=/tmp/waf-arm64.tar", command)
        self.assertIn("--provenance=false", command)
        self.assertNotIn("--load", command)
        self.assertNotIn("--push", command)

    def test_buildx_forwards_prebuilt_arm64_binary_context(self):
        with tempfile.TemporaryDirectory() as temporary:
            binaries = Path(temporary) / "binaries"
            installers = binaries / "output" / "nano-service-installers"
            (installers / "bin").mkdir(parents=True)
            for name in (
                "install-cp-nano-agent.sh",
                "install-cp-nano-attachment-registration-manager.sh",
                "install-cp-nano-agent-cache.sh",
                "install-cp-nano-service-http-transaction-handler.sh",
                "install-cp-nano-service-prometheus.sh",
            ):
                (installers / name).write_text("#!/bin/sh\n", encoding="utf-8")
            (installers / "bin" / "yq").write_text("#!/bin/sh\n", encoding="utf-8")
            (installers / "bin" / "yq").chmod(0o755)
            result, commands = self.run_build(
                DOCKER_BUILDX="1",
                DOCKER_PLATFORMS="linux/arm64",
                DOCKER_PUSH="0",
                DOCKER_OUTPUT_FILE="/tmp/waf-arm64.tar",
                DOCKER_PROVENANCE="false",
                OPENAPPSEC_ARM64_BINARIES_DIR=str(binaries),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(
                f"openappsec-arm64-source={binaries}",
                commands[-1],
            )

    def test_default_build_forwards_docker_tags_without_buildx(self):
        result, commands = self.run_build(
            DOCKER_BUILDX="0",
            DOCKER_TAGS="example.invalid/waf:one example.invalid/waf:two",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        command = commands[-1]
        self.assertEqual(command[:2], ["build", "--pull"])
        self.assertEqual(
            [command[index + 1] for index, value in enumerate(command) if value == "--tag"],
            ["example.invalid/waf:one", "example.invalid/waf:two"],
        )

    def test_cache_and_archive_options_require_buildx(self):
        for option in (
            {"DOCKER_CACHE_FROM": "type=gha,scope=waf-amd64"},
            {"DOCKER_CACHE_TO": "type=gha,mode=max,scope=waf-amd64"},
            {"DOCKER_OUTPUT_FILE": "/tmp/waf-amd64.tar"},
            {"DOCKER_PROVENANCE": "false"},
        ):
            with self.subTest(option=option):
                result, _ = self.run_build(DOCKER_BUILDX="0", **option)
                self.assertEqual(result.returncode, 2)
                self.assertIn("requires DOCKER_BUILDX=1", result.stderr)

    def test_archive_output_rejects_push_and_multiplatform_builds(self):
        for overrides in (
            {
                "DOCKER_PLATFORMS": "linux/amd64",
                "DOCKER_PUSH": "1",
                "DOCKER_OUTPUT_FILE": "/tmp/waf-amd64.tar",
            },
            {
                "DOCKER_PLATFORMS": "linux/amd64,linux/arm64",
                "DOCKER_PUSH": "0",
                "DOCKER_OUTPUT_FILE": "/tmp/waf-multi.tar",
            },
        ):
            with self.subTest(overrides=overrides):
                result, _ = self.run_build(DOCKER_BUILDX="1", **overrides)
                self.assertEqual(result.returncode, 2)
                self.assertIn("DOCKER_OUTPUT_FILE", result.stderr)


if __name__ == "__main__":
    unittest.main()

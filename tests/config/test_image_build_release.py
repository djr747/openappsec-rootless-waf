import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class ImageBuildReleaseTests(unittest.TestCase):
    def test_buildx_release_mode_passes_platform_tags_push_and_metadata(self):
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
            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                    "TMPDIR": str(root),
                    "FAKE_DOCKER_LOG": str(log),
                    "DOCKER_BUILDX": "1",
                    "DOCKER_PLATFORMS": "linux/amd64,linux/arm64",
                    "DOCKER_PUSH": "1",
                    "DOCKER_TAGS": "ghcr.io/djr747/openappsec-rootless-waf:1.2.3 ghcr.io/djr747/openappsec-rootless-waf:1.2",
                    "DOCKER_METADATA_FILE": str(root / "metadata.json"),
                }
            )
            result = subprocess.run(
                ["bash", "scripts/image/build.sh", "waf", "example.invalid/waf:1.2.3"],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            commands = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertTrue(commands, "docker was not invoked")
            command = commands[-1]
            self.assertEqual(command[:2], ["buildx", "build"], command)
            self.assertIn("--platform", command)
            self.assertIn("linux/amd64,linux/arm64", command)
            self.assertIn("--push", command)
            self.assertIn("--metadata-file", command)
            self.assertIn("--provenance=true", command)
            self.assertGreaterEqual(command.count("--tag"), 2)

    def test_buildx_requires_platforms(self):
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
            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                    "TMPDIR": str(root),
                    "FAKE_DOCKER_LOG": str(log),
                    "DOCKER_BUILDX": "1",
                    "DOCKER_PUSH": "1",
                }
            )
            result = subprocess.run(
                ["bash", "scripts/image/build.sh", "waf", "example.invalid/waf:1.2.3"],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("DOCKER_PLATFORMS is required", result.stderr)

    def test_buildx_rejects_invalid_push_value(self):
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
            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                    "TMPDIR": str(root),
                    "FAKE_DOCKER_LOG": str(log),
                    "DOCKER_BUILDX": "1",
                    "DOCKER_PLATFORMS": "linux/amd64",
                    "DOCKER_PUSH": "invalid",
                }
            )
            result = subprocess.run(
                ["bash", "scripts/image/build.sh", "waf", "example.invalid/waf:1.2.3"],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("DOCKER_PUSH must be 0 or 1", result.stderr)

    def test_metadata_file_requires_buildx(self):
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
            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                    "TMPDIR": str(root),
                    "FAKE_DOCKER_LOG": str(log),
                    "DOCKER_BUILDX": "0",
                    "DOCKER_METADATA_FILE": str(root / "metadata.json"),
                }
            )
            result = subprocess.run(
                ["bash", "scripts/image/build.sh", "waf", "example.invalid/waf:1.2.3"],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("DOCKER_METADATA_FILE requires DOCKER_BUILDX=1", result.stderr)

    def test_buildx_load_mode_single_platform(self):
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
            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                    "TMPDIR": str(root),
                    "FAKE_DOCKER_LOG": str(log),
                    "DOCKER_BUILDX": "1",
                    "DOCKER_PLATFORMS": "linux/amd64",
                    "DOCKER_PUSH": "0",
                }
            )
            result = subprocess.run(
                ["bash", "scripts/image/build.sh", "waf", "example.invalid/waf:1.2.3"],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            commands = [json.loads(line) for line in log.read_text().splitlines()]
            command = commands[-1]
            self.assertIn("--load", command)
            self.assertNotIn("--push", command)

    def test_buildx_rejects_multiplatform_without_push(self):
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
            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": str(fake_bin) + os.pathsep + environment["PATH"],
                    "TMPDIR": str(root),
                    "FAKE_DOCKER_LOG": str(log),
                    "DOCKER_BUILDX": "1",
                    "DOCKER_PLATFORMS": "linux/amd64,linux/arm64",
                    "DOCKER_PUSH": "0",
                }
            )
            result = subprocess.run(
                ["bash", "scripts/image/build.sh", "waf", "example.invalid/waf:1.2.3"],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("DOCKER_PUSH=0 cannot be used with multi-platform builds", result.stderr)


if __name__ == "__main__":
    unittest.main()

from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()

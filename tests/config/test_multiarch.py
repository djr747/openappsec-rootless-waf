from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


class MultiArchitectureImageTests(unittest.TestCase):
    def test_release_publishes_and_verifies_both_platforms(self):
        release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn("  publish-amd64:\n", release)
        self.assertIn("  publish-arm64:\n", release)
        self.assertIn("    runs-on: ubuntu-26.04-arm\n", release)
        self.assertIn("docker buildx imagetools create", release)
        self.assertIn("Verify merged multi-architecture manifest", release)
        self.assertIn("Verified manifest platforms: linux/amd64, linux/arm64", release)
        self.assertNotIn("docker/setup-qemu-action", release)

    def test_architecture_inputs_use_tagged_source_for_both_archs(self):
        inputs = (ROOT / "config/image-build.env").read_text(encoding="utf-8")
        self.assertRegex(
            inputs,
            r"(?m)^OPENAPPSEC_SOURCE_REF=[0-9A-Za-z._-]+$",
        )
        self.assertIn(
            "OPENAPPSEC_SOURCE_REPOSITORY=https://github.com/openappsec/openappsec.git",
            inputs,
        )
        self.assertNotIn("arm64-beta", inputs)
        self.assertNotIn("OPENAPPSEC_SOURCE_AMD64", inputs)
        self.assertNotIn("OPENAPPSEC_SOURCE_ARM64", inputs)
        self.assertNotRegex(inputs, r"(?m)^OPENAPPSEC_SOURCE_REF=ghcr\.io/")

    def test_dockerfile_builds_the_engine_from_source_for_both_archs(self):
        dockerfile = (ROOT / "docker/waf/Dockerfile").read_text(encoding="utf-8")
        for required in (
            "FROM --platform=$TARGETPLATFORM ${DHI_BUILD} AS openappsec-source-build",
            "ARG OPENAPPSEC_SOURCE_REF",
            "git -C /src switch --quiet --detach \"$OPENAPPSEC_SOURCE_REF\"",
            "make package",
            "COPY --from=openappsec-source-build /output/nano-service-installers/ /nano-service-installers/",
        ):
            self.assertIn(required, dockerfile)
        self.assertNotIn("openappsec-amd64-source", dockerfile)
        self.assertNotIn("openappsec-arm64-source", dockerfile)
        self.assertNotIn("selected=/source/amd64", dockerfile)
        self.assertNotIn("selected=/source/arm64", dockerfile)

    def test_source_build_uses_cmake_policy_compatibility(self):
        dockerfile = (ROOT / "docker/waf/Dockerfile").read_text(encoding="utf-8")
        self.assertIn(
            "cmake -DCMAKE_INSTALL_PREFIX=/build_out -DCMAKE_POLICY_VERSION_MINIMUM=3.5 .",
            dockerfile,
        )

    def test_source_build_does_not_install_unavailable_redis_server(self):
        dockerfile = (ROOT / "docker/waf/Dockerfile").read_text(encoding="utf-8")
        stage = dockerfile.split("AS openappsec-source-build", 1)[1].split("\nFROM ", 1)[0]
        self.assertIn("hiredis-dev", stage)
        self.assertIn("redis-8.12-server redis-8.12-tools", stage)
        self.assertIn("test -x /usr/bin/redis-server", stage)
        self.assertIn("test -x /usr/bin/redis-cli", stage)
        self.assertNotRegex(stage, r"(?<![A-Za-z0-9_-])redis(?![A-Za-z0-9_-])")

    def test_e2e_probe_base_is_digest_pinned(self):
        probe = (ROOT / "tests/e2e/probe/Dockerfile").read_text(encoding="utf-8")
        self.assertRegex(probe, r"(?m)^FROM alpine:3\.24@sha256:[0-9a-f]{64}$")

    def test_source_build_has_no_architecture_early_exit(self):
        dockerfile = (ROOT / "docker/waf/Dockerfile").read_text(encoding="utf-8")
        self.assertNotIn('if [ "${TARGETARCH:-}" != "arm64" ]; then exit 0; fi;', dockerfile)

    def test_source_package_output_is_guarded_before_copy(self):
        dockerfile = (ROOT / "docker/waf/Dockerfile").read_text(encoding="utf-8")
        stage = dockerfile.split("AS openappsec-source-build", 1)[1].split("\nFROM ", 1)[0]
        self.assertIn("ls /build_out/install*.sh", stage)
        self.assertIn("OpenAppSec package step did not produce install scripts", stage)
        self.assertLess(
            stage.index("ls /build_out/install*.sh"),
            stage.index("cp /build_out/install*.sh"),
        )

    def test_build_script_forwards_all_architecture_inputs(self):
        script = (ROOT / "scripts/image/build.sh").read_text(encoding="utf-8")
        for name in (
            "OPENAPPSEC_SOURCE_REF",
            "OPENAPPSEC_SOURCE_REPOSITORY",
        ):
            self.assertIn(f"--build-arg \"{name}=${name}\"", script)
        self.assertNotIn("OPENAPPSEC_SOURCE_AMD64", script)
        self.assertNotIn("OPENAPPSEC_SOURCE_ARM64", script)


if __name__ == "__main__":
    unittest.main()
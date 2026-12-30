from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


def job_block(text: str, name: str) -> str:
    lines = text.splitlines()
    try:
        jobs_start = lines.index("jobs:")
        start = lines.index(f"  {name}:", jobs_start + 1)
    except ValueError:
        return ""
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if re.match(r"^  [A-Za-z0-9_-]+:\s*$", lines[index])
        ),
        len(lines),
    )
    return "\n".join(lines[start:end])


class ReleaseMultiArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")

    def test_release_builds_and_publishes_native_per_architecture_images(self):
        for architecture, runner in (("amd64", "ubuntu-24.04"), ("arm64", "ubuntu-26.04-arm")):
            with self.subTest(architecture=architecture):
                build = job_block(self.release, f"build-and-scan-{architecture}")
                self.assertTrue(build, f"missing build-and-scan-{architecture}")
                self.assertIn(f"runs-on: {runner}", build)
                self.assertIn(f"DOCKER_PLATFORMS: linux/{architecture}", build)
                self.assertIn("DOCKER_PUSH: '0'", build)
                self.assertIn("DOCKER_PROVENANCE: 'false'", build)
                self.assertIn(f"type=gha,scope=release-waf-{architecture}", build)
                self.assertIn(
                    f"DOCKER_CACHE_TO: type=gha,mode=max,scope=release-waf-{architecture},ignore-error=true",
                    build,
                )
                self.assertIn("crazy-max/ghaction-github-runtime@", build)
                self.assertLess(
                    build.index("crazy-max/ghaction-github-runtime@"),
                    build.index("bash scripts/image/build.sh"),
                )
                self.assertNotIn("setup-qemu-action", build)

                publisher = job_block(self.release, f"publish-{architecture}")
                self.assertTrue(publisher, f"missing publish-{architecture}")
                self.assertIn(f"runs-on: {runner}", publisher)
                self.assertIn(f"name: release-{architecture}-image", publisher)
                self.assertIn("actions/download-artifact@", publisher)
                self.assertIn("docker load -i", publisher)
                self.assertIn("EXPECTED_IMAGE_ID", publisher)
                self.assertIn(f"$REGISTRY_IMAGE:{architecture}-$VERSION_NUMBER", publisher)
                self.assertIn("docker push", publisher)
                self.assertNotIn("bash scripts/image/build.sh", publisher)

    def test_release_arm64_uses_prebuilt_binary_artifact(self):
        binary = job_block(self.release, "publish-openappsec-arm64")
        self.assertTrue(binary, "missing release ARM64 OpenAppSec binary job")
        self.assertIn("runs-on: ubuntu-26.04-arm", binary)
        self.assertIn("scripts/image/build-openappsec.sh arm64", binary)
        self.assertIn("scope=release-openappsec-arm64", binary)
        self.assertIn("name: release-openappsec-arm64-binaries.tar", binary)
        self.assertIn("path: ${{ runner.temp }}/release-openappsec-arm64-binaries.tar", binary)
        self.assertIn("archive: false", binary)
        self.assertIn("tar -C \"$RUNNER_TEMP/release-openappsec-arm64-binaries\" -cf", binary)

        consumer = job_block(self.release, "build-and-scan-arm64")
        self.assertIn("publish-openappsec-arm64", consumer)
        self.assertIn("name: release-openappsec-arm64-binaries.tar", consumer)
        upload_name = re.search(
            r"^          name: (release-openappsec-arm64-binaries[.]tar)$", binary, re.MULTILINE
        )
        download_name = re.search(
            r"^          name: (release-openappsec-arm64-binaries[.]tar)$",
            consumer,
            re.MULTILINE,
        )
        self.assertIsNotNone(upload_name)
        self.assertIsNotNone(download_name)
        self.assertEqual(upload_name.group(1), download_name.group(1))
        self.assertIn(
            "OPENAPPSEC_ARM64_BINARIES_DIR: ${{ runner.temp }}/release-openappsec-arm64-binaries",
            consumer,
        )
        self.assertIn(
            "DOCKER_CACHE_FROM: type=gha,scope=release-openappsec-arm64 type=gha,scope=release-waf-arm64",
            consumer,
        )
        self.assertIn("path: ${{ runner.temp }}", consumer)
        self.assertIn("tar -C \"$payload\" -xf \"$archive\"", consumer)
        self.assertIn("test -x \"$payload/output/nano-service-installers/bin/yq\"", consumer)
        self.assertLess(
            consumer.index("tar -C \"$payload\" -xf"),
            consumer.index("bash scripts/image/build.sh"),
        )

    def test_release_merges_arch_images_into_public_tags(self):
        job = job_block(self.release, "publish-and-release")
        self.assertIn("imagetools create", job)
        self.assertIn("$REGISTRY_IMAGE:amd64-$VERSION_NUMBER", job)
        self.assertIn("$REGISTRY_IMAGE:arm64-$VERSION_NUMBER", job)
        self.assertIn("--metadata-file", job)
        self.assertIn("containerimage.descriptor", job)
        self.assertIn("imagetools inspect --format '{{json .Manifest}}'", job)
        self.assertIn('expected = {("linux", "amd64"), ("linux", "arm64")}', job)
        self.assertIn('tags+=(--tag "$REGISTRY_IMAGE:$alias")', job)
        self.assertIn("scripts/release_aliases.py", job)
        self.assertNotIn('if [[ "$VERSION_NUMBER" != *-* ]]; then', job)

    def test_release_creates_the_tag_once_before_image_pushes(self):
        self.assertEqual(self.release.count('git push origin "refs/tags/$TAG"'), 1)
        tag_step = self.release.index("- name: Create or verify the release tag")
        first_push = self.release.index("- name: Push the exact scanned AMD64 image")
        self.assertLess(tag_step, first_push)
        self.assertIn("prepare-release-tag:", self.release)

    def test_release_has_no_qemu_or_multiplatform_build(self):
        self.assertNotIn("setup-qemu-action", self.release)
        self.assertNotIn("DOCKER_PLATFORMS: linux/amd64,linux/arm64", self.release)
        self.assertNotIn("Build and push the multi-architecture release image", self.release)


if __name__ == "__main__":
    unittest.main()

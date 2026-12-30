from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


def job_block(text: str, name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  \S|\Z)",
        text,
    )
    return match.group(1) if match else ""


class ReleaseMultiArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")

    def test_release_uses_native_per_architecture_publishers(self):
        for architecture, runner in (("amd64", "ubuntu-24.04"), ("arm64", "ubuntu-26.04-arm")):
            with self.subTest(architecture=architecture):
                job = job_block(self.release, f"publish-{architecture}")
                self.assertIn(f"runs-on: {runner}", job)
                self.assertIn(f"DOCKER_PLATFORMS: linux/{architecture}", job)
                self.assertIn("DOCKER_PUSH: '1'", job)
                self.assertIn("DOCKER_PROVENANCE: 'true'", job)
                self.assertIn(f"DOCKER_CACHE_FROM: type=gha,scope=release-waf-{architecture}", job)
                self.assertIn(
                    f"DOCKER_CACHE_TO: type=gha,mode=max,scope=release-waf-{architecture},ignore-error=true",
                    job,
                )
                self.assertIn(f"$REGISTRY_IMAGE:{architecture}-$VERSION_NUMBER", job)
                self.assertIn("crazy-max/ghaction-github-runtime@", job)
                self.assertLess(job.index("crazy-max/ghaction-github-runtime@"), job.index("bash scripts/image/build.sh"))
                self.assertNotIn("setup-qemu-action", job)

    def test_release_merges_arch_images_into_public_tags(self):
        job = job_block(self.release, "publish-and-release")
        self.assertIn("imagetools create", job)
        self.assertIn("$REGISTRY_IMAGE:amd64-$VERSION_NUMBER", job)
        self.assertIn("$REGISTRY_IMAGE:arm64-$VERSION_NUMBER", job)
        self.assertIn("--metadata-file", job)
        self.assertIn("containerimage.descriptor", job)
        self.assertIn("imagetools inspect --format '{{json .Manifest}}'", job)
        self.assertIn('expected = {("linux", "amd64"), ("linux", "arm64")}', job)
        self.assertIn("--tag \"$REGISTRY_IMAGE:$VERSION_NUMBER\"", job)

    def test_release_creates_the_tag_once_before_image_pushes(self):
        self.assertEqual(self.release.count('git push origin "refs/tags/$TAG"'), 1)
        tag_step = self.release.index("- name: Create or verify the release tag")
        self.assertIn("- name: Build and push the AMD64 release image", self.release)
        first_push = self.release.index("- name: Build and push the AMD64 release image")
        self.assertLess(tag_step, first_push)
        self.assertIn("prepare-release-tag:", self.release)

    def test_release_has_no_qemu_or_multiplatform_build(self):
        self.assertNotIn("setup-qemu-action", self.release)
        self.assertNotIn("DOCKER_PLATFORMS: linux/amd64,linux/arm64", self.release)
        self.assertNotIn("Build and push the multi-architecture release image", self.release)


if __name__ == "__main__":
    unittest.main()

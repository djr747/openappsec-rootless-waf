from pathlib import Path
import unittest

import yaml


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
            if lines[index].startswith("  ")
            and not lines[index].startswith("    ")
            and lines[index].rstrip().endswith(":")
        ),
        len(lines),
    )
    return "\n".join(lines[start:end])


class ReleaseExactImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        cls.workflow = yaml.safe_load(cls.text)

    def job(self, name: str) -> dict:
        return self.workflow["jobs"].get(name, {})

    def test_each_architecture_is_built_scanned_and_tested_before_publish(self) -> None:
        for architecture, runner in (("amd64", "ubuntu-24.04"), ("arm64", "ubuntu-26.04-arm")):
            with self.subTest(architecture=architecture):
                job = self.job(f"build-and-scan-{architecture}")
                self.assertTrue(job, f"missing build-and-scan-{architecture}")
                self.assertEqual(job["runs-on"], runner)
                block = job_block(self.text, f"build-and-scan-{architecture}")
                self.assertIn(f"DOCKER_PLATFORMS: linux/{architecture}", block)
                self.assertIn("DOCKER_PUSH: '0'", block)
                self.assertIn("DOCKER_PROVENANCE: 'false'", block)
                self.assertIn("docker save --output", block)
                self.assertIn("docker image inspect --format '{{.Id}}'", block)
                self.assertIn("snyk test ", block)
                self.assertIn("scripts/snyk_container_gate.py", block)
                self.assertIn("bash tests/e2e/run.sh", block)
                self.assertIn(f"name: release-{architecture}-image", block)
                self.assertIn(f"name: release-{architecture}-sboms", block)

    def test_publishers_reuse_scanned_image_artifacts(self) -> None:
        for architecture in ("amd64", "arm64"):
            with self.subTest(architecture=architecture):
                block = job_block(self.text, f"publish-{architecture}")
                self.assertTrue(block, f"missing publish-{architecture}")
                self.assertIn("actions/download-artifact@", block)
                self.assertIn(f"name: release-{architecture}-image", block)
                self.assertIn("docker load -i", block)
                self.assertIn("docker push", block)
                self.assertIn("EXPECTED_IMAGE_ID", block)
                self.assertNotIn("bash scripts/image/build.sh", block)

    def test_tag_and_publish_require_both_architecture_gates(self) -> None:
        prepare = self.job("prepare-release-tag")
        self.assertIn("build-and-scan-amd64", prepare.get("needs", []))
        self.assertIn("build-and-scan-arm64", prepare.get("needs", []))
        for publisher in ("publish-amd64", "publish-arm64"):
            needs = self.job(publisher).get("needs", [])
            self.assertIn("prepare-release-tag", needs)
            self.assertIn(f"build-and-scan-{'amd64' if publisher.endswith('amd64') else 'arm64'}", needs)

    def test_final_release_does_not_scan_the_manifest_list_after_publish(self) -> None:
        block = job_block(self.text, "publish-and-release")
        self.assertTrue(block)
        self.assertNotIn("published_scan", block)
        self.assertNotIn("snyk container test", block)
        self.assertIn("release-amd64-sboms", block)
        self.assertIn("release-arm64-sboms", block)
        self.assertIn("gh release create", block)

    def test_manual_recovery_requires_main_reachability_for_the_resolved_ref(self) -> None:
        block = job_block(self.text, "detect-version-change")
        self.assertIn('git merge-base --is-ancestor "$RELEASE_REF" origin/main', block)
    def test_docker_inspect_formats_are_not_malformed(self) -> None:
        for valid in (
            "{{.Server.Os}}/{{.Server.Arch}}",
            "{{.Os}}/{{.Architecture}}",
            "{{.Architecture}}/{{.Os}}",
        ):
            self.assertIn(valid, self.text)
        for malformed in (
            "{{.Server.Os}/{{.Server.Arch}}}",
            "{{.Os}/{{.Architecture}}}",
            "{{.Architecture}/{{.Os}}}",
        ):
            self.assertNotIn(malformed, self.text)

    def test_release_artifacts_and_expressions_are_architecture_scoped(self) -> None:
        self.assertNotIn("release-candidate", self.text)
        self.assertNotIn("${ runner.temp }", self.text)
        for architecture in ("amd64", "arm64"):
            block = job_block(self.text, f"build-and-scan-{architecture}")
            self.assertIn(f"IMAGE: openappsec-rootless-waf:release-{architecture}", block)
            self.assertIn(f"name: release-{architecture}-snyk-reports", block)


if __name__ == "__main__":
    unittest.main()

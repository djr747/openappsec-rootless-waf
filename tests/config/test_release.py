import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class ReleaseMetadataTests(unittest.TestCase):
    def test_repository_has_version_changelog_and_release_guide(self):
        for relative in ("VERSION", "CHANGELOG.md", "docs/RELEASE.md"):
            self.assertTrue((ROOT / relative).is_file(), f"missing {relative}")
        version = (ROOT / "VERSION").read_text().strip()
        self.assertRegex(version, r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$")
        changelog = (ROOT / "CHANGELOG.md").read_text()
        self.assertIn(f"## [v{version}] - ", changelog)

    def test_release_script_validates_and_preserves_changelog_notes(self):
        script = ROOT / "scripts/release.py"
        self.assertTrue(script.is_file(), "missing scripts/release.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("1.2.3\n")
            (root / "CHANGELOG.md").write_text(
                "# Changelog\n\n"
                "## [v1.2.3] - 2026-12-28\n\n"
                "### Changed\n"
                "- ci: retain the CI commit in release notes\n"
                "- docs: retain the documentation commit in release notes\n\n"
                "## [v1.2.2] - 2026-12-01\n\n"
                "### Fixed\n- old entry\n"
            )
            validated = subprocess.run(
                [sys.executable, str(script), "validate", "--version-file", str(root / "VERSION"), "--changelog", str(root / "CHANGELOG.md")],
                text=True,
                capture_output=True,
                cwd=root,
                )
            self.assertEqual(validated.returncode, 0, validated.stderr)
            output = root / "RELEASE_NOTES.md"
            noted = subprocess.run(
                [sys.executable, str(script), "notes", "--version-file", str(root / "VERSION"), "--changelog", str(root / "CHANGELOG.md"), "--output", str(output)],
                text=True,
                capture_output=True,
                cwd=root,
                )
            self.assertEqual(noted.returncode, 0, noted.stderr)
            notes = output.read_text()
            self.assertIn("ci: retain the CI commit", notes)
            self.assertIn("docs: retain the documentation commit", notes)
            self.assertNotIn("## [v1.2.2]", notes)

    def test_release_script_rejects_invalid_release_inputs(self):
        script = ROOT / "scripts/release.py"
        self.assertTrue(script.is_file(), "missing scripts/release.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("01.2.3\n")
            (root / "CHANGELOG.md").write_text("# Changelog\n")
            result = subprocess.run(
                [sys.executable, str(script), "validate", "--version-file", str(root / "VERSION"), "--changelog", str(root / "CHANGELOG.md")],
                text=True,
                capture_output=True,
                cwd=root,
                )
            self.assertNotEqual(result.returncode, 0)

    def test_workflows_use_release_readiness_and_changelog_driven_release(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertIn("release-readiness:", ci)
        self.assertIn("scripts/release.py validate", ci)
        release_path = ROOT / ".github/workflows/release.yml"
        self.assertTrue(release_path.is_file(), "missing release workflow")
        release = release_path.read_text()
        for required in (
            "github.event.before",
            "git diff",
            "scripts/release.py validate",
            "scripts/release.py notes",
            "gh release create",
            "packages: write",
            "DOCKER_BUILDX: '1'",
            "DOCKER_PUSH: '1'",
            "snyk-version: v1.1310.0",
            "containerimage.digest",
        ):
            self.assertIn(required, release)
        self.assertNotIn("HEAD~1", release)
        self.assertNotIn("generate_release_notes: true", release)
    def test_release_scan_rejects_execution_errors_before_publish(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("id: container_scan", release)
        self.assertIn('echo "exit-code=$status" >> "$GITHUB_OUTPUT"', release)
        self.assertIn("Validate Snyk scan execution", release)
        self.assertIn("0|1", release)
        self.assertIn("exit 1", release)
        self.assertLess(
            release.index("Validate Snyk scan execution"),
            release.index("Build and push the multi-architecture release image"),
        )
    def test_manual_recovery_pins_tagged_source_and_skips_published_releases(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        for required in (
            "ci-release-pin",
            "refs/tags/ci-release-pin^{commit}",
            "already-released",
            "gh release view",
            "needs.validate-release.outputs.already-released != 'true'",
        ):
            self.assertIn(required, release)
    def test_release_jobs_require_successful_prerequisites(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        build_if = release.split("  build-and-scan-candidate:", 1)[1].split("    runs-on:", 1)[0]
        publish_if = release.split("  publish-and-release:", 1)[1].split("    runs-on:", 1)[0]
        self.assertIn("needs.validate-release.result == 'success'", build_if)
        self.assertIn("needs.validate-release.result == 'success'", publish_if)
        self.assertIn("needs.build-and-scan-candidate.result == 'success'", publish_if)

    def test_existing_tag_is_verified_before_image_push(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        tag_step = release.index("- name: Create or verify the release tag")
        build_step = release.index("- name: Build and push the multi-architecture release image")
        self.assertLess(tag_step, build_step)

    def test_publish_rechecks_existing_tag_from_remote(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        tag_step = release.split("- name: Create or verify the release tag", 1)[1].split("\n      - name:", 1)[0]
        self.assertIn('git fetch --quiet origin "+refs/tags/$TAG:refs/tags/ci-publish-pin"', tag_step)
        self.assertIn("refs/tags/ci-publish-pin^{commit}", tag_step)

    def test_sboms_are_generated_before_release_creation(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        generate = release.index("- name: Generate SBOMs from the published image digest")
        create = release.index("- name: Create the GitHub release")
        self.assertLess(generate, create)
        create_step = release.split("- name: Create the GitHub release", 1)[1]
        self.assertIn("sbom-$VERSION_NUMBER.spdx.json", create_step)
        self.assertIn("sbom-$VERSION_NUMBER.cyclonedx.json", create_step)
        self.assertIn("--verify-tag", create_step)
        self.assertNotIn("gh release upload", release)

    def test_ci_rootless_jobs_export_the_docker_socket(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        blocks = ci.split("- uses: docker/setup-docker-action@")[1:]
        self.assertEqual(len(blocks), 3)
        for block in blocks:
            setup = block.split("\n      - ", 1)[0]
            with self.subTest(setup=setup.splitlines()[0]):
                self.assertIn("rootless: true", setup)
                self.assertIn("set-host: true", setup)

    def test_candidate_scan_uses_rootless_socket_and_saved_image_sboms(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        candidate = release.split("  build-and-scan-candidate:", 1)[1].split("  publish-and-release:", 1)[0]
        setup = candidate.split("- uses: docker/setup-docker-action", 1)[1].split("- name: Log in to Docker Hardened Images", 1)[0]
        self.assertIn("rootless: true", setup)
        self.assertIn("set-host: true", setup)
        self.assertIn('docker save --output "$RUNNER_TEMP/waf-image.tar" "$IMAGE"', candidate)
        self.assertIn("docker-archive:${{ runner.temp }}/waf-image.tar", candidate)
        self.assertIn("if-no-files-found: error", candidate)
        build = candidate.index("- name: Build and export the exact candidate image")
        spdx = candidate.index("- name: Generate SPDX SBOM from the candidate archive")
        cyclonedx = candidate.index("- name: Generate CycloneDX SBOM from the candidate archive")
        upload = candidate.index("- name: Upload candidate SBOM artifacts")
        credentials = candidate.index("- name: Require Snyk credentials")
        socket = candidate.index("- name: Export the rootless Docker socket for Snyk")
        scan = candidate.index("- name: Scan the candidate image with Snyk Container")
        self.assertLess(build, spdx)
        self.assertLess(spdx, cyclonedx)
        self.assertLess(cyclonedx, upload)
        self.assertLess(upload, credentials)
        self.assertLess(credentials, socket)
        self.assertLess(socket, scan)

    def test_release_readiness_mirrors_tag_recovery_state(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("git ls-remote --tags origin", ci)
        self.assertIn("gh release view", ci)
        self.assertIn("already tagged and published", ci)
    def test_release_script_rejects_version_read_outside_workspace(self) -> None:
        script = ROOT / "scripts" / "release.py"
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            workspace = base / "workspace"
            outside = base / "outside"
            workspace.mkdir()
            outside.mkdir()
            (workspace / "CHANGELOG.md").write_text(
                "# Changelog\n\n## [v1.2.3] - 2026-12-28\n\n### Changed\n- fixture\n"
            )
            (outside / "VERSION").write_text("1.2.3\n")
            result = subprocess.run(
                [sys.executable, str(script), "validate", "--version-file", str(outside / "VERSION"), "--changelog", str(workspace / "CHANGELOG.md")],
                cwd=workspace,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("workspace", result.stderr)

    def test_release_script_rejects_notes_write_outside_workspace(self) -> None:
        script = ROOT / "scripts" / "release.py"
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            workspace = base / "workspace"
            outside = base / "outside"
            workspace.mkdir()
            outside.mkdir()
            (workspace / "VERSION").write_text("1.2.3\n")
            (workspace / "CHANGELOG.md").write_text(
                "# Changelog\n\n## [v1.2.3] - 2026-12-28\n\n### Changed\n- fixture\n"
            )
            output = outside / "RELEASE_NOTES.md"
            result = subprocess.run(
                [sys.executable, str(script), "notes", "--version-file", str(workspace / "VERSION"), "--changelog", str(workspace / "CHANGELOG.md"), "--output", str(output)],
                cwd=workspace,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("workspace", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()

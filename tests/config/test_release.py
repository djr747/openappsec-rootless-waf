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

    def test_release_script_rejects_impossible_changelog_date(self) -> None:
        script = ROOT / "scripts/release.py"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("1.2.3\n")
            (root / "CHANGELOG.md").write_text(
                "# Changelog\n\n## [v1.2.3] - 2026-02-31\n\n### Fixed\n- invalid date fixture\n"
            )
            result = subprocess.run(
                [sys.executable, str(script), "validate", "--version-file", str(root / "VERSION"), "--changelog", str(root / "CHANGELOG.md")],
                cwd=root,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("invalid calendar date", result.stderr)

    def test_release_script_accepts_prerelease_changelog_date(self) -> None:
        script = ROOT / "scripts/release.py"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("1.2.3-rc.1\n")
            (root / "CHANGELOG.md").write_text(
                "# Changelog\n\n## [v1.2.3-rc.1] - 2024-01-01\n\n### Fixed\n- prerelease fixture\n"
            )
            result = subprocess.run(
                [sys.executable, str(script), "validate", "--version-file", str(root / "VERSION"), "--changelog", str(root / "CHANGELOG.md")],
                cwd=root,
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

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
            "DOCKER_PUSH: '0'",
            "docker push",
            "snyk-version: v1.1310.0",
            "containerimage.digest",
            "release-amd64-image",
            "release-arm64-image",
        ):
            self.assertIn(required, release)
        self.assertNotIn("HEAD~1", release)
        self.assertNotIn("generate_release_notes: true", release)
        self.assertNotIn("published_scan", release)
        self.assertNotIn("snyk container test", release)


    def test_release_scan_rejects_execution_errors_before_publish(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("id: container_scan", release)
        self.assertIn('echo "exit-code=$status" >> "$GITHUB_OUTPUT"', release)
        self.assertIn("Validate Snyk scan execution", release)
        self.assertIn("0|1", release)
        self.assertIn("exit 1", release)
        for architecture in ("AMD64", "ARM64"):
            scan = release.index(f"- name: Scan the exact {architecture} image with Snyk Container")
            validation = release.index("- name: Validate Snyk scan execution", scan)
            push = release.index(f"- name: Push the exact scanned {architecture} image")
            self.assertLess(scan, validation)
            self.assertLess(validation, push)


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
        build_if = release.split("  build-and-scan-amd64:\n", 1)[1].split("    runs-on:", 1)[0]
        arm_build_if = release.split("  build-and-scan-arm64:\n", 1)[1].split("    runs-on:", 1)[0]
        publish_if = release.split("  publish-amd64:\n", 1)[1].split("    runs-on:", 1)[0]
        self.assertIn("needs.validate-release.result == 'success'", build_if)
        self.assertIn("needs.publish-openappsec-arm64.result == 'success'", arm_build_if)
        self.assertIn("needs.validate-release.result == 'success'", publish_if)
        self.assertIn("needs.build-and-scan-amd64.result == 'success'", publish_if)


    def test_existing_tag_is_verified_before_image_push(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        tag_step = release.index("- name: Create or verify the release tag")
        push_step = release.index("- name: Push the exact scanned AMD64 image")
        self.assertLess(tag_step, push_step)


    def test_publish_rechecks_existing_tag_from_remote(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        tag_step = release.split("- name: Create or verify the release tag", 1)[1].split("\n      - name:", 1)[0]
        self.assertIn('git fetch --quiet origin "+refs/tags/$TAG:refs/tags/ci-publish-pin"', tag_step)
        self.assertIn("refs/tags/ci-publish-pin^{commit}", tag_step)

    def test_sboms_are_generated_before_release_creation(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        create = release.index("- name: Create the GitHub release")
        for architecture in ("AMD64", "ARM64"):
            generate = release.index(f"- name: Generate SPDX SBOM from the exact {architecture} image archive")
            self.assertLess(generate, create)
        create_step = release.split("- name: Create the GitHub release", 1)[1]
        for architecture in ("amd64", "arm64"):
            self.assertIn(f"sbom-$VERSION_NUMBER-{architecture}.spdx.json", create_step)
            self.assertIn(f"sbom-$VERSION_NUMBER-{architecture}.cyclonedx.json", create_step)
        self.assertIn("--verify-tag", create_step)
        self.assertNotIn("gh release upload", release)
        self.assertNotIn("Generate SBOMs from the published image digest", release)


    def test_ci_rootless_jobs_export_the_docker_socket(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        blocks = ci.split("- uses: docker/setup-docker-action@")[1:]
        self.assertEqual(len(blocks), 3)
        for block in blocks:
            setup = block.split("\n      - ", 1)[0]
            with self.subTest(setup=setup.splitlines()[0]):
                self.assertIn("rootless: true", setup)
                self.assertIn("set-host: true", setup)

    def test_architecture_scans_use_rootless_socket_and_saved_image_sboms(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        for architecture, next_job in (("amd64", "build-and-scan-arm64"), ("arm64", "prepare-release-tag")):
            block = release.split(f"  build-and-scan-{architecture}:\n", 1)[1].split(f"  {next_job}:\n", 1)[0]
            setup = block.split("- uses: docker/setup-docker-action", 1)[1].split("- name: Log in to Docker Hardened Images", 1)[0]
            self.assertIn("rootless: true", setup)
            self.assertIn("set-host: true", setup)
            self.assertIn(f'docker save --output "$RUNNER_TEMP/release-{architecture}-image/image.tar" "$IMAGE"', block)
            self.assertIn(f"docker-archive:${{{{ runner.temp }}}}/release-{architecture}-image/image.tar", block)
            self.assertIn("if-no-files-found: error", block)
            upper = architecture.upper()
            build = block.index(f"- name: Build and export the exact {upper} release candidate")
            spdx = block.index(f"- name: Generate SPDX SBOM from the exact {upper} image archive")
            cyclonedx = block.index(f"- name: Generate CycloneDX SBOM from the exact {upper} image archive")
            upload = block.index(f"- name: Upload {upper} SBOM artifacts")
            credentials = block.index("- name: Require Snyk credentials")
            socket = block.index("- name: Export the rootless Docker socket for Snyk")
            scan = block.index(f"- name: Scan the exact {upper} image with Snyk Container")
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

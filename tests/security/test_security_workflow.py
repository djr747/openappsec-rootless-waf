from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "security.yml"


def run_commands(text: str) -> list[str]:
    """Return normalized inline and block-scalar run commands from a workflow."""
    lines = text.splitlines()
    commands: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.lstrip().startswith("run:"):
            index += 1
            continue
        indent = len(line) - len(line.lstrip())
        value = line.split("run:", 1)[1].strip()
        if value in {"|", ">", "|-", ">-"}:
            index += 1
            block: list[str] = []
            while index < len(lines):
                candidate = lines[index]
                candidate_indent = len(candidate) - len(candidate.lstrip())
                if candidate.strip() and candidate_indent <= indent:
                    break
                block.append(candidate)
                index += 1
            commands.append(" ".join("\n".join(block).replace("\\\n", " ").split()))
            continue
        commands.append(" ".join(value.split()))
        index += 1
    return commands


def step_block(text: str, name: str) -> str:
    """Return one named workflow step, including its properties and run block."""
    marker = f"      - name: {name}"
    start = text.index(marker)
    end = text.find("\n      - name:", start + len(marker))
    return text[start:] if end < 0 else text[start:end]


class SecurityWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.security = WORKFLOW.read_text(encoding="utf-8")
        cls.commands = run_commands(cls.security)

    def test_snyk_code_scans_have_public_repo_association(self) -> None:
        commands = [command for command in self.commands if "snyk code test" in command]
        self.assertEqual(len(commands), 2)
        expected_urls = (
            "${{ github.server_url }}/${{ github.repository }}",
            "https://github.com/openappsec/attachment",
        )
        for command, url in zip(commands, expected_urls, strict=True):
            with self.subTest(url=url):
                self.assertIn("--org=djr747", command)
                self.assertIn(f"--remote-repo-url={url}", command)

    def test_container_scan_uses_docker_test_with_public_repo_association(self) -> None:
        commands = [
            command
            for command in self.commands
            if ("snyk test" in command and "--docker" in command)
            or "snyk container test" in command
        ]
        self.assertEqual(len(commands), 1)
        command = commands[0]
        self.assertIn("snyk test ", command)
        self.assertIn("--docker", command)
        self.assertIn("--org=djr747", command)
        self.assertIn(
            "--remote-repo-url=${{ github.server_url }}/${{ github.repository }}",
            command,
        )
    def test_container_scan_distinguishes_findings_from_execution_errors(self) -> None:
        scan = step_block(self.security, "Scan the built image with Snyk Container")
        self.assertIn("id: container_scan", scan)
        self.assertIn('echo "exit-code=$status" >> "$GITHUB_OUTPUT"', scan)
        validation = step_block(self.security, "Validate Snyk scan execution")
        self.assertIn("if: always()", validation)
        self.assertIn("0|1", validation)
        self.assertIn("exit 1", validation)

    def test_snyk_code_scans_fail_closed_on_findings_or_execution_errors(self) -> None:
        for name in ("Scan repository source with Snyk Code", "Scan pinned attachment source with Snyk Code"):
            scan = step_block(self.security, name)
            self.assertIn("id: snyk_code_", scan)
            self.assertIn('echo "exit-code=$status" >> "$GITHUB_OUTPUT"', scan)
        validation = step_block(self.security, "Validate Snyk Code scan execution")
        self.assertIn("if: always()", validation)
        self.assertIn('REPOSITORY_EXIT_CODE: ${{ steps.snyk_code_repository.outputs.exit-code }}', validation)
        self.assertIn('ATTACHMENT_EXIT_CODE: ${{ steps.snyk_code_attachment.outputs.exit-code }}', validation)
        self.assertIn('if [ "$status" != "0" ]', validation)
        self.assertIn("exit 1", validation)
    def test_container_scan_uses_rootless_socket_and_saved_image_sboms(self) -> None:
        container = self.security.split("  container-cve-scan:", 1)[1]
        setup = container.split("- uses: docker/setup-docker-action", 1)[1].split("- name: Log in to Docker Hardened Images", 1)[0]
        self.assertIn("rootless: true", setup)
        self.assertIn("set-host: true", setup)
        self.assertIn('docker save --output "$RUNNER_TEMP/waf-image.tar" "$IMAGE"', container)
        self.assertIn("docker-archive:${{ runner.temp }}/waf-image.tar", container)
        self.assertIn("if-no-files-found: error", container)
        build = container.index("- name: Build and export the exact hardened WAF image for scanning")
        spdx = container.index("- name: Generate SPDX SBOM")
        cyclonedx = container.index("- name: Generate CycloneDX SBOM")
        upload = container.index("- name: Upload SBOM artifacts")
        credentials = container.index("- name: Require Snyk credentials")
        socket = container.index("- name: Export rootless Docker socket for Snyk CLI")
        scan = container.index("- name: Scan the built image with Snyk Container")
        self.assertLess(build, spdx)
        self.assertLess(spdx, cyclonedx)
        self.assertLess(cyclonedx, upload)
        self.assertLess(upload, credentials)
        self.assertLess(credentials, socket)
        self.assertLess(socket, scan)


if __name__ == "__main__":
    unittest.main()

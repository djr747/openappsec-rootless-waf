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


class SecurityWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.commands = run_commands(WORKFLOW.read_text(encoding="utf-8"))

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
        self.assertTrue(command.startswith("snyk test "), command)
        self.assertIn("--docker", command)
        self.assertIn("--org=djr747", command)
        self.assertIn(
            "--remote-repo-url=${{ github.server_url }}/${{ github.repository }}",
            command,
        )


if __name__ == "__main__":
    unittest.main()

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/release_aliases.py"


def select_aliases(version, *tags):
    result = subprocess.run(
        ["python3", str(SCRIPT), version, *tags],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return result.stdout.splitlines()


class ReleaseAliasTests(unittest.TestCase):
    def test_prerelease_publishes_only_its_exact_tag(self):
        self.assertEqual(
            select_aliases("1.3.0-rc.1", "v1.2.9", "v1.2.10"),
            ["1.3.0-rc.1"],
        )

    def test_older_stable_release_does_not_move_aliases(self):
        self.assertEqual(
            select_aliases("1.2.10", "v1.2.9", "v1.2.10", "v1.3.0"),
            ["1.2.10"],
        )

    def test_newest_stable_release_advances_all_aliases(self):
        self.assertEqual(
            select_aliases("1.3.0", "v1.2.9", "v1.3.0"),
            ["1.3.0", "1.3", "1", "latest"],
        )

    def test_numeric_version_order_is_not_lexicographic(self):
        self.assertEqual(
            select_aliases("1.10.0", "v1.9.9", "v1.10.0"),
            ["1.10.0", "1.10", "1", "latest"],
        )

    def test_invalid_version_fails_closed(self):
        result = subprocess.run(
            ["python3", str(SCRIPT), "not-a-version", "v1.3.0"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid release version", result.stderr)


if __name__ == "__main__":
    unittest.main()

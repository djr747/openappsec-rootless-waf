import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.vm.render_vm_user_data import render_user_data


class RenderUserDataTests(unittest.TestCase):
    def test_render_has_key_only_ssh_and_source_scoped_firewall(self):
        rendered = render_user_data(
            "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGenericKeyNotARealKey operator",
            "$6$fixture-salt$not-a-real-password-hash",
            "198.51.100.0/24,2001:db8:1234::/48",
            "192.0.2.10/32",
        )

        self.assertIn("PasswordAuthentication no", rendered)
        self.assertIn("PermitRootLogin no", rendered)
        self.assertIn("ip saddr 198.51.100.0/24 tcp dport 22 accept", rendered)
        self.assertIn("  - git", rendered)
        self.assertNotIn("certbot", rendered)
        self.assertNotIn("WAF_CERT_ROOT", rendered)
        self.assertIn("policy drop;", rendered)
        self.assertNotIn("tcp dport 18081 accept", rendered)
        self.assertNotIn("tcp dport 19465 accept", rendered)
        self.assertIn("dockerd-rootless-setuptool.sh install", rendered)
        self.assertIn("loginctl enable-linger waf-runtime", rendered)

    def test_rejects_invalid_network_before_rendering(self):
        with self.assertRaisesRegex(ValueError, "administrator source"):
            render_user_data(
                "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGenericKeyNotARealKey operator",
                "$6$fixture-salt$not-a-real-password-hash",
                "not-a-network",
                "192.0.2.10/32",
            )

    def test_rejects_unhashed_admin_password(self):
        with self.assertRaisesRegex(ValueError, "password hash"):
            render_user_data(
                "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGenericKeyNotARealKey operator",
                "plain-text-is-not-accepted",
                "198.51.100.0/24",
                "192.0.2.10/32",
            )

    def test_rejects_multiline_ssh_key(self):
        with self.assertRaisesRegex(ValueError, "single-line"):
            render_user_data(
                "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGenericKeyNotARealKey operator\nmalicious",
                "$6$fixture-salt$not-a-real-password-hash",
                "198.51.100.0/24",
                "192.0.2.10/32",
            )

    def test_cli_refuses_to_overwrite_existing_seed_file(self):
        repo = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            key_file = temp / "key.pub"
            hash_file = temp / "password.hash"
            output = temp / "user-data.yaml"
            key_file.write_text(
                "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGenericKeyNotARealKey operator\\n"
            )
            hash_file.write_text("$6$fixture-salt$not-a-real-password-hash\\n")
            output.write_text("preserve this file\\n")
            result = subprocess.run(
                [
                    sys.executable,
                    str(repo / "scripts/vm/render_vm_user_data.py"),
                    "--ssh-public-key-file",
                    str(key_file),
                    "--admin-password-hash-file",
                    str(hash_file),
                    "--admin-cidrs",
                    "198.51.100.0/24",
                    "--ingress-cidrs",
                    "192.0.2.10/32",
                    "--output",
                    str(output),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_text(), "preserve this file\\n")

    def test_cli_creates_seed_with_private_permissions(self):
        repo = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            key_file = temp / "key.pub"
            hash_file = temp / "password.hash"
            output = temp / "user-data.yaml"
            key_file.write_text(
                "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGenericKeyNotARealKey operator\\n"
            )
            hash_file.write_text("$6$fixture-salt$not-a-real-password-hash\\n")
            result = subprocess.run(
                [
                    sys.executable,
                    str(repo / "scripts/vm/render_vm_user_data.py"),
                    "--ssh-public-key-file",
                    str(key_file),
                    "--admin-password-hash-file",
                    str(hash_file),
                    "--admin-cidrs",
                    "198.51.100.0/24",
                    "--ingress-cidrs",
                    "192.0.2.10/32",
                    "--output",
                    str(output),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)

    def test_rejects_unknown_public_key_type(self):
        with self.assertRaisesRegex(ValueError, "supported single-line"):
            render_user_data(
                "ssh-dss AAAAB3NzaC1kc3MAAACBAFake key",
                "$6$fixture-salt$not-a-real-password-hash",
                "198.51.100.0/24",
                "192.0.2.10/32",
            )

    def test_rejects_empty_or_incomplete_password_hash(self):
        for password_hash in ("$6$", "$y$", "$6$salt$", ""):
            with self.subTest(password_hash=password_hash):
                with self.assertRaisesRegex(ValueError, "password hash"):
                    render_user_data(
                        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGenericKeyNotARealKey operator",
                        password_hash,
                        "198.51.100.0/24",
                        "192.0.2.10/32",
                    )


if __name__ == "__main__":
    unittest.main()

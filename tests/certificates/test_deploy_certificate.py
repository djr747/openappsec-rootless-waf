import os
import subprocess
import tempfile
import unittest
from pathlib import Path


class DeployCertificateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.cert_root = self.root / "certs"
        self.lineage = self.root / "lineage" / "app-one"
        self.lineage.mkdir(parents=True)
        self.script = Path(__file__).resolve().parents[2] / "scripts/certificates/deploy-certificate.sh"

        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=app-one.example.test",
                "-keyout",
                str(self.lineage / "privkey.pem"),
                "-out",
                str(self.lineage / "fullchain.pem"),
            ],
            check=True,
            capture_output=True,
        )
        self.subuid_file = self.root / "subuid"
        self.subuid_file.write_text("waf-runtime:231072:65536\n")
        self.calls = self.root / "docker-calls"
        docker = self.bin_dir / "docker"
        docker.write_text(
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$DOCKER_CALLS\"\n"
            "if [ \"${FAKE_NGINX_FAIL:-0}\" = all ]; then case \"$*\" in *nginx*) exit 1 ;; esac; fi\n"
            "if [ \"${FAKE_NGINX_FAIL:-0}\" = reload ]; then case \"$*\" in *\"-s reload\"*) exit 1 ;; esac; fi\n"
        )
        docker.chmod(0o755)
        setfacl = self.bin_dir / "setfacl"
        setfacl.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$SETFACL_CALLS\"\nexit 0\n")
        setfacl.chmod(0o755)

    def tearDown(self):
        self.temp.cleanup()

    def run_deploy(self, fail="0"):
        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{self.bin_dir}:{env['PATH']}",
                "DOCKER_CALLS": str(self.calls),
                "WAF_CERT_ROOT": str(self.cert_root),
                "WAF_CONTAINER": "waf",
                "WAF_SUBUID_FILE": str(self.subuid_file),
                "WAF_SUBUID_USER": "waf-runtime",
                "SETFACL_CALLS": str(self.root / "setfacl-calls"),
                "RENEWED_LINEAGE": str(self.lineage),
                "FAKE_NGINX_FAIL": str(fail),
            }
        )
        return subprocess.run(["bash", str(self.script)], env=env, capture_output=True, text=True, check=False)

    def test_uses_runtime_account_subuid_mapping_for_certificate_acl(self):
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = (self.root / "setfacl-calls").read_text().splitlines()
        self.assertTrue(any("u:296603:r--" in call for call in calls))

    def test_refuses_missing_runtime_account_subuid_mapping(self):
        self.subuid_file.write_text("other-user:231072:65536\n")
        result = self.run_deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("subordinate UID mapping", result.stderr)
        self.assertFalse((self.cert_root / "app-one").exists())

    def test_installs_cert_and_validates_before_reload(self):
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.cert_root / "app-one/fullchain.pem").is_file())
        self.assertTrue((self.cert_root / "app-one/privkey.pem").is_file())
        calls = self.calls.read_text().splitlines()
        self.assertEqual(len(calls), 2)
        self.assertIn("nginx -t", calls[0])
        self.assertIn("nginx -s reload", calls[1])

    def test_failed_nginx_reload_restores_previous_certificate(self):
        old_dir = self.cert_root / "app-one"
        old_dir.mkdir(parents=True)
        (old_dir / "fullchain.pem").write_text("previous certificate")
        (old_dir / "privkey.pem").write_text("previous key")

        result = self.run_deploy(fail="reload")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((old_dir / "fullchain.pem").read_text(), "previous certificate")
        self.assertEqual((old_dir / "privkey.pem").read_text(), "previous key")
        calls = self.calls.read_text().splitlines()
        self.assertEqual(len(calls), 2)
        self.assertIn("nginx -t", calls[0])
        self.assertIn("nginx -s reload", calls[1])

    def test_failed_nginx_validation_restores_previous_certificate(self):
        old_dir = self.cert_root / "app-one"
        old_dir.mkdir(parents=True)
        (old_dir / "fullchain.pem").write_text("previous certificate")
        (old_dir / "privkey.pem").write_text("previous key")

        result = self.run_deploy(fail="all")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((old_dir / "fullchain.pem").read_text(), "previous certificate")
        self.assertEqual((old_dir / "privkey.pem").read_text(), "previous key")
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
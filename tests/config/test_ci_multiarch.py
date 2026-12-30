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


class CIMultiArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")

    def test_arm64_binary_job_builds_and_caches_prebuilt_payload(self):
        job = job_block(self.ci, "openappsec-binaries-arm64")
        self.assertTrue(job, "missing ARM64 OpenAppSec binary job")
        self.assertIn("runs-on: ubuntu-26.04-arm", job)
        self.assertIn("github.event_name == 'pull_request'", job)
        self.assertIn("github.event_name == 'push' && github.ref == 'refs/heads/main'", job)
        self.assertIn("scripts/image/build-openappsec.sh arm64", job)
        self.assertIn("DOCKER_CACHE_FROM: type=gha,scope=openappsec-arm64", job)
        self.assertIn(
            "DOCKER_CACHE_TO: type=gha,mode=max,scope=openappsec-arm64,ignore-error=true",
            job,
        )
        self.assertIn("name: openappsec-arm64-binaries.tar", job)
        self.assertIn("path: ${{ runner.temp }}/openappsec-arm64-binaries.tar", job)
        self.assertIn("archive: false", job)
        self.assertIn("tar -C \"$RUNNER_TEMP/openappsec-arm64-binaries\" -cf", job)
        self.assertLess(
            job.index("crazy-max/ghaction-github-runtime@"),
            job.index("bash scripts/image/build-openappsec.sh"),
        )

    def test_arm64_image_consumes_prebuilt_binary_artifact(self):
        job = job_block(self.ci, "waf-image-build-arm64")
        self.assertIn("needs: openappsec-binaries-arm64", job)
        self.assertIn("needs.openappsec-binaries-arm64.result == 'success'", job)
        self.assertIn("name: openappsec-arm64-binaries.tar", job)
        upload_name = re.search(
            r"^          name: (openappsec-arm64-binaries[.]tar)$",
            job_block(self.ci, "openappsec-binaries-arm64"),
            re.MULTILINE,
        )
        download_name = re.search(
            r"^          name: (openappsec-arm64-binaries[.]tar)$", job, re.MULTILINE
        )
        self.assertIsNotNone(upload_name)
        self.assertIsNotNone(download_name)
        self.assertEqual(upload_name.group(1), download_name.group(1))
        self.assertIn(
            "OPENAPPSEC_ARM64_BINARIES_DIR: ${{ runner.temp }}/openappsec-arm64-binaries",
            job,
        )
        self.assertIn(
            "DOCKER_CACHE_FROM: type=gha,scope=openappsec-arm64 type=gha,scope=waf-arm64",
            job,
        )
        self.assertIn("path: ${{ runner.temp }}", job)
        self.assertIn("tar -C \"$payload\" -xf \"$archive\"", job)
        self.assertIn("test -x \"$payload/output/nano-service-installers/bin/yq\"", job)
        self.assertLess(job.index("tar -C \"$payload\" -xf"), job.index("bash scripts/image/build.sh"))

    def test_arm64_build_is_native_gated_and_cached(self):
        job = job_block(self.ci, "waf-image-build-arm64")
        self.assertIn("runs-on: ubuntu-26.04-arm", job)
        self.assertIn("github.event_name == 'pull_request'", job)
        self.assertIn("github.event_name == 'push' && github.ref == 'refs/heads/main'", job)
        self.assertNotIn("workflow_dispatch", job)
        self.assertNotIn("setup-qemu-action", job)
        self.assertIn("DOCKER_PLATFORMS: linux/arm64", job)
        self.assertIn("type=gha,scope=waf-arm64", job)
        self.assertIn(
            "DOCKER_CACHE_TO: type=gha,mode=max,scope=waf-arm64,ignore-error=true",
            job,
        )
        self.assertIn("DOCKER_OUTPUT_FILE:", job)
        self.assertIn("DOCKER_PROVENANCE: 'false'", job)
        self.assertIn("crazy-max/ghaction-github-runtime@", job)
        self.assertLess(job.index("crazy-max/ghaction-github-runtime@"), job.index("bash scripts/image/build.sh"))

    def test_amd64_build_has_independent_cache_and_artifact(self):
        job = job_block(self.ci, "waf-image-build-amd64")
        self.assertIn("runs-on: ubuntu-24.04", job)
        self.assertIn("DOCKER_PLATFORMS: linux/amd64", job)
        self.assertIn("DOCKER_CACHE_FROM: type=gha,scope=waf-amd64", job)
        self.assertIn(
            "DOCKER_CACHE_TO: type=gha,mode=max,scope=waf-amd64,ignore-error=true",
            job,
        )
        self.assertIn("name: custom-waf-image-amd64", job)
        self.assertIn("path: ${{ runner.temp }}/waf-image-amd64.tar", job)
        self.assertIn("crazy-max/ghaction-github-runtime@", job)
        self.assertLess(job.index("crazy-max/ghaction-github-runtime@"), job.index("bash scripts/image/build.sh"))

    def test_arm64_e2e_runs_the_exact_arm64_artifact(self):
        job = job_block(self.ci, "waf-enforcement-e2e-arm64")
        self.assertIn("needs: waf-image-build-arm64", job)
        self.assertIn("runs-on: ubuntu-26.04-arm", job)
        self.assertIn("github.event_name == 'pull_request'", job)
        self.assertIn("name: custom-waf-image-arm64", job)
        self.assertIn("WAF_TEST_IMAGE: openappsec-rootless-waf:ci-arm64", job)
        self.assertIn("bash tests/e2e/run.sh", job)

    def test_e2e_uses_architecture_matched_probe_image(self):
        for job_name, architecture in (
            ("waf-enforcement-e2e", "amd64"),
            ("waf-enforcement-e2e-arm64", "arm64"),
        ):
            with self.subTest(job=job_name):
                job = job_block(self.ci, job_name)
                self.assertIn(
                    f"WAF_PROBE_IMAGE: openappsec-rootless-waf:ci-probe-{architecture}",
                    job,
                )
                self.assertIn(f"docker build --platform linux/{architecture}", job)
        run = (ROOT / "tests/e2e/run.sh").read_text(encoding="utf-8")
        self.assertIn('--entrypoint /usr/bin/python3 "$WAF_PROBE_IMAGE"', run)
        self.assertNotIn('--entrypoint /usr/bin/python3 "$reference"', run)

    def test_e2e_rootless_daemons_are_native(self):
        for job_name, architecture in (
            ("waf-enforcement-e2e", "amd64"),
            ("waf-enforcement-e2e-arm64", "arm64"),
        ):
            with self.subTest(job=job_name):
                job = job_block(self.ci, job_name)
                setup = job.index("rootless: true")
                verify = job.index(f"name: Verify native {architecture.upper()} rootless Docker")
                load = job.index("Load and verify the exact")
                self.assertLess(setup, verify)
                self.assertLess(verify, load)
                self.assertIn(f"linux/{architecture}", job[verify:load])

    def test_e2e_does_not_invoke_a_shell_in_the_container(self):
        for relative in ("tests/e2e/run.sh", "tests/e2e/lib.sh"):
            text = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"docker exec[^\n]*\b(?:sh|bash)\b", text),
                relative,
            )


if __name__ == "__main__":
    unittest.main()

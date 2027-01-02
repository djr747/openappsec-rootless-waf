from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]

# GitHub Actions expressions must stay literal; concatenation avoids f-string
# brace escaping turning "${{ ... }}" into "{ ... }".
NAME_EXPR = "${{ steps.payload.outputs.name }}"
SCOPE_EXPR = "${{ steps.payload.outputs.scope }}"
RUNNER_TEMP_EXPR = "${{ runner.temp }}"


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

    def assert_binary_job(self, job, architecture, runner, gated):
        self.assertTrue(job, f"missing {architecture} OpenAppSec binary job")
        self.assertIn(f"runs-on: {runner}", job)
        if gated:
            self.assertIn("github.event_name == 'pull_request'", job)
            self.assertIn("github.event_name == 'push' && github.ref == 'refs/heads/main'", job)
        else:
            # amd64 binaries build on every push and dispatch, not just PR/main.
            self.assertNotIn("github.event_name == 'pull_request'", job)
        self.assertIn(f"scripts/image/build-openappsec.sh {architecture}", job)
        # The payload label encodes architecture, alpine version, OpenAppSec tag
        # and the dev channel so a reused archive cannot cross versions.
        self.assertIn('alpine_version="${DHI_RUNTIME##*:}"', job)
        self.assertIn('if [[ "${GITHUB_REF:-}" != "refs/heads/main" ]]', job)
        self.assertIn(f"openappsec-binaries-{architecture}-alpine%s-oa%s%s", job)
        self.assertIn(f"openappsec-{architecture}-alpine%s-oa%s%s", job)
        # The archive carries an explicit metadata file describing its contents.
        self.assertIn("openappsec-payload.txt", job)
        self.assertIn("printf 'arch=" + architecture + "\\n'", job)
        self.assertIn("-cf \"$archive\" output openappsec-payload.txt", job)
        self.assertIn("name: " + NAME_EXPR + ".tar", job)
        self.assertIn("path: " + RUNNER_TEMP_EXPR + "/" + NAME_EXPR + ".tar", job)
        self.assertIn("archive: false", job)
        self.assertLess(
            job.index("crazy-max/ghaction-github-runtime@"),
            job.index("bash scripts/image/build-openappsec.sh"),
        )

    def test_architecture_binary_jobs_build_and_cache_prebuilt_payload(self):
        self.assert_binary_job(
            job_block(self.ci, "openappsec-binaries-amd64"), "amd64", "ubuntu-24.04", gated=False
        )
        self.assert_binary_job(
            job_block(self.ci, "openappsec-binaries-arm64"), "arm64", "ubuntu-26.04-arm", gated=True
        )

    def assert_image_consumes_prebuilt_artifact(self, job, architecture, binaries_job):
        self.assertIn(f"needs: {binaries_job}", job)
        self.assertIn(f"needs.{binaries_job}.result == 'success'", job)
        # Upload and download both resolve the archive through the same label step.
        self.assertIn("name: " + NAME_EXPR + ".tar", job)
        self.assertIn("path: " + RUNNER_TEMP_EXPR, job)
        self.assertIn('payload="$RUNNER_TEMP/openappsec-binaries"', job)
        self.assertIn('archive="$RUNNER_TEMP/' + NAME_EXPR + '.tar"', job)
        self.assertIn('tar -C "$payload" -xf "$archive"', job)
        self.assertIn('test -x "$payload/output/nano-service-installers/bin/yq"', job)
        self.assertIn(
            "OPENAPPSEC_BINARIES_DIR: " + RUNNER_TEMP_EXPR + "/openappsec-binaries",
            job,
        )
        self.assertIn(
            "DOCKER_CACHE_FROM: type=gha,scope=" + SCOPE_EXPR + " type=gha,scope=waf-" + architecture,
            job,
        )
        self.assertLess(
            job.index('tar -C "$payload" -xf'), job.index("bash scripts/image/build.sh")
        )

    def test_architecture_images_consume_prebuilt_binary_artifact(self):
        self.assert_image_consumes_prebuilt_artifact(
            job_block(self.ci, "waf-image-build-amd64"), "amd64", "openappsec-binaries-amd64"
        )
        self.assert_image_consumes_prebuilt_artifact(
            job_block(self.ci, "waf-image-build-arm64"), "arm64", "openappsec-binaries-arm64"
        )

    def test_architecture_image_builds_are_native_and_cached(self):
        for architecture, runner, gated in (
            ("amd64", "ubuntu-24.04", False),
            ("arm64", "ubuntu-26.04-arm", True),
        ):
            with self.subTest(architecture=architecture):
                job = job_block(self.ci, f"waf-image-build-{architecture}")
                self.assertIn(f"runs-on: {runner}", job)
                if gated:
                    self.assertIn("github.event_name == 'pull_request'", job)
                    self.assertIn("github.event_name == 'push' && github.ref == 'refs/heads/main'", job)
                    self.assertNotIn("workflow_dispatch", job)
                else:
                    # amd64 is not event-gated; it only waits on its producer.
                    self.assertNotIn("github.event_name == 'pull_request'", job)
                    self.assertIn(f"needs.openappsec-binaries-{architecture}.result == 'success'", job)
                self.assertNotIn("setup-qemu-action", job)
                self.assertIn(f"DOCKER_PLATFORMS: linux/{architecture}", job)
                self.assertIn("type=gha,scope=waf-" + architecture, job)
                self.assertIn(
                    "DOCKER_CACHE_TO: type=gha,mode=max,scope=waf-" + architecture + ",ignore-error=true",
                    job,
                )
                self.assertIn("DOCKER_OUTPUT_FILE:", job)
                self.assertIn("DOCKER_PROVENANCE: 'false'", job)
                self.assertIn("name: custom-waf-image-" + architecture, job)
                self.assertIn(
                    "path: " + RUNNER_TEMP_EXPR + "/waf-image-" + architecture + ".tar", job
                )
                self.assertIn("crazy-max/ghaction-github-runtime@", job)
                self.assertLess(
                    job.index("crazy-max/ghaction-github-runtime@"),
                    job.index("bash scripts/image/build.sh"),
                )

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
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


class DeploymentDocumentationTests(unittest.TestCase):
    def test_compose_mounts_private_deployment_copies(self):
        compose = (ROOT / "examples/deployment/compose.yaml").read_text()
        self.assertIn("${WAF_PROJECT_ROOT", compose)
        self.assertIn("/deployment/nginx/conf.d:/etc/nginx/conf.d:ro", compose)
        self.assertIn("/deployment/appsec/local_policy.yaml:/ext/appsec/local_policy.yaml:ro", compose)
        self.assertNotIn("./deployment/", compose)
        self.assertNotIn("./examples/nginx/conf.d:/etc/nginx/conf.d:ro", compose)
        self.assertNotIn("./examples/appsec/local_policy.yaml:/ext/appsec/local_policy.yaml:ro", compose)
        self.assertIn("WAF_PROJECT_ROOT=/opt/waf", (ROOT / "examples/deployment/.env.example").read_text())

    def test_systemd_unit_is_rootless_and_ordered_after_docker(self):
        unit = (ROOT / "scripts/certificates/waf-compose.service").read_text()
        self.assertIn("Requires=docker.service", unit)
        self.assertIn("After=docker.service", unit)
        for directive in ("ExecStart", "ExecStop", "ExecReload"):
            line = next((line for line in unit.splitlines() if line.startswith(directive + "=")), "")
            self.assertIn("--project-directory /opt/waf", line, directive)
            self.assertIn("-f /opt/waf/examples/deployment/compose.yaml", line, directive)

    def test_runbook_prepares_private_inputs_before_layout_helper(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        phase_three = guide.split("## Runbook phase 3", 1)[1].split("## Runbook phase 4", 1)[0]
        self.assertLess(
            phase_three.index("acme-certificates.example.json"),
            phase_three.index("prepare-rootless-layout.sh"),
        )
        self.assertIn("deployment/appsec/local_policy.yaml", phase_three)
        self.assertIn("set -a", guide)
        helper_line = next(
            line for line in guide.splitlines()
            if "/usr/local/sbin/prepare-rootless-layout.sh" in line and not line.strip().startswith("#")
        )
        self.assertIn("/usr/local/sbin/prepare-rootless-layout.sh", helper_line)
        self.assertIn("--env-file /opt/waf/.env", guide)
        self.assertIn("getfacl -p /opt/waf/deployment/appsec/local_policy.yaml", guide)
        phase_four = guide.split("## Runbook phase 4", 1)[1].split("## Runbook phase 5", 1)[0]
        self.assertNotIn("Copy [`../examples/deployment/acme-certificates.example.json`]", phase_four)

    def test_runbook_scopes_fixture_tests_to_image_acceptance(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        phase_four = guide.split("## Runbook phase 4", 1)[1].split("## Runbook phase 5", 1)[0]
        self.assertIn("separate fixture containers", phase_four)
        self.assertIn("do not validate this deployed Compose service", phase_four)
        self.assertNotIn("using `tests/e2e/` and `tests/crowdsec/`", phase_four)

    def test_runbook_creates_named_external_networks(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        phase_three = guide.split("## Runbook phase 3", 1)[1].split("## Runbook phase 4", 1)[0]
        self.assertIn('docker network create "$WAF_APPLICATION_NETWORK"', phase_three)
        self.assertIn('docker network create --subnet="$WAF_MANAGEMENT_SUBNET" "$WAF_MANAGEMENT_NETWORK"', phase_three)
        self.assertIn('WAF_MANAGEMENT_SUBNET="REPLACE_WITH_PRIVATE_MANAGEMENT_SUBNET"', phase_three)

    def test_runbook_layout_commands_use_private_file_context(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        phase_three = guide.split("## Runbook phase 3", 1)[1].split("## Runbook phase 4", 1)[0]
        layout = phase_three.split("The rootless UID mapping", 1)[1].split(
            "The helper validates", 1
        )[0]
        block = layout.split("```bash\n", 1)[1].split("```", 1)[0]
        self.assertTrue(block.lstrip().startswith("sudo install"), block)
        self.assertIn("/usr/local/sbin/prepare-rootless-layout.sh", block)
        self.assertIn("--env-file /opt/waf/.env", block)
        self.assertIn('WAF_ALLOWED_PROJECT_ROOT="/opt/waf"', block)
        self.assertIn('WAF_ALLOWED_STATE_ROOT="/home/waf-runtime/.local/share/waf/state"', block)
        self.assertIn('WAF_ALLOWED_SECRET_ROOT="/home/waf-runtime/.config/waf/secrets"', block)
        self.assertIn("WAF_SUBUID_START", block)
        self.assertNotIn("WAF_ALLOWED_ROOTS=", block)
        self.assertNotIn(". ./.env", block)
        self.assertNotIn("set -a", block)
        self.assertIn("prepare-rootless-layout.sh", block)
        self.assertIn("getfacl -p", block)
        self.assertNotIn("sudo --preserve-env", block)

    def test_runbook_layout_helper_validates_existing_inputs(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        phase_three = guide.split("## Runbook phase 3", 1)[1].split("## Runbook phase 4", 1)[0]
        self.assertIn("Install the helper in a root-owned location", phase_three)
        self.assertIn("The helper validates existing private inputs", phase_three)
        self.assertNotIn(
            "The helper creates persistent agent-state directories and private configuration paths",
            phase_three,
        )

    def test_runbook_buildx_release_inputs_are_complete(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        phase_three = guide.split("## Runbook phase 3", 1)[1].split("## Runbook phase 4", 1)[0]
        buildx = phase_three.split("Ordinary local builds use", 1)[1].split("Create the two", 1)[0]
        for value in (
            "DOCKER_BUILDX=1",
            "DOCKER_PLATFORMS=linux/amd64",
            "DOCKER_PLATFORMS=linux/arm64",
            "DOCKER_PUSH=1",
            "DOCKER_PROVENANCE=true",
            "--preserve-env=DOCKER_BUILDX,DOCKER_PLATFORMS,DOCKER_PUSH,DOCKER_PROVENANCE",
            "amd64-REPLACE_WITH_VERSION",
            "arm64-REPLACE_WITH_VERSION",
            "docker buildx imagetools create",
        ):
            self.assertIn(value, buildx)
        self.assertNotIn("DOCKER_PLATFORMS=linux/amd64,linux/arm64", buildx)
        self.assertIn("BuildKit", guide)

    def test_runbook_documents_arm64_source_network_requirement(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        self.assertIn("GitHub network access", guide)
        self.assertRegex(guide, r"prebuilt\s+payload artifact")

    def test_runbook_pins_source_checkout(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        self.assertIn("WAF_SOURCE_REF", guide)
        self.assertIn('fetch --depth 1 origin "$WAF_SOURCE_REF"', guide)
        self.assertIn("checkout --detach FETCH_HEAD", guide)
        self.assertIn("rev-parse HEAD", guide)
        self.assertNotIn(
            "git clone --depth 1 https://github.com/djr747/openappsec-rootless-waf.git",
            guide,
        )

    def test_runbook_private_edits_use_runtime_user(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        phase_three = guide.split("## Runbook phase 3", 1)[1].split("## Runbook phase 4", 1)[0]
        self.assertIn("Edit private files as `waf-runtime`", phase_three)
        self.assertIn("edit that private copy as `waf-runtime`", phase_three)

    def test_acme_configuration_precedes_container_start(self):
        guide = (ROOT / "docs/virtual-machine.md").read_text()
        edit_position = guide.index("edit that private copy")
        starts = [
            line for line in guide.splitlines()
            if ("docker compose" in line and " up -d" in line)
            or (
                "systemctl --user" in line
                and ("start waf-compose.service" in line or "enable --now waf-compose.service" in line)
            )
        ]
        self.assertTrue(starts)
        self.assertLess(edit_position, guide.index(starts[0]))
        self.assertNotIn("# Edit this private copy with the real ACME account and certificate requests.", guide)

    def test_markdown_relative_links_resolve(self):
        documents = list(ROOT.glob("*.md")) + list((ROOT / "docs").glob("*.md"))
        link_pattern = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        for document in documents:
            for target in link_pattern.findall(document.read_text()):
                target = target.strip().strip("<>")
                if not target or target.startswith(("http://", "https://", "mailto:", "#", "/")):
                    continue
                path = target.split("#", 1)[0]
                if not path:
                    continue
                self.assertTrue((document.parent / path).exists(), f"{document.relative_to(ROOT)} links to missing {target}")

    def test_verified_evidence_and_quota_claims_are_accurate(self):
        for relative in ("docs/requirements.md", "docs/virtual-machine.md"):
            evidence = re.findall(r"666d[0-9a-f]+", (ROOT / relative).read_text())
            self.assertTrue(evidence, relative)
            self.assertTrue(all(len(value) == 64 for value in evidence), relative)
        security = (ROOT / "docs/ci-security.md").read_text()
        self.assertNotIn("not counted as private tests", security)
        self.assertIn("usage page", security)

    def test_deployment_guides_use_private_policy_copy(self):
        for relative in ("README.md", "docs/crowdsec.md", "docs/virtual-machine.md"):
            text = (ROOT / relative).read_text()
            self.assertIn("deployment/appsec/local_policy.yaml", text, relative)
            for line in text.splitlines():
                if "examples/appsec/local_policy.yaml" in line:
                    self.assertNotIn("is mounted read-only", line, relative)
                    self.assertNotIn("Compose mounts this file read-only", line, relative)
                    self.assertNotIn("Compose mounts it read-only", line, relative)


if __name__ == "__main__":
    unittest.main()

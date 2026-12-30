# CI and security scanning

The repository has three workflows with separate jobs for each function: CI, security scanning, and release automation.

## CI workflow

`.github/workflows/ci.yml` runs on pull requests, pushes to `main` and `develop`, and manual dispatch. It includes independent jobs for:

- Go runtime formatting, unit tests, and `go vet`.
- Building and publishing the static WAF runtime binary as a short-lived artifact.
- Building and testing the read-only status UI in a rootless Docker daemon.
- Building the project-owned WAF image with separate native AMD64 and ARM64 jobs, including the pinned open-appsec attachment and NGINX build, then passing each exact per-architecture image artifact to its corresponding end-to-end job.
- Exercising real open-appsec policy enforcement and metrics through the custom image. Each E2E job builds a test-only Alpine Python/curl probe for its own architecture, so the AMD64 vendor reference is never executed on ARM64.
- Running the release-readiness checks for `VERSION`, `CHANGELOG.md`, the release script, workflow structure, deployment documentation, and security workflow invariants.

The WAF image build uses the read-only Docker Hardened Images credentials. It does not push an image to a registry. `waf-image-build-amd64` runs on `ubuntu-24.04`; `waf-image-build-arm64` runs natively on `ubuntu-26.04-arm` only for pull requests and pushes to `main` (develop pushes and manual dispatch build AMD64 only). The direct Buildx steps expose the GitHub Actions runtime and configure independent `type=gha` caches with `mode=max` scopes `waf-amd64` and `waf-arm64`; cache export failures are non-fatal. Each job loads its exact tar artifact into the corresponding rootless E2E job. Every rootless CI Docker setup uses `set-host: true`, so the rootless image save/load and test steps share the action-managed socket.

## Security workflow

`.github/workflows/security.yml` runs for pull requests, pushes to `main` and `develop`, nightly, and manual dispatch. It has separate jobs for:

- CodeQL analysis of Go and C/C++ source. The C/C++ job downloads the pinned attachment revision from the WAF Dockerfile and applies the same patch used by the image build before analysis.
- Snyk Code SAST of repository code and the patched pinned attachment source. This job runs `snyk code test` only; it does not run `snyk test` and therefore does not consume Snyk Open Source dependency-scan quota.
- Snyk Container scanning of the built custom WAF image, with SPDX and CycloneDX SBOM generation from the exact image archive exported by the rootless Docker daemon. The setup action uses `set-host: true`, so the build, `docker save`, SBOM generation, and Snyk scan use the same action-managed socket; the workflow also inspects the exact image tag before scanning. Reports and SBOMs are uploaded before the final gate step.

All Snyk CLI scans pin `--org=djr747` and set `--remote-repo-url` to the public Git URL of the source being scanned. Repository and image scans use this repository's URL; the pinned attachment scan uses `https://github.com/openappsec/attachment`. The container scan uses `snyk test --docker`, the same command shape as `snyk/actions/docker`, because that command supports `--remote-repo-url` while `snyk container test` does not. This follows [Snyk's public-repository test-limit guidance](https://docs.snyk.io/developer-tools/snyk-cli/getting-started-with-the-snyk-cli#running-out-of-tests). CI cannot determine or prove Snyk's billing classification; verify the repository association and any quota changes on Snyk's usage page. The workflow association is covered by `tests/security/test_security_workflow.py`.

The container scanner records Snyk's exit code. Snyk documents exit `0` as a clean scan, exit `1` as a completed scan with vulnerabilities, and exits `2`/`3` as scan failures ([Snyk CLI test exit codes](https://docs.snyk.io/developer-tools/snyk-cli/commands/test)). The workflow rejects a missing status or any exit other than `0`/`1`; exit `1` continues to the JSON gate so vulnerability policy remains explicit. The container gate fails when the Snyk report is missing, empty, malformed, contains a scan error, or explicitly reports `ok: false`. It also fails on any fixable HIGH or CRITICAL finding. Unfixable HIGH and CRITICAL findings remain visible in the report and job summary; they are not hidden or baselined. Medium and low findings are reported but do not block promotion. The gate behavior is covered by `tests/security/test_snyk_container_gate.py`.

The Snyk Code scans run both targets for evidence, but their final validation requires exit `0` from each. A Snyk Code finding (exit `1`) and an execution failure (exit `2` or `3`) both leave the job visibly red; reports and SARIF are still uploaded when available. No finding is suppressed, baselined, or excluded to make a pull request green.

The CI and security workflows build, test, and scan images; they do not publish a production image or provision a VM. The separate [release workflow](RELEASE.md) validates `VERSION` and `CHANGELOG.md`, builds and scans an exact local candidate with SBOMs, and only then publishes native per-architecture images, merges their manifest, and creates the GitHub release. A release scan is not a substitute for the CI exact-image E2E and NGINX checks; confirm those checks before promotion. Local exact-image rootless checks on 2026-12-28 passed NGINX syntax, open-appsec enforcement, and CrowdSec bouncer E2E for image `sha256:b5dff2d3252a3c6e36a202230b2ebfc9ca4b3c5db1e547dcfad494392652bf38`; isolated Pebble issuance and persistent-state reuse also passed with the real manager. These local results do not claim a hosted run for the uncommitted changes or a KVM guest boot, production-provider issuance, full container restart, actual NGINX renewal reload, example-route E2E, or backup/restore drill. See [Virtual machine and image deployment status](virtual-machine.md) for the build and deployment procedure and the remaining acceptance gaps.

The WAF image build requires read-only Docker Hardened Images credentials. The Snyk jobs and release candidate scan require a repository Actions secret named `SNYK_TOKEN`; missing credentials fail visibly instead of silently skipping the scan. Release publishing uses the workflow's GHCR permissions and the DHI registry credentials, not a hard-coded registry password. Add secrets under GitHub repository Settings → Secrets and variables → Actions. Never put secret values in the repository or workflow files.

There is no separate dependency-manifest scan: the Go runtime uses the standard library without a `go.mod`, and the final-image Snyk Container scan covers the packages and components shipped in the runtime image. The source security jobs still analyze the Go and C/C++ code.

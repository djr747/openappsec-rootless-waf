# CI and security scanning

The repository has two workflows with separate jobs for each function.

## CI workflow

`.github/workflows/ci.yml` runs on pull requests, pushes to `main` and `develop`, and manual dispatch. It includes independent jobs for:

- Go runtime formatting, unit tests, and `go vet`.
- Building and publishing the static WAF runtime binary as a short-lived artifact.
- Building and testing the read-only status UI in a rootless Docker daemon.
- Building the project-owned WAF image, including the pinned open-appsec attachment and NGINX build, then passing that exact image artifact to the end-to-end job.
- Exercising real open-appsec policy enforcement and metrics through the custom image.

The WAF image build uses the read-only Docker Hardened Images credentials. It does not push an image to a registry.

## Security workflow

`.github/workflows/security.yml` runs for pull requests, pushes to `main` and `develop`, nightly, and manual dispatch. It has separate jobs for:

- CodeQL analysis of Go and C/C++ source. The C/C++ job downloads the pinned attachment revision from the WAF Dockerfile and applies the same patch used by the image build before analysis.
- Snyk Code SAST of repository code and the patched pinned attachment source. This job runs `snyk code test` only; it does not run `snyk test` and therefore does not consume Snyk Open Source dependency-scan quota.
- Snyk Container scanning of the built custom WAF image, with SPDX and CycloneDX SBOM generation from the exact image archive exported by the rootless Docker daemon. Reports and SBOMs are uploaded before the final gate step.

All Snyk CLI scans pin `--org=djr747` and set `--remote-repo-url` to the public Git URL of the source being scanned. Repository and image scans use this repository's URL; the pinned attachment scan uses `https://github.com/openappsec/attachment`. The container scan uses `snyk test --docker`, the same command shape as `snyk/actions/docker`, because that command supports `--remote-repo-url` while `snyk container test` does not. This follows [Snyk's public-repository test-limit guidance](https://docs.snyk.io/developer-tools/snyk-cli/getting-started-with-the-snyk-cli#running-out-of-tests) so these scans are not counted as private tests. The workflow association is covered by `tests/security/test_security_workflow.py`.

The container gate fails when the Snyk report is missing, empty, malformed, contains a scan error, or explicitly reports `ok: false`. It also fails on any fixable HIGH or CRITICAL finding. Unfixable HIGH and CRITICAL findings remain visible in the report and job summary; they are not hidden or baselined. Medium and low findings are reported but do not block promotion. The gate behavior is covered by `tests/security/test_snyk_container_gate.py`.

The workflows build, test, and scan images; they do not publish a production image or provision a VM. The repository includes a Debian 13 cloud-init/libvirt guest builder, a rootless Compose deployment template that consumes the custom image, multiple NGINX route examples, and the in-image declarative ACME manager. Local tests cover the guest renderer and ACME manager; isolated Pebble issuance and persistent-state reuse checks passed, but no KVM guest boot, production-provider issuance, full container restart or actual NGINX renewal reload, route-level E2E, or backup/restore drill is claimed. See [Virtual machine and image deployment status](virtual-machine.md) for the build and deployment procedure and the remaining acceptance gaps.

The WAF image build requires read-only Docker Hardened Images credentials. The Snyk jobs require a repository Actions secret named `SNYK_TOKEN`; missing credentials fail visibly instead of silently skipping the scan. Add secrets under GitHub repository Settings → Secrets and variables → Actions. Never put secret values in the repository or workflow files.

There is no separate dependency-manifest scan: the Go runtime uses the standard library without a `go.mod`, and the final-image Snyk Container scan covers the packages and components shipped in the runtime image. The source security jobs still analyze the Go and C/C++ code.

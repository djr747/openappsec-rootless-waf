# Changelog

All notable changes to this project are documented in this file. Versions use
Semantic Versioning; `VERSION` contains the version without a leading `v`.

## [v0.1.0] - 2026-12-28

### Added

- Initial rootless, shell-free WAF image with the real open-appsec engine and
  NGINX attachment, multiple application routes, CrowdSec NGINX bouncer
  integration, and in-image declarative ACME certificate management.
- KVM guest provisioning, rootless Compose deployment examples, hardening
  guidance, and credential-free exact-image enforcement tests.
- CI and security workflows for runtime tests, image builds, CodeQL, Snyk Code,
  Snyk Container, SPDX/CycloneDX SBOMs, and the fix-aware CVE gate.
- `VERSION`, this changelog, changelog-driven release notes, release-readiness
  validation, and release automation following the edtw repository pattern.

### Fixed

- The deployment template now mounts ignored private route and policy copies,
  and the Compose user unit uses the rootless Docker socket with an explicit
  Compose file instead of requiring the rootful Docker service.
- The deployment guide now prepares the ACME manifest before the layout helper
  and distinguishes implemented checks from unverified deployment acceptance.
- Release automation now requires successful prerequisite jobs, verifies
  existing tags before any image push, generates SBOMs before release creation,
  and attaches them through a verified, non-overwriting release create operation.
- CI, security, and release-candidate jobs export the action-managed rootless
  Docker socket before building and saving the exact image, generate both SBOMs
  from that archive where applicable, and upload them before the Snyk gate.

### Documentation

- Aligned the README, deployment, CrowdSec, CI/security, and requirements
  documentation with the actual workflows, deployment files, and acceptance
  evidence. Snyk repository association is documented without claiming that
  billing classification is visible in CI logs.
- Recorded the 2026-12-28 isolated rootless exact-image build and local NGINX,
  open-appsec, CrowdSec, and Pebble manager validation without claiming hosted
  CI, full-container restart, production ACME, or real NGINX reload acceptance.

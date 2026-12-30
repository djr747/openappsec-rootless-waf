# Release workflow guide

This project uses the edtw release pattern adapted to a container/repository
with no Python package. `VERSION` is the version source of truth; there is no
`pyproject.toml` version to maintain.

## Release inputs

- `VERSION` contains `X.Y.Z` without a leading `v` and follows Semantic
  Versioning. Prerelease identifiers are allowed; build metadata is not used in
  image tags.
- `CHANGELOG.md` contains one non-empty section per release with the heading
  `## [vX.Y.Z] - YYYY-MM-DD`.
- `.github/workflows/ci.yml` has a `release-readiness` job for pull requests
  targeting `main`. When `VERSION` differs from the base branch, it validates
  the SemVer, the unique changelog section, and the existing tag/release state:
  a new release, an already-published no-op, or an incomplete tag-only state.
  A pull request without a version change is not a release.
- `.github/workflows/release.yml` performs the post-merge release pipeline.
  No release has been executed by adding this workflow; the first release must
  be watched and verified.

## Prepare a release

1. Update `VERSION` and add the corresponding `CHANGELOG.md` section. Include
   every user-visible change, including CI and documentation changes that should
   remain visible in the notes.
2. Commit both files together and open a pull request to `main`.
3. Wait for CI, including `Release readiness`, and review the release inputs
   before merging.
4. Merge to `main`. The release workflow compares the complete push range from
   `github.event.before` to the new head. It does not assume `HEAD~1` is the
   previous commit. An empty or unresolvable `before` value fails closed rather
   than risking an unintended release.
5. Watch `.github/workflows/release.yml` and confirm the tag, GitHub release,
   image tags, SBOM assets, and provenance before deployment.

A manual `workflow_dispatch` release requires an input version. That input must
match `VERSION`; it cannot release a different source tree under another
version.

## Pipeline behavior

1. `detect-version-change` and `validate-release` validate the requested
   version, changelog section, and tag/release state. Downstream jobs require
   successful prerequisite results; a skipped or failed validation or scan
   cannot publish.
2. `build-and-scan-candidate` builds the exact custom WAF image with the
   action-managed rootless socket (`set-host: true`), saves that image with
   `docker save`, and generates and uploads SPDX and CycloneDX SBOMs from the
   saved archive before requesting Snyk credentials. It then runs Snyk Container
   against the same socket and exact image, with the same repository association
   and organization as the security workflow, uploads the reports, and enforces
   `scripts/snyk_container_gate.py`. The scanner exit
   status is checked before the gate: `0` and `1` may continue (clean or
   findings), while a missing status or exits `2`/`3` fail the job. A missing
   report, scan error, or blocking finding stops the pipeline before a tag,
   release, or registry push.
3. `prepare-release-tag` creates or verifies the release tag before any image
   push. An existing tag must fetch and resolve to `RELEASE_REF`; a mismatch
   stops the pipeline before either architecture is pushed.
   `publish-amd64` and `publish-arm64` then build and push native per-architecture
   images to `amd64-$VERSION_NUMBER` and `arm64-$VERSION_NUMBER`, with separate
   GHA cache scopes and Buildx provenance. AMD64 uses the pinned upstream
   `agent-unified` image. `publish-openappsec-arm64` builds the OpenAppSec 1.1.38
   installer payload natively from the pinned source commit and uploads a release
   artifact; `publish-arm64` requires that job to succeed and consumes the payload
   through the Buildx named context instead of repeating the source compilation.
   The release payload is tarred with `archive: false` and extracted before the
   build so executable permissions survive the Actions artifact handoff. The ARM64
   caches use the separate `release-openappsec-arm64` and `release-waf-arm64`
   scopes. No unverified older ARM64 beta is used.
   `publish-and-release` merges those two published image indexes with
   `docker buildx imagetools create`, verifies that exactly `linux/amd64` and
   `linux/arm64` are present, and checks the published digest against the
   metadata produced by the merge. Stable releases always publish `X.Y.Z`;
   `X.Y`, `X`, and `latest` advance only when that version is the newest stable
   tag. Older stable releases and prereleases publish only their exact version
   tag and do not advance stable aliases. No QEMU multi-platform
   build or duplicate tag push is used. The workflow generates both SBOMs from
   the published digest before creating the GitHub release, passes them as
   release assets in the same `gh release create --verify-tag` call, and uses
   notes extracted directly from `CHANGELOG.md`, rather than dropping commits
   through a commit-type filter. The create step refuses an existing release and
   does not use `--clobber`.

The image is published to `ghcr.io/djr747/openappsec-rootless-waf`. The tag-preparation
and final release jobs need `contents: write`; the architecture publishers and final
job need `packages: write`. Other jobs retain read-only token permissions. The DHI
pull credentials and `SNYK_TOKEN` are required repository Actions secrets; no
credential is stored in the repository. Cosign keys are not required for this
pipeline because Buildx provenance is used instead.

## Deployment and rollback

Use the exact released image tag or digest in the private Compose deployment.
The VM and its operating-system image are separate release units. A release does
not boot a VM, issue production certificates, or validate an operator's
network.

Releases are immutable. Fix a problem with a new patch or prerelease version and
changelog entry; do not overwrite an existing tag or `latest` manually. If a
release fails before the GitHub release is created, inspect the workflow logs
and retry only after correcting the cause. If the image push succeeded but the
release creation failed, verify the registry state before retrying. A tag-only
partial state—including one left by a failed image build after tag creation—is
completed with `workflow_dispatch`; `prepare-release-tag` fetches and verifies
the existing tag before either native architecture publisher runs. If both the
tag and GitHub release already exist, the run is a no-op and does not overwrite
or repair release assets.

## Important files

| File | Purpose |
| --- | --- |
| `VERSION` | SemVer source of truth without a leading `v` |
| `CHANGELOG.md` | Release history and source for release notes |
| `scripts/release.py` | Shared validation and changelog extraction |
| `.github/workflows/ci.yml` | Pre-merge release-readiness gate |
| `.github/workflows/release.yml` | Candidate scan, image publish, and GitHub release |
| `docs/requirements.md` | Product acceptance and evidence ledger |

## Troubleshooting

- **Release did not trigger:** confirm that the push to `main` changed
  `VERSION`, and inspect `detect-version-change`.
- **Release readiness failed:** check the SemVer, unique changelog heading, and
  existing tag reported by the job.
- **Candidate scan failed:** inspect the scanner exit status, uploaded JSON/SARIF
  reports, and CVE gate output. Exit `1` means findings; exits `2` or `3` mean
  the scan did not complete. Do not baseline or suppress findings to make a
  release pass.
- **Registry authentication failed:** verify the DHI read-only credentials for
  the DHI login and the Actions `packages: write` permission for the GHCR push.
- **SBOM creation or release-asset upload failed:** verify the published digest,
  tag existence, and `contents: write`; inspect whether the GitHub release was
  created before retrying. An existing release is not overwritten by a rerun.

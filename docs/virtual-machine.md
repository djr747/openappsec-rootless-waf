# Virtual machine and image deployment status

## What this repository can do today

The repository can build and test its custom WAF image. It does **not** currently
provide a KVM/libvirt, Proxmox, Packer, or Terraform VM build, and it does not
provide a validated production deployment of that image. The CI workflow is the
working example for building the image; `tests/e2e/run.sh` is a disposable test
harness, not a VM deployment command.

The current `compose.yaml` is a design sketch and is not a usable deployment
example. It refers to CrowdSec and certificate-renewal build/config paths that
are not present in this repository. It also has not been validated against the
custom WAF image. Do not use it as a production install procedure.

## Build and verify the image in an existing Linux guest

On a Linux guest with a rootless Docker daemon, Bash, OpenSSL, `jq`, and Python
3 installed, the repository's current local build and acceptance checks are:

```bash
docker build --tag openappsec-rootless-waf:dev docker/waf
WAF_TEST_IMAGE=openappsec-rootless-waf:dev bash tests/e2e/run.sh

docker build --tag openappsec-rootless-waf-status:dev docker/status-ui
STATUS_UI_TEST_IMAGE=openappsec-rootless-waf-status:dev bash tests/ui/run.sh
```

The end-to-end test creates fresh disposable containers and an external Fog
fixture. It verifies the custom image's non-root runtime, real handler/NGINX
attachment enforcement, denied-request behavior, allowed traffic, and private
metrics. It does not configure real Fog enrollment, a production route, TLS
renewal, CrowdSec, VM networking, or persistent deployment state.

The equivalent image build and artifact handoff are in
[`.github/workflows/ci.yml`](../.github/workflows/ci.yml). Source analysis,
container scanning, and SBOM generation are in
[`.github/workflows/security.yml`](../.github/workflows/security.yml), with the
job layout described in [CI and security scanning](ci-security.md).

## VM provisioning and production deployment are still open work

A future VM example must be specific to the selected hypervisor and guest OS.
It should provision a KVM guest, install and enable a rootless container runtime
for a dedicated unprivileged account, build or import the project image, and
start it with deployment configuration that has been validated against this
image. The hypervisor may require administrative access to create the VM; that
is separate from the requirement that container workloads run rootless and
that WAF processes run as UID/GID `65532:65532` inside the container.

Before this repository can claim a supported VM deployment, it still needs:

- a reproducible VM provisioning example for the chosen hypervisor and guest;
- a production compose or equivalent deployment definition tested against the
  current WAF image;
- real enrollment/policy configuration and secret handling for the chosen
  open-appsec operating mode;
- validated NGINX routes and persistent, least-privilege writable paths;
- certificate issuance and renewal with both supported challenge methods;
- a working CrowdSec integration and bouncer;
- reboot, upgrade, rollback, backup, and health-check procedures;
- end-to-end checks for TLS, streaming, policy enforcement, and metrics in the
  VM deployment, not just in the CI fixture.

Until those items are implemented and verified, treat this repository as an
image-build and integration-test project, not as a ready-to-install VM appliance.

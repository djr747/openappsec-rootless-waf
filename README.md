# openappsec-rootless-waf

A project-owned, rootless Docker WAF image combining the real open-appsec engine and NGINX attachment. One image can proxy multiple independently configured applications; route changes are NGINX configuration changes, not image rebuilds. CrowdSec's real NGINX Lua bouncer is included and configured separately against an operator-managed Local API; see [CrowdSec deployment](docs/crowdsec.md).

The selected KVM reference guest is Debian 13 with a hardened cloud-init baseline. This is a reproducible target, not a claim that Debian is universally the most secure operating system. The guest build and its security-state validation are documented in [VM build and deployment](docs/virtual-machine.md).

## What is implemented

- A maintained shell-free WAF image on DHI Alpine 3.24 runtime, distinct from DHI build stages, with UID/GID 65532. The build pulls the mutable versioned tags so base-image fixes flow into normal rebuilds. CI is configured to check the exact built image under a rootless Docker daemon, with no host IPC or privileged mode.
- Credential-free end-to-end policy enforcement using the real open-appsec processes and attachment, with only the external Fog endpoint mocked. The CI E2E is configured to check the Prevent event, 403, origin absence, allowed traffic, and the private deny metric.
- Two generic, independently configured NGINX routes: one tunnel-facing and one direct-facing, with separate upstreams. Examples include WebSocket forwarding, keepalive, request-size and rate/connection limits, TLS configuration, safe HTTP handling, and a long-lived unbuffered event route. CI is configured to run `nginx -t` against the exact custom image.
- A KVM/libvirt guest build script and Debian 13 cloud-init hardening configuration, plus a rootless Compose deployment template.
- In-image, declarative ACME certificate management with a checksum-pinned native client. HTTP-01 and DNS-01 use container-managed persistent state; renewal validates NGINX and gracefully reloads without a container restart. Unit tests use a fake executor; the 2026-12-28 exact-image local run also verified native-client and real-manager Pebble issuance and persistent-state reuse. A full container restart and an actual NGINX renewal reload remain separate acceptance gaps.
- Separate CI, security, and release workflows for runtime, image, UI, CodeQL, Snyk Code, Snyk Container, SBOM, fix-aware container CVE gate behavior, and release readiness.

The complete requirements and current acceptance evidence are in [docs/requirements.md](docs/requirements.md). The local open-appsec policy example is [`examples/appsec/local_policy.yaml`](examples/appsec/local_policy.yaml); copy it to `deployment/appsec/local_policy.yaml`, which Compose mounts read-only. It demonstrates an explicit `prevent-learn` mode and a 403 response. Review and adapt the private copy before production use; example policy is not proof of enforcement. Advanced NGINX routes live in [`examples/nginx/conf.d`](examples/nginx/conf.d/) and are copied to the private `deployment/nginx/conf.d` directory for deployment.

## Build and verify locally

On a Linux host with a rootless Docker daemon, Bash, OpenSSL, `jq`, Python 3, and the project's Docker Hardened Images registry access:

```bash
bash scripts/image/build.sh waf openappsec-rootless-waf:dev
WAF_TEST_IMAGE=openappsec-rootless-waf:dev bash tests/e2e/run.sh
WAF_TEST_IMAGE=openappsec-rootless-waf:dev bash tests/config/validate-nginx-examples.sh
python3 -m unittest discover -s tests/vm -v
bash tests/config/validate-compose.sh
WAF_TEST_IMAGE=openappsec-rootless-waf:dev bash tests/crowdsec/run.sh
for script in scripts/image/build.sh scripts/image/build-nginx.sh scripts/image/install-openappsec.sh scripts/image/install-crowdsec.sh scripts/vm/build-kvm-vm.sh scripts/vm/prepare-rootless-layout.sh tests/config/validate-compose.sh tests/config/validate-nginx-examples.sh tests/config/validate-image-stages.sh tests/crowdsec/run.sh; do
  bash -n "$script"
done
bash scripts/image/build.sh status-ui openappsec-rootless-waf-status:dev
STATUS_UI_TEST_IMAGE=openappsec-rootless-waf-status:dev bash tests/ui/run.sh
```

The VM creation step requires an actual KVM/libvirt host and is not run by the generic container test suite. The NGINX config test validates syntax and TLS file loading; it does not replace a route-level test through real backends. See the requirements ledger for these distinctions.

## Image and deployment flow

The image build produces the WAF container artifact, not a VM. `scripts/vm/build-kvm-vm.sh` separately creates a Debian 13 KVM guest on an operator-created libvirt network. Image inputs are kept in `config/image-build.env`; one build entry point, `scripts/image/build.sh`, handles both image targets and always pulls current base tags. The rootless deployment template is `examples/deployment/compose.yaml`. The VM script does not modify hypervisor networking or firewall state.

Before deployment, copy the generic NGINX route examples into a private configuration directory, replace the documentation-only hosts, backend aliases, and connector source with operator-approved values, prepare the private `.env`, declarative ACME manifest, and enrollment-token files, and create the external application and management networks. Never commit private routes, credentials, agent state, DNS credentials, ACME account state, or certificate keys. The private management network is separate from application ingress and carries the metrics endpoint.

For the complete guest hardening checks, rootless deployment steps, HTTP-01/DNS-01 issuance, renewal, rollback, and recovery notes, see [docs/virtual-machine.md](docs/virtual-machine.md).

## Architecture

```text
clients / outbound tunnel connector
               |
               v
      rootless NGINX + open-appsec WAF
          |                 |
          |                 +--> private management metrics
          +--> multiple application backends

rootless WAF container
  +--> in-image ACME manager (native client)
  |       +--> Docker volume: ACME account and private keys
  |       +--> NGINX validation and graceful reload
  +--> multiple application backends
KVM guest (Debian 13 reference) --> rootless Docker service
```

The diagram describes the repository's target wiring. The examples are sanitized templates and do not identify a real network, hypervisor, DNS zone, or proxied service. NGINX's attachment inspects proxied traffic; each protected application location must use `proxy_pass` to a real backend.

## Security and verification boundaries

- The container is tested as UID/GID 65532 under a rootless host runtime, with a read-only root filesystem, dropped capabilities, and private IPC.
- The custom image is the image under test; the public upstream agent image is not accepted as evidence for custom-image properties.
- A successful HTTP response, healthy NGINX process, or successful metrics scrape alone does not prove WAF enforcement.
- The guest's cloud-init rules are a baseline. Operators must validate the actual guest after boot and configure the isolated KVM network at the hypervisor boundary.
- Public repository examples must stay generic. Do not add personal addresses, hostnames, VLANs, service identities, DNS records, or credentials.

## Release automation

`VERSION` is the release version source, `CHANGELOG.md` contains the release notes, and `docs/RELEASE.md` documents the release procedure. `scripts/release.py` validates those inputs, while `.github/workflows/release.yml` builds and scans an exact candidate before publishing native AMD64 and ARM64 images, merging their manifest, and creating the GitHub release. CI and security workflows do not publish the production image. A release scan does not replace the CI exact-image E2E and NGINX checks; see the release guide before triggering a release.

## License

Apache-2.0 — see [LICENSE](LICENSE).

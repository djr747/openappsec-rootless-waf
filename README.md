# openappsec-rootless-waf

A project-owned, rootless Docker WAF image combining the real open-appsec engine and NGINX attachment. One image can proxy multiple independently configured applications; route changes are NGINX configuration changes, not image rebuilds. CrowdSec is retired from this project and is not deployed or required.

The selected KVM reference guest is Debian 13 with a hardened cloud-init baseline. This is a reproducible target, not a claim that Debian is universally the most secure operating system. The guest build and its security-state validation are documented in [VM build and deployment](docs/virtual-machine.md).

## What is implemented

- A maintained shell-free WAF image on a pinned hardened, musl-compatible base. The image starts as UID/GID 65532. CI checks the exact built image under a rootless Docker daemon, with no host IPC or privileged mode.
- Credential-free end-to-end policy enforcement using the real open-appsec processes and attachment, with only the external Fog endpoint mocked. CI checks the Prevent event, 403, origin absence, allowed traffic, and the private deny metric.
- Two generic, independently configured NGINX routes: one tunnel-facing and one direct-facing, with separate upstreams. Examples include WebSocket forwarding, keepalive, request-size and rate/connection limits, TLS configuration, safe HTTP handling, and a long-lived unbuffered event route. CI runs `nginx -t` against the exact custom image.
- A KVM/libvirt guest build script and Debian 13 cloud-init hardening configuration, plus a rootless Compose deployment template.
- Certbot HTTP-01 and RFC 2136 DNS-01 reference flows, a user-level renewal timer, and a validate-before-reload certificate deployment hook. Hook behavior has regression tests; no real ACME provider issuance or renewal is claimed.
- Separate CI and security workflows for runtime, image, UI, CodeQL, Snyk Code, Snyk Container, SBOM, and fix-aware container CVE gate behavior.

The complete requirements and their current acceptance evidence are in [docs/requirements.md](docs/requirements.md). Items that still need live VM, ACME, route-level or backup/restore verification are explicitly marked not accepted there.

## Build and verify locally

On a Linux host with a rootless Docker daemon, Bash, OpenSSL, `jq`, Python 3, and the project's Docker Hardened Images registry access:

```bash
docker build -t openappsec-rootless-waf:dev docker/waf
WAF_TEST_IMAGE=openappsec-rootless-waf:dev bash tests/e2e/run.sh
WAF_TEST_IMAGE=openappsec-rootless-waf:dev bash tests/config/validate-nginx-examples.sh
python3 -m unittest discover -s tests/vm -v
python3 -m unittest discover -s tests/certificates -v
bash tests/config/validate-compose.sh
for script in scripts/build-kvm-vm.sh scripts/prepare-rootless-layout.sh scripts/certificates/deploy-certificate.sh tests/config/validate-compose.sh tests/config/validate-nginx-examples.sh; do
  bash -n "$script"
done
docker build -t openappsec-rootless-waf-status:dev docker/status-ui
STATUS_UI_TEST_IMAGE=openappsec-rootless-waf-status:dev bash tests/ui/run.sh
```

The VM creation step requires an actual KVM/libvirt host and is not run by the generic container test suite. The NGINX config test validates syntax and TLS file loading; it does not replace a route-level test through real backends. See the requirements ledger for these distinctions.

## Image and deployment flow

The image build produces the WAF container artifact, not a VM. `scripts/build-kvm-vm.sh` separately creates a Debian 13 KVM guest on an operator-created libvirt network. From that guest, an operator builds the image with the guest's rootless Docker daemon and deploys it with the root-level `compose.yaml` template. The VM script does not modify hypervisor networking or firewall state.

Before deployment, copy the generic NGINX route examples into a private configuration directory, replace the documentation-only hosts, backend aliases, and connector source with operator-approved values, prepare the private `.env` and enrollment-token files, and create the external application and management networks. Never commit private routes, credentials, agent state, DNS credentials, or certificate keys. The private management network is separate from application ingress and carries the metrics endpoint.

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

unprivileged Certbot service --> private certificate directory (read-only in WAF)
KVM guest (Debian 13 reference) --> rootless Docker service
```

The diagram describes the repository's target wiring. The examples are sanitized templates and do not identify a real network, hypervisor, DNS zone, or proxied service. NGINX's attachment inspects proxied traffic; each protected application location must use `proxy_pass` to a real backend.

## Security and verification boundaries

- The container is tested as UID/GID 65532 under a rootless host runtime, with a read-only root filesystem, dropped capabilities, and private IPC.
- The custom image is the image under test; a stock vendor image is not accepted as evidence for custom-image properties.
- A successful HTTP response, healthy NGINX process, or successful metrics scrape alone does not prove WAF enforcement.
- The guest's cloud-init rules are a baseline. Operators must validate the actual guest after boot and configure the isolated KVM network at the hypervisor boundary.
- Public repository examples must stay generic. Do not add personal addresses, hostnames, VLANs, service identities, DNS records, or credentials.

## License

Apache-2.0 — see [LICENSE](LICENSE).

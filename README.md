# openappsec-rootless-waf

A rootless, containerized web-application-firewall (WAF) reverse-proxy stack built on
[open-appsec](https://www.openappsec.io/)'s machine-learning engine, NGINX, CrowdSec, and
automated certificate management. It protects a self-hosted web service exposed through a
reverse proxy with **no root processes at runtime**.

## What's inside

| Component | Role |
|---|---|
| **open-appsec WAF** | Custom shell-free image with the real open-appsec engine, NGINX, and attachment. The custom image is exercised by the rootless end-to-end workflow. |
| **Rootless runtime** | The WAF image declares UID/GID 65532. The end-to-end test verifies observed process UIDs under a rootless Docker daemon. |
| **NGINX reverse proxy** | Built into the WAF image. Production listener, TLS, and streaming configuration still need deployment validation. |
| **CrowdSec** | Planned deployment component; not yet implemented or tested in this repository. |
| **Automated TLS** | DNS-01 and HTTP-01 certificate renewal are not yet implemented here. |
| **Read-only status UI** | Separate minimal image showing inspection prerequisites, NGINX and handler process state, and the native prevent counter when available. It does not edit policy or proxy configuration. |

The maintained WAF image is built in this repository from a pinned Docker Hardened Alpine
builder, a pinned open-appsec source image, and an NGINX build with the matching attachment.
The runtime image is shell-free and starts as UID/GID 65532. The status dashboard is a separate
read-only image and is not part of the WAF runtime.

CI and security scanning are configured as separate workflows; see
[CI and security scanning](docs/ci-security.md). The workflows build, test, and scan the image,
but do not publish a production image or provision a VM. The repository does not yet contain a
validated VM build or production deployment example. See
[Virtual machine and image deployment status](docs/virtual-machine.md).

## Architecture

```
client
  │  HTTPS
  ▼
reverse proxy / tunnel ingress
  │  (real client IP forwarded, e.g. CF-Connecting-IP from a tunnel)
  ▼
DMZ host (rootless)
  ├─ open-appsec unified container (NGINX + attachment + agent)  ─ ML WAF
  │    └─ CrowdSec bouncer  ─ IP bans -> 403
  ├─ CrowdSec  ─ IP reputation + behavior
  ├─ cert renewer (acme.sh/certbot)  ─ unprivileged user-service
  └─ proxy_pass ──► your backend application
```

The open-appsec attachment inspects **proxied** traffic only. A backend must be reachable via
`proxy_pass`; a static or `return`-only location is not inspected.

## Build and test

On a Linux host with a rootless Docker daemon, Bash, OpenSSL, `jq`, and Python 3:

```bash
docker build -t openappsec-rootless-waf:dev docker/waf
WAF_TEST_IMAGE=openappsec-rootless-waf:dev bash tests/e2e/run.sh
docker build -t openappsec-rootless-waf-status:dev docker/status-ui
STATUS_UI_TEST_IMAGE=openappsec-rootless-waf-status:dev bash tests/ui/run.sh
```

The WAF test builds two fresh instances of the project image, uses a separate Fog-only
fixture, and checks the real handler event, 403 response, origin absence, allowed traffic,
process UIDs, shell-free runtime, and private metrics listener. Fog and WAF use separate
private IPC namespaces; sharing a network namespace in this rootless test does not share IPC.
The status UI test uses a disposable metrics fixture. Neither test fixture is copied into the
WAF runtime image. GitHub Actions runs both tests against the image artifacts it just built.

Production deployment wiring for CrowdSec, certificate renewal, isolated KVM networking,
streaming, managed policy, and behavioral-detection validation remains outstanding. The
current `compose.yaml` is a deployment sketch, not a verified production stack.

## Configuration

- `config/appsec/local_policy.yaml` — the checked-in policy used by the integration test.
- `docker/waf/nginx.conf` — the custom image's base NGINX configuration.

Production route configuration and forwarded-client-IP trust are not yet wired into a verified
Compose deployment. Do not enable forwarded client-IP headers without an explicit trusted-proxy
source range.

## Security model

- **Non-root runtime.** The WAF custom image starts as UID/GID 65532; its end-to-end test
  checks observed WAF processes under the rootless daemon.
- **Read-only runtime test.** The integration test starts the WAF read-only, drops all
  capabilities, and mounts policy and NGINX test configuration read-only.
- **Read-only UI.** The dashboard only reads allowlisted health/metrics signals. Policy and
  proxy configuration remain outside the UI.
- **Image scanning.** Snyk Container and source-security workflows are configured. Scheduled image rebuild and promotion are not yet configured.

## License

Apache-2.0 — see [LICENSE](LICENSE).
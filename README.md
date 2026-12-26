# openappsec-rootless-waf

A rootless, containerized web-application-firewall (WAF) reverse-proxy stack built on
[open-appsec](https://www.openappsec.io/)'s machine-learning engine, NGINX, CrowdSec, and
automated certificate management. It protects a self-hosted web service exposed through a
reverse proxy with **no root processes at runtime**.

> This repository is a generic, self-contained kit. It contains no details of any specific
> network, domain, or backend service — everything environment-specific is a placeholder
> you fill in via `.env` and the declarative config (see [Configuration](#configuration)).

## What's inside

| Component | Role |
|---|---|
| **open-appsec ML WAF** | Behavioral / machine-learning detection (not signatures) attached to NGINX through the open-appsec attachment module. Runs in the vendor *unified* container (agent + NGINX + attachment in one), so no cross-container IPC and no `--ipc=host` are required. |
| **Rootless runtime** | The entire stack runs under an unprivileged container runtime (rootless Docker or Podman). No process runs as UID 0. |
| **NGINX reverse proxy** | Terminates TLS and forwards to your backend, with WebSocket support and buffering disabled for streaming applications. |
| **CrowdSec** | IP reputation + behavioral ban enforcement through the NGINX bouncer. Complements open-appsec: CrowdSec answers *who*, open-appsec answers *what*. |
| **Automated TLS** | acme.sh / certbot as an unprivileged user-service. Both **DNS-01** and **HTTP-01** challenges are supported; renewal uses a graceful validate-then-reload. |
| **Read-only status UI** | Observe WAF events, certificate expiry, NGINX health, and CrowdSec bans. Configuration is declarative and git-managed — never edited at runtime. |

## Maintained image — no stale CVEs

The container image is **built and maintained in this repo** and rebuilt on a schedule so it
never carries stale base-OS or NGINX CVEs between upstream releases. Every image is scanned
with **Snyk Container** and an SBOM is generated with Syft; a *fixable high/critical* gate
blocks promotion of an image that still has a patched-available vulnerability.

> We do **not** use Trivy. Scanning follows the same Snyk Container + Syft SBOM + CodeQL
> pattern used across this account's other repositories.

Because the WAF image is Alpine-based, the scheduled rebuild refreshes the image by rebuilding
on a current Alpine base with the current NGINX and a matching rebuilt attachment (the
attachment is compiled against a specific NGINX version), rather than patching OS packages
in place. See `.github/workflows/scheduled-rebuild.yml`.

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

## Quick start

1. Copy the example environment file and fill in your values:
   ```bash
   cp .env.example .env
   ```
2. Review the declarative config:
   - `config/appsec/local_policy.yaml` — open-appsec WAF policy (mode, confidence, logging).
   - `docker/waf/conf.d/default.conf` — the NGINX reverse-proxy server block.
3. Build and start the stack with your rootless runtime:
   ```bash
   docker compose up -d
   ```
4. Confirm the WAF is enforcing (benign request passes, an attack pattern is blocked with 403)
   and that the status UI is reachable.

## Credential-free WAF integration test

On an amd64 Linux host with rootless Docker, Bash, OpenSSL, and `jq`, run:

```bash
bash tests/e2e/run.sh
```

The [GitHub Actions workflow](.github/workflows/waf-e2e.yml) runs the same test.
It starts the pinned vendor unified image twice on an internal Docker network,
without host IPC, published ports, or existing agent state. Only the external Fog
API is mocked. The agent verifies TLS using a CA created for that run; the real
orchestrator compiles and distributes the policy to the real transaction handler.

A benign test path must return 200 at the origin and through the proxy under the
control policy. With the deny exception enabled, the same proxied request must
return 403, produce a `Prevent` event from the transaction handler, and never reach
the origin. A separate allowed request must still reach the origin. This verifies
policy enforcement through the real NGINX attachment and IPC; it does not benchmark
ML classification or test the cloud-managed model.

## Configuration

All configuration is **declarative and git-managed**. There is no write UI for the WAF or
proxy configuration — changing policy means editing the config and redeploying, which keeps
the enforcement surface auditable and reversible.

- `.env` — environment-specific values (hostname, backend upstream, certificate email,
  optional open-appsec managed-agent token). Gitignored; only `.env.example` is committed.
- `config/appsec/local_policy.yaml` — the open-appsec policy.
- `docker/waf/conf.d/default.conf` — the reverse-proxy server block, including real-client-IP
  handling for tunneled routes.

### Tunneled vs direct routes

If the service is fronted by a tunnel that forwards the real client IP in a header (for
example `CF-Connecting-IP`), declare the tunneled route in the config so the WAF attributes
the real client rather than the tunnel's egress address. Direct (LAN-only) routes use the
actual source address and must never trust tunnel headers.

## Security model

- **No root at runtime.** Every process runs unprivileged; a container compromise lands as
  an unprivileged user, not root.
- **Read-only enforcement surface.** NGINX configuration and the open-appsec policy are
  mounted read-only; only runtime paths (logs, IPC, agent state) are writable.
- **No write UI.** The status UI is read-only. Configuration changes flow through git and a
  validate-then-apply pipeline.
- **Scanned images.** Snyk Container + SBOM + a fixable-high/critical gate; scheduled rebuilds
  keep the base and NGINX current.

## License

Apache-2.0 — see [LICENSE](LICENSE).
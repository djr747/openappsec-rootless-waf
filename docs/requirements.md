# Product and deployment acceptance requirements

This file is the source of truth for the repository's intended deliverable. A
requirement is not complete because it is mentioned in prose: its acceptance
check must exist, run, and have evidence recorded in the repository or hosted
CI. The public repository must stay generic: use example hostnames and backend
names, and do not add personal domains, network addresses, hostnames, VLAN IDs,
proxied-service identities, or credentials.

## 1. Product goal and fixed constraints

Build a reusable, open-source reverse-proxy WAF appliance for a dedicated KVM
virtual machine on an isolated DMZ network. The reference deployment protects
one or more web applications; it is not a single-application image. This target
combines NGINX, the real open-appsec behavioral/ML WAF and attachment, CrowdSec
proxy-layer IP reputation, and external automated TLS management. CrowdSec is
required at the NGINX remediation layer; the real bouncer and exact-image
acceptance test are implemented and pass hosted CI. KVM is required, not LXC. Debian 13 is the
repository's reproducible reference guest baseline, selected for its official
cloud image and cloud-init support; it is not represented as universally more
secure than other operating systems. The host operating system and the VM are
separate security boundaries.

The WAF and deployment services must run without root privileges at runtime.
For the WAF image this means every process, including PID 1, has a nonzero UID
inside the container and the host runtime is rootless. Host provisioning may
require administrative access to install the guest OS and configure its
baseline; that does not authorize root-run WAF, proxy, or certificate services
after deployment.

The public repository must not name a real user's network or the application
being proxied. Examples use values such as `app-one.example.test` and
`backend-one:8080`.

## 2. Custom image requirements

- Build and maintain a project-owned image on a versioned, musl-compatible
  Docker Hardened Alpine base. Use the runtime tag for the final stage and the
  development tag only for build stages. Resolve mutable tags afresh during
  regular builds so published base-image fixes are incorporated.
- Keep open-appsec and NGINX on supported versions. Compile the real open-appsec
  NGINX attachment against the exact NGINX version shipped in the image.
- Keep build tools, package managers, shells, test fixtures, test certificates,
  and mock services out of the final runtime image. Do not use a shell-based
  runtime entrypoint.
- Use a nonzero runtime UID/GID for every process, including startup. Do not use
  privileged containers or host IPC.
- Start with a read-only root filesystem and read-only policy/proxy
  configuration. Grant writes only to the specific IPC, temporary, log, and
  agent-state paths that are required and documented.
- Keep the real open-appsec orchestration, agent, attachment registrator,
  transaction handler, NGINX module, IPC, and verdict path. Do not replace these
  runtime processes with test doubles in acceptance tests.

## 3. NGINX application and route requirements

- One image must support multiple independently configured virtual hosts and
  upstream applications. Adding a route is a configuration change, not an image
  rebuild. Every public application route must use `proxy_pass` to a real
  backend; static-only or `return`-only locations are not WAF-protected.
- Keep route configuration declarative in version-controlled files. Each route
  explicitly declares whether it is tunnel-facing or direct-facing. Tunnel
  routes may use the configured forwarded-client-IP header only from explicitly
  trusted connector sources. Direct routes use the transport source address and
  must not trust tunnel headers.
- Include advanced, reviewable NGINX examples for: WebSocket upgrade handling;
  streaming/long-lived responses with buffering controls and suitable timeouts;
  upstream keepalive; request/body size limits; per-route rate and connection
  limits; security headers; TLS protocol/cipher and certificate configuration;
  safe HTTP-to-HTTPS handling; and separate access rules for direct and tunneled
  routes. Do not assume the same buffering, timeout, or retry policy is correct
  for every application.
- Load the open-appsec attachment module once in the base `nginx.conf`. Enable
  inspection on each protected proxied server using the supported
  open-appsec attachment directive. Validate all shipped route examples against
  the exact built image with `nginx -t`, then exercise representative routes
  through the real attachment.
- Support multiple hostnames, certificates, and backends without requiring the
  proxy to be rebuilt. Unknown hosts fail closed rather than falling through to
  an application.

## 4. VM operating-system and isolation requirements

- Provide a reproducible KVM guest build/provisioning example for a documented
  Linux Server release. It must configure the guest OS, not just describe how to
  run containers. Keep hypervisor-side networking configuration distinct from
  guest configuration.
- Use a dedicated unprivileged runtime account and rootless Docker with
  subordinate UID/GID ranges, `uidmap`, the required rootless network helper,
  user-systemd service startup, and boot persistence. Disable the rootful Docker
  daemon/socket when the guest uses rootless Docker.
- Apply and document a least-privilege guest firewall: default-deny unsolicited
  inbound traffic, permit administration only from an operator-defined source,
  and permit proxy ingress only from the explicitly configured ingress/tunnel
  source when the selected exposure model needs it. Do not invent source ranges
  in the public example.
- Enable security updates, retain AppArmor enforcement, disable password/root
  SSH login, use key-based administrator access, and document time
  synchronization, logging, reboot policy, and recovery/rollback expectations.
- The KVM guest must attach only to an operator-designated isolated DMZ network;
  keep hypervisor-side network configuration distinct from guest configuration.
  Do not encode a user's hypervisor, VLAN, address plan, or host layout in public
  examples, and do not change a live hypervisor or network configuration as part
  of repository work.
- Verify the deployed guest's OS release, firewall rules, rootless daemon,
  service-user mapping, enabled security updates, and boot persistence before
  calling the VM build accepted.

## 5. TLS, tunnel, and IP-reputation requirements

- Support both ACME DNS-01 and HTTP-01 issuance/renewal. Keep certificate
  private keys outside the WAF image and mount them read-only into NGINX.
- Renewal is performed by an unprivileged service. Before applying a renewal or
  route change, validate the complete NGINX configuration; reload only after
  validation succeeds. A failed validation must leave the working proxy in
  service. Document how the host-side renewal service reaches the rootless
  daemon without exposing its control socket to the network.
- Support an outbound tunnel connector and document independent connector
  placement for redundancy. Do not require inbound internet access to the VM
  when the selected exposure model is tunnel-only.
- CrowdSec is required as a proxy-layer IP-reputation control. The NGINX
  bouncer must consult an operator-managed CrowdSec LAPI and enforce bans before
  a request reaches an application. It must preserve trusted tunnel-client
  attribution and never trust forwarded headers on direct routes. Bouncer
  credentials must stay outside the image and source control. Do not move
  decisions into a host firewall or router. The real NGINX bouncer, external
  LAPI fixture, Compose secret mount, and rootless exact-image acceptance test
  are implemented; the exact-image hosted E2E passed on commit
  `666d037b155452667de490f2018e23f09c030218fe6cca48f2e05855a7b5924e`.
- Preserve real-client attribution for declared tunnel routes and do not trust
  forwarded headers on direct routes.

## 6. Status and metrics

- Keep the status UI read-only: it cannot edit proxy configuration or WAF
  policy.
- Expose Prometheus-compatible metrics only on a private management interface,
  separate from public proxy and tunnel traffic. Do not put a Prometheus server
  in the WAF image.
- Report request traffic, latency, deny and detect-only activity, and make loss
  of inspection observable. Keep labels bounded and exclude raw URLs, client IDs,
  and IP addresses. A successful scrape or a readiness gauge is not proof of
  enforcement.
- A real deny must independently produce the expected exported deny-counter
  change, a real handler Prevent event, HTTP 403, and no request at the origin.
- Centrally managed policies and the advanced open-appsec model are production
  targets. They must not become dependencies of credential-free CI; CI continues
  to use a fresh isolated external Fog fixture and test-only trust.

## 7. CI, security, and maintenance acceptance

- Build the custom image and test that exact image artifact. Separately test the
  runtime binary and status UI. Keep CI jobs clearly named and independently
  diagnosable.
- In credential-free CI, mock only the external Fog registration/API endpoint.
  Keep TLS certificate verification enabled and use test-only trust. Do not use
  real Fog credentials or saved enrollment.
- Prove both control and enforcement cases: without the deny rule the request
  reaches the origin; with the rule the real handler reports Prevent, the client
  receives 403, and the denied request never reaches the origin. An allowed
  request still reaches the origin. Test behavioral classification and
  long-lived streaming separately from the explicit-deny control.
- Run CodeQL for Go and C/C++, Snyk Code for source, and Snyk Container against
  the exact custom image. Generate and upload SPDX and CycloneDX SBOMs for that
  image before the final CVE gate. Do not use Trivy or suppress, downgrade,
  exclude, or baseline security findings.
- Fail closed on missing, empty, malformed, or unsuccessful scan reports and on
  fixable high/critical findings. Keep unfixable findings visible in reports
  and summaries.
- Schedule image rebuilds against current supported base and component versions;
  scan before promotion. A green scan of an image is not a VM deployment test.

## 8. Acceptance ledger

Status is based on artifacts and checks currently present in this repository,
not on intended future work.

| Area | Acceptance evidence required | Repository status |
|---|---|---|
| Custom image, non-root identity, shell-free runtime | Image inspection and observed process-UID checks | Implemented and exercised in CI |
| Real open-appsec enforcement and deny metric | Real handler event, 403, origin absence, exported deny-counter change | Exercised by custom-image CI E2E |
| Full metrics and inspection-loss signals | Request volume, latency, prevent and detect-only signals, and reliable inspection-loss gauge | Not complete: the custom exporter currently exposes the deny counter and process/prerequisite gauges only; traffic, latency, and detect-only are not accepted signals |
| Central policy and advanced model | Documented production-mode path, tested without making it a credentialed CI dependency | Production integration and acceptance are not complete; CI is intentionally credential-free |
| Multi-host and multi-upstream NGINX routing | At least two hosts/backends, config validation, route-level E2E | Two independent host/upstream examples are present and syntax-tested against the custom image; route-level E2E is still missing |
| Advanced NGINX profiles | Streaming, WebSocket, TLS, limits, keepalive, route trust examples validated against image | Examples are present and syntax-tested; streaming and client-attribution behavior are not yet exercised end to end |
| Guest OS selection and KVM provisioning | Threat-model rationale, reproducible guest build, and security-state checks | Debian 13 is selected as a reproducible reference baseline; cloud-init/KVM build artifacts and unit tests exist, but no guest boot/hardening run has been verified |
| KVM DMZ network attachment | Hypervisor-neutral guidance and verified guest attachment | The script requires an existing operator-selected libvirt network and does not modify it; live network attachment is not verified |
| Certificate issuance/renewal | DNS-01 and HTTP-01 renewal tests plus validate-before-reload behavior | HTTP-01 and RFC2136 DNS-01 paths are documented; deployment-hook rollback tests pass, but no ACME issuance or renewal has been run with a real provider |
| CrowdSec proxy-layer IP reputation | Real NGINX bouncer, operator-managed LAPI, ban→403 before origin, allowed-IP reaches origin, trusted-tunnel and spoofed-header cases | Exact-image rootless CrowdSec enforcement E2E passed in hosted CI on `666d037b155452667de490f2018e23f09c030218fe6cca48f2e05855a7b5924e`. Production LAPI connectivity and operator-specific trust settings remain deployment validation. |
| Tunnel route declaration and real-IP trust | Config-defined route class and positive/negative trust tests | Tunnel and direct route examples declare separate trust rules; positive/negative source-attribution E2E remains missing |
| Recovery, update, backup, rollback | Documented and exercised VM lifecycle procedures | Update and recovery guidance is documented; encrypted backup/restore and live rollback drills remain unaccepted |
| Security workflows and fix-aware Snyk gate | Exact-image reports, SBOMs, source analysis, gate behavior tests | Configured and CI-verified; see [CI and security scanning](ci-security.md) |

## 9. Documentation and evidence rules

`README.md` is the project overview. This file defines acceptance criteria.
`docs/virtual-machine.md` must describe and link the actual guest build and
hypervisor-neutral KVM network attachment. NGINX examples must live as runnable configuration
files and link from the deployment guide. CI documentation must describe actual
workflow behavior. Every item in the acceptance ledger changes to accepted only
after its stated verification is run; design text alone is not evidence.

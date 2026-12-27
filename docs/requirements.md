# WAF acceptance requirements

## Runtime

- Build a project-owned image on a Docker Hardened Alpine base. Track current supported releases of open-appsec and NGINX and compile the open-appsec attachment against the NGINX build it will run with.
- Run a rootless container on the host and run every WAF process as a nonzero UID inside the container, including startup. Use neither privileged mode nor the host IPC namespace.
- Ship no shell or shell-based startup in the final image. Keep the root filesystem and policy/proxy configuration read-only, with separate writable areas only where IPC, state, and logging need them.
- Run the real open-appsec engine, orchestration, registrator, transaction handler, and NGINX attachment. Preserve their real IPC and verdict path.

## Verification and maintenance

- CI tests the exact project image it builds. Check the image for shells, check actual process UIDs and isolation, and exercise a fresh WAF from configuration load through an enforced verdict. A successful test with the stock vendor image is a reference result only. CI separately builds and tests the Go runtime binary, read-only status UI, and custom image; see [CI and security scanning](ci-security.md).
- Security automation analyzes Go and C/C++ source with CodeQL, runs Snyk Code SAST on repository code and the pinned patched attachment source, and scans the exact custom image with Snyk Container. CI publishes SPDX and CycloneDX SBOMs before enforcing the fixable high/critical CVE gate. Snyk scans require the repository `SNYK_TOKEN` Actions secret; missing credentials must fail visibly, not skip scans.
- In the isolated test, mock only the external Fog endpoint, using test-only trust and no real credentials or saved enrollment. The same request must reach the origin without the deny rule; with it active, the real handler must report prevention, return HTTP 403 through NGINX, and stop the request before the origin. An allowed request must still reach the origin. Test behavioral classification and streaming separately from the explicit deny control.
- Schedule rebuilds to pick up patched base packages and current supported versions. Publish an SBOM, scan source and the exact image, and block image promotion on fixable high/critical findings.

## Deployment and observability

- Run NGINX and the behavioral WAF in a KVM virtual machine on an isolated network. Support long-lived streaming connections and a CrowdSec bouncer for IP reputation. Trust forwarded client IPs only from configured tunnel proxies, not from direct client requests.
- Support automatic certificate renewal with DNS-01 and HTTP-01. Validate the NGINX configuration before reloading. Expose operational status read-only and keep policy changes in version control.
- Provide a private Prometheus-compatible `/metrics` listener for the designated scraper, separate from public proxy and tunnel traffic. Do not put a Prometheus server in the WAF image. Use bounded labels: no raw URLs, client identifiers, or IP addresses. Report traffic, latency, deny and detect-only activity, and make loss of inspection observable. Verify that an actual deny changes the expected signal; a successful scrape is not proof of enforcement.
- Centrally managed policies and the advanced model are a production target, not a CI dependency.

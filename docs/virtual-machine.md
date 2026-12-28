# VM build, hardening, and image deployment

This guide is the generic KVM reference path for the project-owned WAF image. It is not tied to any operator's hypervisor, address plan, DNS provider, or proxied application. Copy the examples into a private deployment directory and supply the actual values there.

## Runbook phase 0 — Scope and stop conditions

Use this procedure to create a new Debian 13 KVM guest, validate its operating-system hardening, deploy the project image, and establish recovery paths. It changes guest state and creates a VM; run it only on a disposable or operator-approved KVM target. It does not configure the hypervisor network, VLANs, external firewall, production DNS, or application backends. Stop before creation if the selected libvirt network is not already isolated and approved, if the required ingress/admin CIDRs are unknown, or if the image checksum verification fails. Keep credentials and operator-specific addresses in private files, never in this repository.

## OS choice and security boundary

The reference guest is Debian 13 (Trixie) using Debian's official generic-cloud QEMU image. This is a concrete, reproducible engineering baseline, not a claim that Debian or any other general-purpose distribution is universally "the most secure." Security depends on the threat model, enabled services, update policy, kernel and hypervisor configuration, identity boundaries, and operational maintenance. This repository does not publish a comparative security ranking. Debian's official cloud image documentation identifies generic-cloud images as suitable for cloud-init environments and local QEMU use; the build script verifies the download against the SHA-512 value pinned in `scripts/vm/build-kvm-vm.sh`, not against a remotely fetched manifest. When Debian republishes the moving `latest` URL, the build intentionally fails closed until the image and checksum pin are reviewed and updated together.[1]

The host and guest are separate security boundaries. The VM build script does not install host packages, create or alter a libvirt network, edit a host firewall, or configure a VLAN. The operator must provide an existing isolated KVM/libvirt network and the approved ingress and administration source CIDRs.

Image inputs are in [`config/image-build.env`](../config/image-build.env), outside the Dockerfiles. `scripts/image/build.sh` is the single build entry point and always uses `docker build --pull`. The DHI and Go references are mutable versioned tags so routine builds resolve published base-image fixes; the open-appsec source remains digest-addressed because it supplies the engine binaries and attachment inputs.

## Runbook phase 1 — Build the Debian guest

Run `scripts/vm/build-kvm-vm.sh` on the KVM host with Bash, Python 3, `curl`, `sha512sum`, `qemu-img`, `virt-install`, `virsh`, and `cloud-localds` installed. The storage directory must be an existing libvirt-accessible directory. The script refuses to overwrite a VM disk or seed with the selected name. It downloads the official Debian 13 generic-cloud image, verifies its pinned SHA-512, renders cloud-init, creates a qcow2 guest disk and seed ISO, then defines and autostarts the VM on the already-existing network named by the operator.

Prepare a public SSH key and a password-hash file for the console-capable administrator account. The hash file must contain one complete SHA-512-crypt or yescrypt hash; it does not contain the plaintext password. Keep the cloud-init seed private because it includes this hash and the administrator's public key. The script writes the generated user-data with mode `0600` and retains the seed ISO for first-boot validation; remove that ISO after the guest is verified.

Set the inputs in the invoking shell. The strings below are parameter names, not network values:

```bash
export WAF_VM_NAME='waf-appliance'
export WAF_LIBVIRT_NETWORK='<existing isolated libvirt network>'
export WAF_VM_STORAGE_DIR='<existing libvirt-accessible storage directory>'
export WAF_ADMIN_CIDRS='<administrator source CIDR list>'
export WAF_INGRESS_CIDRS='<approved ingress source CIDR list>'
export WAF_SSH_PUBLIC_KEY_FILE='<path to administrator public key>'
export WAF_ADMIN_PASSWORD_HASH_FILE='<path to protected hash file>'
export WAF_VM_MEMORY_MB=4096
export WAF_VM_VCPUS=2
export WAF_VM_DISK_SIZE=24G
bash scripts/vm/build-kvm-vm.sh
```

CIDR variables accept comma-separated IPv4 and IPv6 networks. The guest nftables policy defaults to drop for inbound and forwarded traffic. It permits established connections, required ICMP and DHCP replies, SSH only from the supplied administrator networks, and the WAF's high host ports only from the supplied ingress networks. Outbound traffic is currently allowed for package updates, Fog, ACME, DNS, and time services; this is a documented baseline, not a complete egress allowlist. Docker documents firewall interactions for published container ports, so `nft list ruleset` alone is not proof that rootless published ports enforce the intended source ranges. Verify allowed and denied source probes on the actual guest after first boot; until then, keep an operator-controlled upstream ACL in front of the VM and do not treat this firewall example as fully accepted.

The cloud-init configuration creates a dedicated `waf-runtime` account, installs Docker CE and its rootless extras, configures subordinate UID/GID ranges, enables user lingering and the rootless user service, and disables the rootful Docker service/socket. It enables nftables, AppArmor, persistent journald, systemd time synchronization, and unattended security updates. SSH permits only public-key authentication for the named operator account and disallows root login. The seed does not enable automatic reboots: schedule controlled maintenance reboots after updates that require them, verify WAF enforcement and monitoring afterward, and return traffic only after the checks pass.

## Runbook phase 2 — Validate first boot and guest hardening

Use the hypervisor's ordinary console to wait for cloud-init to finish. Do not treat a successful VM definition as a successful guest build. Run these read-only checks inside the guest:

```bash
cloud-init status --wait
cat /etc/os-release
sudo nft list ruleset
sudo aa-status
systemctl is-enabled nftables apparmor systemd-timesyncd
systemctl is-enabled apt-daily-upgrade.timer
systemctl list-timers apt-daily-upgrade.timer
sudo sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication|authenticationmethods|allowusers) '
getent passwd waf-runtime
id waf-runtime
grep '^waf-runtime:' /etc/subuid /etc/subgid
loginctl show-user waf-runtime -p Linger
sudo systemctl is-disabled docker.service docker.socket
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker info
```

The Docker output must identify rootless security mode. `cloud-init status` must report completion; the firewall, AppArmor, time, and update checks must succeed; rootful Docker must be disabled; and lingering plus the rootless user service must persist through a reboot. Check `journalctl -u cloud-final` and the persistent journal if provisioning fails. Correct cloud-init input and rebuild a fresh disposable guest rather than weakening a hardening control to make a failed boot look green.

## Runbook phase 3 — Prepare the rootless image deployment

Prepare the repository and deployment files first. Cloud-init creates `/opt/waf` as the deployment root owned by `waf-runtime`. Keep source and operator files in their defined locations: image Dockerfiles and runtime code in `docker/`, image inputs in `config/image-build.env`, build helpers in `scripts/image/`, host provisioning in `scripts/vm/`, certificate operations in `scripts/certificates/`, and Compose plus runnable configuration examples in `examples/`. There is no Docker Bake/HCL entry point.

```bash
sudo -u waf-runtime git clone --depth 1 https://github.com/djr747/openappsec-rootless-waf.git /home/waf-runtime/openappsec-rootless-waf
sudo -u waf-runtime cp -a /home/waf-runtime/openappsec-rootless-waf/. /opt/waf/
cd /opt/waf
sudo -u waf-runtime install -m 0600 examples/deployment/.env.example /opt/waf/.env
sudo -u waf-runtime install -d -m 0700 /home/waf-runtime/.config/waf/secrets
sudo -u waf-runtime install -m 0600 examples/deployment/agent-token.example /home/waf-runtime/.config/waf/secrets/openappsec-agent-token
sudo -u waf-runtime install -m 0600 examples/crowdsec/crowdsec-nginx-bouncer.conf.example /home/waf-runtime/.config/waf/secrets/crowdsec-nginx-bouncer.conf
sudo -u waf-runtime install -d -m 0750 /opt/waf/deployment/nginx/conf.d
sudo -u waf-runtime install -m 0644 examples/nginx/conf.d/00-shared.conf deployment/nginx/conf.d/
sudo -u waf-runtime install -m 0644 examples/nginx/conf.d/10-app-one-tunneled.conf deployment/nginx/conf.d/
sudo -u waf-runtime install -m 0644 examples/nginx/conf.d/20-app-two-direct.conf deployment/nginx/conf.d/
```

Edit `/opt/waf/.env` to set guest addresses, the two pre-created rootless Docker network names, and all local paths. It is Compose interpolation only; Compose does not inject it into the container. The open-appsec token and CrowdSec LAPI key stay in separate mode-0600 files under `WAF_SECRET_ROOT`. Replace the example token with the one-time enrollment token in that file only. Edit the bouncer file with the operator-managed LAPI URL and bouncer key. Never paste either credential into `.env`, a command argument, or a tracked file.

The route files are deployment copies and are ignored by Git. Edit only those copies, replace documentation-only hostnames, backend aliases, and connector source ranges, then verify each upstream exists on the application network. Keep `examples/appsec/local_policy.yaml` as the starting policy and mount it read-only; do not edit the tracked example for a deployment.

Build the WAF image from the reviewed inputs after configuring registry authentication for the rootless `waf-runtime` account:

```bash
cd /opt/waf
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" bash /opt/waf/scripts/image/build.sh waf openappsec-rootless-waf:deployment
```

The script uses `docker build --pull` and the values in `config/image-build.env`. DHI and Go tags remain mutable versioned tags so routine rebuilds can pick up newly published base fixes. The NGINX source version/checksum and matching attachment revision are separately recorded in that external input file and passed to the build; review those against NGINX's stable release page and the attachment repository before updating them.

Create the two external rootless Docker networks named in `.env`. The application network must include each backend with the alias used by its `upstream` block. The management network must have an operator-defined subnet and the selected metrics address must be unique within it. Do not use documentation addresses as live settings.

The rootless UID mapping means container UID 65532 maps to the first subordinate UID plus 65531. Source only the local interpolation file, then run the layout helper after both private secret files exist:

```bash
cd /opt/waf
set -a
. ./.env
set +a
export WAF_SUBUID_START="$(awk -F: -v user=waf-runtime '$1 == user { print $2; exit }' /etc/subuid)"
sudo --preserve-env=WAF_STATE_ROOT,WAF_CERT_ROOT,WAF_ACME_WEBROOT,WAF_SECRET_ROOT,WAF_AGENT_TOKEN_FILE,WAF_CROWDSEC_CONFIG_PATH,WAF_SUBUID_START,WAF_RUNTIME_USER bash scripts/vm/prepare-rootless-layout.sh
getfacl -p "$WAF_SECRET_ROOT" "$WAF_AGENT_TOKEN_FILE" "$WAF_CROWDSEC_CONFIG_PATH"
```

The helper creates the persistent state, certificate, challenge-webroot, and secret directories owned by `waf-runtime`, so the unprivileged certificate-renewal service can write its files. It then grants the host UID mapped from container UID 65532 traverse-only access to the secret directory and read-only ACL access to the two regular, non-symlink secret files. The example secrets are below `/home/waf-runtime/.config/waf/secrets`; the helper adds traverse-only ACL entries to each parent directory because the container's mapped host UID is not the `waf-runtime` account. It grants no directory-list permission to that mapped UID on those parents. Re-run the helper after rotating or replacing either file, because a new inode does not inherit the old file ACL. Confirm readability with the actual rootless daemon; do not make secrets world-readable.

Validate and start the rendered deployment:

```bash
cd /opt/waf
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker compose --project-directory /opt/waf -f /opt/waf/examples/deployment/compose.yaml config --quiet
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker compose --project-directory /opt/waf -f /opt/waf/examples/deployment/compose.yaml up -d
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker inspect --format '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.Privileged}} {{.HostConfig.IpcMode}}' waf
```

The inspection must show UID/GID `65532:65532`, a read-only root filesystem, privileged mode `false`, and private IPC. Then confirm a real open-appsec Prevent event, client-visible 403, absence at the origin, a CrowdSec decision test, and exported deny-counter increment using `tests/e2e/` and `tests/crowdsec/`. A healthy container or successful metrics scrape alone does not prove inspection.

Install the systemd user units and hook as the `waf-runtime` account, then enable the services after the private Compose environment and network exist:

```bash
sudo -u waf-runtime install -d -m 0700 /home/waf-runtime/.config/systemd/user
sudo -u waf-runtime install -m 0644 scripts/certificates/waf-compose.service /home/waf-runtime/.config/systemd/user/
sudo -u waf-runtime install -m 0644 scripts/certificates/waf-cert-renew.service /home/waf-runtime/.config/systemd/user/
sudo -u waf-runtime install -m 0644 scripts/certificates/waf-cert-renew.timer /home/waf-runtime/.config/systemd/user/
sudo -u waf-runtime install -m 0750 scripts/certificates/deploy-certificate.sh /opt/waf/deploy-certificate.sh
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" systemctl --user daemon-reload
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" systemctl --user enable --now waf-compose.service waf-cert-renew.timer
```

The rootless user service is expected to remain active after logout because cloud-init enabled lingering. Verify `systemctl --user status waf-compose.service waf-cert-renew.timer` and reboot the guest once before treating boot persistence as accepted.

## Runbook phase 4 — Install certificates and validate renewal

The certificate and HTTP-01 paths are writable by the host-side Certbot renewal service. Their `:ro` flags apply only inside the WAF container: Certbot writes renewed files to the host bind-mount source, while NGINX can read but cannot alter certificates or challenge files. `scripts/certificates/deploy-certificate.sh` stages each renewed certificate on the host, grants read access only to the mapped WAF UID, validates NGINX configuration inside the container, and requests a reload only after validation succeeds. If validation or reload fails, the hook restores the previous certificate directory. Its behavior is regression-tested with success and failure fixtures; the repository does not claim that a live ACME provider or a production renewal has been exercised.

Install a certificate using one of the following challenge modes. Use a real domain and operator-controlled account email privately; the names shown below are documentation examples. Certbot's webroot authenticator uses HTTP-01 on port 80. Its DNS plugins use DNS-01; DNS-01 is the appropriate path for a tunnel-only route that has no inbound public HTTP path, and it supports wildcard certificates.[3]

HTTP-01 requires the public ACME request on TCP/80 to reach the guest's high host port 18080 through the operator-managed ingress forwarding path. The Compose template does not bind a privileged host port and the guest firewall must allow the forwarded source range. The NGINX examples serve `/.well-known/acme-challenge/` from the shared webroot before redirecting other HTTP traffic. Example issuance command:

```bash
DOCKER_HOST="unix:///run/user/$(id -u)/docker.sock" certbot --config-dir /home/waf-runtime/.config/letsencrypt \
  --work-dir /home/waf-runtime/.local/state/letsencrypt/work \
  --logs-dir /home/waf-runtime/.local/state/letsencrypt/logs \
  certonly --non-interactive --agree-tos --email "$WAF_ACME_EMAIL" \
  --webroot --webroot-path "$WAF_ACME_WEBROOT" \
  --cert-name app-two -d app-two.example.test \
  --deploy-hook /opt/waf/deploy-certificate.sh
```

DNS-01 uses the packaged Certbot RFC 2136 plugin as the provider-neutral reference. Store its credentials file under the runtime user's private configuration directory with mode `0600`; do not put DNS update credentials in this repository. Example issuance command:

```bash
DOCKER_HOST="unix:///run/user/$(id -u)/docker.sock" certbot --config-dir /home/waf-runtime/.config/letsencrypt \
  --work-dir /home/waf-runtime/.local/state/letsencrypt/work \
  --logs-dir /home/waf-runtime/.local/state/letsencrypt/logs \
  certonly --non-interactive --agree-tos --email "$WAF_ACME_EMAIL" \
  --authenticator dns-rfc2136 \
  --dns-rfc2136-credentials /home/waf-runtime/.config/letsencrypt/rfc2136.ini \
  --dns-rfc2136-propagation-seconds 60 \
  --cert-name app-one -d app-one.example.test \
  --deploy-hook /opt/waf/deploy-certificate.sh
```

After a successful first issuance, the deploy hook installs the certificate and reloads NGINX. The timer runs `certbot renew` twice daily; Certbot renews only certificates that are due. Verify renewal state with `certbot certificates` and a manual dry run using the selected authenticator, then inspect the user service journal. A dry run does not prove a production provider's DNS/API credentials or edge forwarding; those remain operator-specific acceptance checks.

## Runbook phase 5 — Update, back up, roll back, and recover

Keep the VM image and the WAF container image as separate release units. To update the image, build and scan the candidate, run the exact-image E2E and NGINX configuration tests, then update the private Compose image reference and recreate the container. Do not replace the currently running image until its candidate is verified. Preserve the previous image tag and the prior private configuration so rollback is a Compose image/config rollback, not an in-place mutation of the running container.

Back up the VM definition and encrypted guest data through the operator's approved backup system. The WAF state directory includes enrollment credentials and must be encrypted at rest and access-controlled. Keep private TLS keys and DNS credentials out of source control and include them in backup only under the operator's secret-handling policy. The cloud-init seed contains an administrator password hash and should be deleted after first-boot checks. This repository does not yet automate encrypted backups, restore drills, or hypervisor recovery; those are acceptance gaps, not claims of completion.

For a failed guest provisioning run, inspect cloud-init and system logs from the console. For a failed WAF startup, inspect `docker compose logs waf`, the rootless daemon journal, and the mounted persistent agent logs. Do not clear or replace `/etc/cp/data` without preserving a secure backup; doing so can lose enrollment state and force a new registration. If the WAF fails its enforcement check, remove it from traffic at the operator-controlled ingress and restore the last verified image/configuration.

## NGINX and policy examples

The local open-appsec policy example is [`../examples/appsec/local_policy.yaml`](../examples/appsec/local_policy.yaml). It explicitly selects `prevent-learn` and a 403 custom response; `detect-learn` alone does not block. Compose mounts this file read-only. Review and adapt it for production and prove its behavior through a real proxied request.

The route templates are under [`../examples/nginx/conf.d`](../examples/nginx/conf.d/). They contain two hosts and independent upstreams; they demonstrate tunnel-source-only forwarded-IP trust, direct-route source attribution, WebSocket upgrade headers, upstream keepalive, request-size and connection/rate limits, TLS settings, safe HTTP redirection, and a distinct unbuffered long-lived event route. The test at `../tests/config/validate-nginx-examples.sh` runs `nginx -t` inside the exact custom image with temporary test certificates. This is syntax validation, not route-level end-to-end acceptance: deployment-specific connector attribution and real backend streaming still need an E2E gate.

The image includes the CrowdSec NGINX Lua bouncer. Configure it with a private, read-only file that points to the operator-managed Local API; the image does not host CrowdSec detection or LAPI services. See the preparation and test procedure in [`crowdsec.md`](crowdsec.md). The exact-image rootless bouncer test passed in hosted CI on commit `666d037b155452667de490f2018e23f09c030218fe6cca48f2e05855a7b5924e`. Production LAPI connectivity and operator-specific trust settings still require deployment validation.

## Acceptance status

The custom image build and credential-free real-handler enforcement are exercised by repository CI. The sanitized NGINX examples are now multi-host and config-tested. The guest generator, rootless deployment template, and certificate deployment hook are present and their local regression checks run, but the KVM guest has not been booted in this environment and no real ACME issuance or renewal has been completed here. Route-level E2E, a private metrics scrape from a real management network, behavioral-classification acceptance, encrypted backup/restore, and live reboot/rollback drills remain unaccepted. The requirements ledger in [`requirements.md`](requirements.md) is the definitive status record.

## Sources

1. [Debian official cloud images](https://cloud.debian.org/images/cloud/) and [current Trixie image manifest](https://cloud.debian.org/images/cloud/trixie/latest/SHA512SUMS).
2. [Docker Engine rootless mode](https://docs.docker.com/engine/security/rootless/) (installation prerequisites, subordinate UID/GID mapping, lingering, and service startup).
3. [Docker Engine on Debian](https://docs.docker.com/engine/install/debian/) (supported Debian releases, signed APT repository, packages, and published-port firewall limitations).
4. [Debian `unattended-upgrade(8)` manual](https://manpages.debian.org/trixie/unattended-upgrades/unattended-upgrade.8.en.html) (APT periodic security updates and the `apt-daily-upgrade.service` execution path).
5. [Certbot user guide](https://eff-certbot.readthedocs.io/en/stable/using.html) (webroot HTTP-01, DNS plugins, issuance and renewal hooks).

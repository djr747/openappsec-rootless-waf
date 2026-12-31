# VM build, hardening, and image deployment

This guide is the generic KVM reference path for the project-owned WAF image. It is not tied to any operator's hypervisor, address plan, DNS provider, or proxied application. Copy the examples into a private deployment directory and supply the actual values there.

## Runbook phase 0 — Scope and stop conditions

Use this procedure to create a new Debian 13 KVM guest, validate its operating-system hardening, deploy the project image, and establish recovery paths. It changes guest state and creates a VM; run it only on a disposable or operator-approved KVM target. It does not configure the hypervisor network, VLANs, external firewall, production DNS, or application backends. Stop before creation if the selected libvirt network is not already isolated and approved, if the required ingress/admin CIDRs are unknown, or if the image checksum verification fails. Keep credentials and operator-specific addresses in private files, never in this repository.

## OS choice and security boundary

The reference guest is Debian 13 (Trixie) using Debian's official generic-cloud QEMU image. This is a concrete, reproducible engineering baseline, not a claim that Debian or any other general-purpose distribution is universally "the most secure." Security depends on the threat model, enabled services, update policy, kernel and hypervisor configuration, identity boundaries, and operational maintenance. This repository does not publish a comparative security ranking. Debian's official cloud image documentation identifies generic-cloud images as suitable for cloud-init environments and local QEMU use; the build script verifies the download against the SHA-512 value pinned in `scripts/vm/build-kvm-vm.sh`, not against a remotely fetched manifest. When Debian republishes the moving `latest` URL, the build intentionally fails closed until the image and checksum pin are reviewed and updated together.[1]

The host and guest are separate security boundaries. The VM build script does not install host packages, create or alter a libvirt network, edit a host firewall, or configure a VLAN. The operator must provide an existing isolated KVM/libvirt network and the approved ingress and administration source CIDRs.

Image inputs are in [`config/image-build.env`](../config/image-build.env), outside the Dockerfiles. `scripts/image/build.sh` is the single build entry point. Ordinary local builds use `docker build --pull`; the opt-in Buildx release path uses `docker buildx build --pull`. BuildKit is required for the Dockerfile's `FROM --platform` syntax; use the Buildx path for multi-platform builds. The DHI and Go references are mutable versioned tags so routine builds resolve published base-image fixes; the open-appsec source remains digest-addressed because it supplies the engine binaries and attachment inputs.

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

Prepare the repository and deployment files first. Cloud-init creates `/opt/waf` as the deployment root owned by `waf-runtime`. Keep source and operator files in their defined locations: image Dockerfiles and runtime code in `docker/`, image inputs in `config/image-build.env`, build helpers in `scripts/image/`, host provisioning in `scripts/vm/`, the Compose container-lifecycle unit in `config/systemd/user/waf-compose.service`, and Compose plus runnable configuration examples in `examples/`. There is no Docker Bake/HCL entry point.

Set `WAF_SOURCE_REF` to the full commit SHA of the reviewed source. The checkout is detached at `FETCH_HEAD`; do not substitute a moving branch. Verify that `rev-parse HEAD` prints the requested SHA before copying the tree.

Edit private files as `waf-runtime` throughout this runbook. Use an unprivileged administrator account only for the explicitly privileged layout commands; do not edit runtime-owned files as that account.

```bash
export WAF_SOURCE_REF='REPLACE_WITH_REVIEWED_COMMIT'
sudo -u waf-runtime git init /home/waf-runtime/openappsec-rootless-waf
sudo -u waf-runtime git -C /home/waf-runtime/openappsec-rootless-waf remote add origin https://github.com/djr747/openappsec-rootless-waf.git
sudo -u waf-runtime git -C /home/waf-runtime/openappsec-rootless-waf fetch --depth 1 origin "$WAF_SOURCE_REF"
sudo -u waf-runtime git -C /home/waf-runtime/openappsec-rootless-waf checkout --detach FETCH_HEAD
sudo -u waf-runtime git -C /home/waf-runtime/openappsec-rootless-waf rev-parse HEAD
sudo -u waf-runtime cp -a /home/waf-runtime/openappsec-rootless-waf/. /opt/waf/
cd /opt/waf
sudo -u waf-runtime install -m 0600 examples/deployment/.env.example /opt/waf/.env
sudo -u waf-runtime install -d -m 0700 /home/waf-runtime/.config/waf/secrets
sudo -u waf-runtime install -d -m 0700 /home/waf-runtime/.local/share/waf/state
sudo -u waf-runtime install -m 0600 examples/deployment/agent-token.example /home/waf-runtime/.config/waf/secrets/openappsec-agent-token
sudo -u waf-runtime install -m 0600 examples/crowdsec/crowdsec-nginx-bouncer.conf.example /home/waf-runtime/.config/waf/secrets/crowdsec-nginx-bouncer.conf
sudo -u waf-runtime install -d -m 0700 /opt/waf/deployment/nginx/conf.d
sudo -u waf-runtime install -d -m 0700 /opt/waf/deployment/appsec
sudo -u waf-runtime install -m 0600 examples/nginx/conf.d/00-shared.conf deployment/nginx/conf.d/
sudo -u waf-runtime install -m 0600 examples/nginx/conf.d/10-app-one-tunneled.conf deployment/nginx/conf.d/
sudo -u waf-runtime install -m 0600 examples/nginx/conf.d/20-app-two-direct.conf deployment/nginx/conf.d/
sudo -u waf-runtime install -m 0600 examples/appsec/local_policy.yaml deployment/appsec/local_policy.yaml
sudo -u waf-runtime install -m 0600 examples/deployment/acme-certificates.example.json /home/waf-runtime/.config/waf/secrets/acme-certificates.json
```

Using that account, edit `/opt/waf/.env` to set guest addresses, the two pre-created rootless Docker network names, `WAF_PROJECT_ROOT=/opt/waf`, and all local paths. It is Compose interpolation only; Compose does not inject it into the container. The open-appsec token and CrowdSec LAPI key stay in separate mode-0600 files under `WAF_SECRET_ROOT`. Replace the example token with the one-time enrollment token in that file only. Edit the bouncer file with the operator-managed LAPI URL and bouncer key. Edit the private ACME manifest at `WAF_ACME_CONFIG_PATH` with the real account and certificate requests; never use the example email or domains unchanged. Never paste either credential into `.env`, a command argument, or a tracked file.

The route files and `deployment/appsec/local_policy.yaml` are deployment copies and are ignored by Git. Using the same account, edit only those copies, replace documentation-only hostnames, backend aliases, and connector source ranges, then verify each upstream exists on the application network. Compose mounts the private policy copy read-only; do not edit or mount the tracked example for a deployment.

Build the WAF image from the reviewed inputs after configuring registry authentication for the rootless `waf-runtime` account:

```bash
cd /opt/waf
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" bash /opt/waf/scripts/image/build.sh waf openappsec-rootless-waf:deployment
```

Ordinary local builds use `docker build --pull`. The hosted CI and Release workflows
use separate native Buildx jobs, one per architecture, and each cached job has its own
GHA cache scope. Both architectures build the OpenAppSec installer payload from the
tagged source first and export it as a prebuilt archive; the image jobs then reuse that
archive as the `openappsec-source-build` Buildx named context instead of compiling the
source again. The Actions handoff uses a tar artifact with `archive: false` to preserve
executable permissions, and each archive carries an `openappsec-payload.txt` metadata
file recording the architecture, Alpine version, OpenAppSec tag, and source repository.
For an optional local payload export, use `scripts/image/build-openappsec.sh` with the
target architecture and rootless Buildx and the same registry authentication, then set
`OPENAPPSEC_BINARIES_DIR` to the exported directory when calling
`scripts/image/build.sh`. The source-build fallback requires GitHub network access to
clone the tagged repository; a prebuilt payload artifact avoids that source clone. Do
not replace the hosted path with one local multi-platform push: it would require
emulation and would not validate the native per-architecture build.

For a manual architecture-specific push, use the matching native runner and an
architecture-specific tag. This example is AMD64; on native ARM64 use
`DOCKER_PLATFORMS=linux/arm64` and the `arm64-REPLACE_WITH_VERSION` tag instead:

```bash
export DOCKER_BUILDX=1
export DOCKER_PLATFORMS=linux/amd64
export DOCKER_PUSH=1
export DOCKER_PROVENANCE=true
sudo -u waf-runtime --preserve-env=DOCKER_BUILDX,DOCKER_PLATFORMS,DOCKER_PUSH,DOCKER_PROVENANCE \
  env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" \
  bash /opt/waf/scripts/image/build.sh waf ghcr.io/djr747/openappsec-rootless-waf:amd64-REPLACE_WITH_VERSION
```

The hosted release merges the `amd64-REPLACE_WITH_VERSION` and
`arm64-REPLACE_WITH_VERSION` images with `docker buildx imagetools create`, then
verifies both platforms before publishing the public aliases. A manual
two-architecture release must use the same manifest merge and verification;
GHA cache variables are workflow-only and are not needed for a local build.

Do not use `DOCKER_PUSH=1` for an unreviewed local build. The script uses the values in `config/image-build.env`. DHI and Go tags remain mutable versioned tags so routine rebuilds can pick up newly published base fixes. The NGINX source version/checksum and matching attachment revision are separately recorded in that external input file and passed to the build; review those against NGINX's stable release page and the attachment repository before updating them.

Create the two external rootless Docker networks named in `.env`. Set the management subnet placeholder to the operator-defined CIDR; the application network must include each backend with the alias used by its `upstream` block. The management metrics address must be unique within that subnet. Do not use documentation addresses as live settings. This block reads the private `.env` as `waf-runtime`:

```bash
sudo -u waf-runtime bash -c '
  cd /opt/waf
  set -a
  . ./.env
  set +a
  export HOME=/home/waf-runtime
  export XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)"
  export DOCKER_HOST="unix://${XDG_RUNTIME_DIR}/docker.sock"
  export WAF_MANAGEMENT_SUBNET="REPLACE_WITH_PRIVATE_MANAGEMENT_SUBNET"
  docker network create "$WAF_APPLICATION_NETWORK"
  docker network create --subnet="$WAF_MANAGEMENT_SUBNET" "$WAF_MANAGEMENT_NETWORK"
'
```

The rootless UID mapping means container UID 65532 maps to the first subordinate UID plus 65531. Install the helper in a root-owned location and run it with validated inputs passed as data, not by sourcing the runtime-writable `.env`:

```bash
sudo install -m 0755 -o root -g root /opt/waf/scripts/vm/prepare-rootless-layout.sh /usr/local/sbin/prepare-rootless-layout.sh

# The helper reads plain KEY=VALUE assignments and never evaluates .env.
# Dedicated roots are selected by the privileged caller, not by the env file.
sudo WAF_SUBUID_START="$(awk -F: -v user=waf-runtime "\$1 == user { print \$2; exit }" /etc/subuid)" \
     WAF_ALLOWED_PROJECT_ROOT="/opt/waf" \
     WAF_ALLOWED_STATE_ROOT="/home/waf-runtime/.local/share/waf/state" \
     WAF_ALLOWED_SECRET_ROOT="/home/waf-runtime/.config/waf/secrets" \
     /usr/local/sbin/prepare-rootless-layout.sh --env-file /opt/waf/.env

getfacl -p /opt/waf/deployment/appsec/local_policy.yaml /opt/waf/deployment/nginx/conf.d /opt/waf/deployment/nginx/conf.d/*.conf
```

The env-file parser accepts only plain `KEY=VALUE` assignments for its six path variables. Quoted values, `export` prefixes, and shell expansion are rejected rather than evaluated. `WAF_ALLOWED_PROJECT_ROOT`, `WAF_ALLOWED_STATE_ROOT`, and `WAF_ALLOWED_SECRET_ROOT` are existing, non-symlink directories chosen by the privileged caller. The project, state, and secret root values must exactly match their dedicated roots; ACME, token, and CrowdSec files must be below the secret root. Every declared path and ACL update is restricted to the corresponding root.

The helper validates existing private inputs: the declarative manifest, agent token, CrowdSec configuration, policy, and NGINX route files. It creates only the persistent agent-state directories and applies the required ACLs; it does not create or replace configuration inputs. Docker named volumes own the ACME account/key state and HTTP-01 challenge files inside the container; no host certificate directory or host renewal writer is required. For the private declarative manifest, token, CrowdSec configuration, policy, and NGINX route files, the helper grants the host UID mapped from container UID 65532 traverse-only access to parent directories, read/traverse access to the NGINX route directory, and read-only access to each file. The example secret files are below `/home/waf-runtime/.config/waf/secrets`; the helper adds the required ACL entries because the mapped UID is not the `waf-runtime` account. It grants no directory-list permission to parent directories. Re-run the helper after rotating or replacing any declared file, because a new inode does not inherit the old file ACL. Confirm readability with the actual rootless daemon; do not make these files world-readable.

The WAF image contains the native ACME client and the runtime certificate manager. The supported deployment has no host Certbot, renewal timer, or certificate deployment hook. Compose sets `WAF_ACME_REQUIRED=true`, so a missing or unreadable manifest fails startup instead of silently disabling TLS. Phase 3 installed the example as the private file named by `WAF_ACME_CONFIG_PATH`; edit that private copy as `waf-runtime` with the real domains, account email, ACME server, challenge settings, and renewal interval before starting the container. Do not put private keys, ACME account state, or DNS credentials in the manifest or Git.

For HTTP-01, set each certificate's `challenge.type` to `http-01` and leave `challenge.webroot` as `/var/lib/acme-webroot` (the default). The Compose template stores that webroot in a Docker named volume, and both NGINX virtual hosts serve `/.well-known/acme-challenge/` from it. Public ACME TCP/80 requests must be forwarded by the operator-managed ingress path to the guest's high host port `18080`; the Compose template does not create a privileged host listener. A tunnel-only route has no inbound public HTTP path, so use DNS-01 for that route instead.

For DNS-01, set `challenge.type` to `dns-01`, set `challenge.provider` to a provider supported by the pinned native client, and set `challenge.credentialsFile` to a read-only file such as `/run/secrets/dns-provider`. Add that file as a Compose secret read-only where the provider requires it. Never place DNS update credentials in the manifest, image, or source control. The manifest schema and validation rules are implemented in `docker/waf/runtime/acme.go`; the example manifest demonstrates HTTP-01 only.

At startup the manager reads the manifest and restores valid certificates from the persistent Docker volume `/var/lib/waf/acme`. Existing certificates are reused across container restarts; missing initial certificates use a temporary bootstrap pair only until initial issuance succeeds. Live pairs are staged below `/etc/waf/certs` on a writable tmpfs and atomically promoted after certificate/key consistency checks and `nginx -t`. Renewal performs a graceful NGINX reload, not a container restart. A failed validation or reload restores the previous live and persistent pair.

## Runbook phase 4 — Start and validate the deployment

Validate and start the rendered deployment:

```bash
cd /opt/waf
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker compose --project-directory /opt/waf -f /opt/waf/examples/deployment/compose.yaml config --quiet
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker compose --project-directory /opt/waf -f /opt/waf/examples/deployment/compose.yaml up -d
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker inspect --format '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.Privileged}} {{.HostConfig.IpcMode}}' waf
```

The inspection must show UID/GID `65532:65532`, a read-only root filesystem, privileged mode `false`, and private IPC. The repository E2E scripts launch separate fixture containers; they do not validate this deployed Compose service. Use `tests/e2e/` and `tests/crowdsec/` only for image-level acceptance. For this deployment, separately verify a real open-appsec Prevent event, client-visible 403, absence at the configured origin, a CrowdSec decision against the operator-managed LAPI, and the exported deny-counter increment on the actual management network. Those deployed-service checks remain an acceptance gap until performed; a healthy container or successful metrics scrape alone does not prove inspection.

Install only the systemd user unit for the Compose container lifecycle after the private environment and networks exist. Certificate issuance and renewal are handled inside the WAF container; there is no host certificate timer or deployment hook to install.

```bash
sudo -u waf-runtime install -d -m 0700 /home/waf-runtime/.config/systemd/user
sudo -u waf-runtime install -m 0644 config/systemd/user/waf-compose.service /home/waf-runtime/.config/systemd/user/
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" systemctl --user daemon-reload
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" systemctl --user enable --now waf-compose.service
```

The rootless user service remains active after logout because cloud-init enabled lingering. Verify `systemctl --user status waf-compose.service` and reboot the guest once before treating boot persistence as accepted.

Validate the rendered deployment and inspect the native client directly (the image intentionally has no shell):

```bash
cd /opt/waf
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker compose --project-directory /opt/waf -f /opt/waf/examples/deployment/compose.yaml config --quiet
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker exec waf /usr/local/bin/lego --version
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker exec waf /usr/sbin/nginx -t
sudo -u waf-runtime env HOME=/home/waf-runtime XDG_RUNTIME_DIR="/run/user/$(id -u waf-runtime)" DOCKER_HOST="unix:///run/user/$(id -u waf-runtime)/docker.sock" docker compose --project-directory /opt/waf -f /opt/waf/examples/deployment/compose.yaml logs --tail=100 waf
```

The repository's Go tests exercise manifest parsing, restart restoration, bootstrap issuance, successful promotion, and rollback with a fake ACME executor. On 2026-12-28, a separate isolated rootless run used the exact working-tree image `sha256:b5dff2d3252a3c6e36a202230b2ebfc9ca4b3c5db1e547dcfad494392652bf38`, its native `lego` 5.10.3, and the real manager to verify native-client and manager issuance, persistent-state reuse after clearing live state, and no reload for an up-to-date renewal. The manager test stubbed NGINX reload. It did not exercise a real DNS provider, public HTTP-01 edge forwarding, a full container restart, or an actual NGINX renewal reload; those remain acceptance gaps.

## Runbook phase 5 — Update, back up, roll back, and recover

Keep the VM image and the WAF container image as separate release units. To update the image, build and scan the candidate, run the exact-image E2E and NGINX configuration tests, then update the private Compose image reference and recreate the container. Do not replace the currently running image until its candidate is verified. Preserve the previous image tag and the prior private configuration so rollback is a Compose image/config rollback, not an in-place mutation of the running container.

Back up the VM definition and encrypted guest data through the operator's approved backup system. The WAF state directory includes enrollment credentials and must be encrypted at rest and access-controlled. Back up the persistent `waf_acme_state` named volume and the private declarative manifest under the same secret-handling policy; ACME account material and private keys must never enter source control. DNS credentials remain separate read-only secrets. The cloud-init seed contains an administrator password hash and should be deleted after first-boot checks. This repository does not yet automate encrypted backups, restore drills, or hypervisor recovery; those are acceptance gaps, not claims of completion.

For a failed guest provisioning run, inspect cloud-init and system logs from the console. For a failed WAF startup, inspect `docker compose logs waf`, the rootless daemon journal, and the mounted persistent agent logs. Do not clear or replace `/etc/cp/data` without preserving a secure backup; doing so can lose enrollment state and force a new registration. If the WAF fails its enforcement check, remove it from traffic at the operator-controlled ingress and restore the last verified image/configuration.

## NGINX and policy examples

The local open-appsec policy example is [`../examples/appsec/local_policy.yaml`](../examples/appsec/local_policy.yaml). It explicitly selects `prevent-learn` and a 403 custom response; `detect-learn` alone does not block. Copy it to `deployment/appsec/local_policy.yaml` for each deployment; Compose mounts that private copy read-only. Review and adapt the private copy for production and prove its behavior through a real proxied request.

The route templates are under [`../examples/nginx/conf.d/`](../examples/nginx/conf.d/). They contain two hosts and independent upstreams; they demonstrate tunnel-source-only forwarded-IP trust, direct-route source attribution, WebSocket upgrade headers, upstream keepalive, request-size and connection/rate limits, TLS settings, safe HTTP redirection, and a distinct unbuffered long-lived event route. The test at `../tests/config/validate-nginx-examples.sh` runs `nginx -t` inside the exact custom image with temporary test certificates; it passed locally on 2026-12-28. This is syntax validation, not route-level end-to-end acceptance for those two example routes. The separate open-appsec enforcement E2E passed locally with a real proxy and origin, but deployment-specific connector attribution and real backend streaming still need an E2E gate.

The image includes the CrowdSec NGINX Lua bouncer. Configure it with a private, read-only file that points to the operator-managed Local API; the image does not host CrowdSec detection or LAPI services. See the preparation and test procedure in [`crowdsec.md`](crowdsec.md). The exact-image rootless bouncer test passed locally on 2026-12-28 for image `sha256:b5dff2d3252a3c6e36a202230b2ebfc9ca4b3c5db1e547dcfad494392652bf38`, including ban-before-origin, allowed-client forwarding, and untrusted forwarded-header rejection. The historical hosted run 52151987688 on commit `666d037b155452667de490f2018e23f09c030218fe6cca48f2e05855a7b5924e`, in the job `WAF enforcement and metrics integration tests`, remains scoped to that commit. Production LAPI connectivity and operator-specific trust settings still require deployment validation.

## Acceptance status

The exact custom-image build from the current working tree passed local rootless NGINX configuration, credential-free real-handler enforcement, and CrowdSec bouncer checks on 2026-12-28 (image `sha256:b5dff2d3252a3c6e36a202230b2ebfc9ca4b3c5db1e547dcfad494392652bf38`). The sanitized NGINX examples are multi-host and syntax-tested; their route-level E2E remains missing. The guest generator, rootless deployment template, and in-image declarative certificate manager are present; local Go and configuration regression checks pass. Isolated Pebble issuance and persistent-state reuse passed with the real manager, but the KVM guest has not been booted and production-provider DNS/HTTP validation, a full container restart, and an actual NGINX renewal reload remain unaccepted. Route-level E2E for the example routes, a private metrics scrape from a real management network, behavioral-classification acceptance, encrypted backup/restore, and live reboot/rollback drills remain unaccepted. The requirements ledger in [`requirements.md`](requirements.md) is the definitive status record.

## Sources

1. [Debian official cloud images](https://cloud.debian.org/images/cloud/) and [current Trixie image manifest](https://cloud.debian.org/images/cloud/trixie/latest/SHA512SUMS).
2. [Docker Engine rootless mode](https://docs.docker.com/engine/security/rootless/) (installation prerequisites, subordinate UID/GID mapping, lingering, and service startup).
3. [Docker Engine on Debian](https://docs.docker.com/engine/install/debian/) (supported Debian releases, signed APT repository, packages, and published-port firewall limitations).
4. [Debian `unattended-upgrade(8)` manual](https://manpages.debian.org/trixie/unattended-upgrades/unattended-upgrade.8.en.html) (APT periodic security updates and the `apt-daily-upgrade.service` execution path).
5. [lego documentation](https://go-acme.github.io/lego/) and [v5.10.3 release](https://github.com/go-acme/lego/releases/tag/v5.10.3) (native ACME client and pinned runtime version).

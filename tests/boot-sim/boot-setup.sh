#!/usr/bin/env bash
#
# Boot-time setup for the WAF boot-persistence simulation.
#
# Runs automatically on every boot (waf-boot-setup.service) and reproduces, in order,
# what the production guest does across first boot + operator runbook:
#   1. ensure the waf-runtime user manager is up (lingering),
#   2. install + enable rootless Docker for waf-runtime (user docker.service),
#   3. build the lightweight WAF stand-in image the compose stack references,
#   4. materialize the deployment deps the real compose.yaml requires
#      (.env, external networks, agent-token secret, manifest/volume files),
#   5. install, enable, and start the real waf-compose.service user unit.
#
# It is idempotent so the restart leg can re-run it safely. It must never be invoked
# by hand to "make the test pass" — the point is that boot alone reaches a running stack.
set -euo pipefail

WAF_USER=waf-runtime
WAF_HOME="/home/${WAF_USER}"
COMPOSE_FILE=/opt/waf/examples/deployment/compose.yaml
PROJECT_ROOT=/opt/waf/project
STATE_ROOT=/opt/waf/state
APP_NET=waf-sim-app
MGMT_NET=waf-sim-mgmt
MGMT_IP=172.28.1.10
STANDIN_IMAGE=localhost/waf-standin:latest

uid="$(id -u "${WAF_USER}")"
XDG="/run/user/${uid}"

log() { printf '[waf-boot-setup] %s\n' "$*"; }
die() { log "FATAL: $*"; exit 1; }

# Run a command as waf-runtime with the user-session environment systemd-user needs.
usr() {
    runuser -u "${WAF_USER}" -- env \
        HOME="${WAF_HOME}" \
        XDG_RUNTIME_DIR="${XDG}" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG}/bus" \
        PATH="/usr/bin:/sbin:/usr/sbin:/usr/local/bin:/usr/local/sbin:${PATH}" \
        "$@"
}

wait_for() { # wait_for <desc> <seconds> <cmd...>
    local desc=$1 secs=$2; shift 2
    local i
    for ((i=0; i<secs; i++)); do
        if "$@" >/dev/null 2>&1; then return 0; fi
        sleep 1
    done
    return 1
}

# 1. User manager for waf-runtime (lingering should already start it; be explicit).
systemctl start "user@${uid}.service"
wait_for "user@${uid}.service active" 30 systemctl is-active "user@${uid}.service" \
    || die "user@${uid}.service did not become active"
log "user@${uid}.service is active"

# 2. Rootless Docker: install once, then ensure the user docker.service is enabled+up.
if ! usr systemctl --user cat docker.service >/dev/null 2>&1; then
    log "installing rootless Docker for ${WAF_USER}"
    usr dockerd-rootless-setuptool.sh install >/dev/null 2>&1 \
        || die "dockerd-rootless-setuptool.sh install failed"
fi

# Nested-container storage fix: rootless Docker's default overlay storage cannot be
# mounted inside this container (the overlay mount returns "invalid argument"), which
# breaks image builds. Force the vfs storage driver and disable the containerd image
# store. This is written before the daemon (re)starts so the first boot and the
# restart leg both run vfs consistently; vfs data lives in the container filesystem
# and therefore persists across `docker restart`.
install -d -m 0700 -o "${WAF_USER}" -g "${WAF_USER}" "${WAF_HOME}/.config/docker"
cat > "${WAF_HOME}/.config/docker/daemon.json" <<'JSON'
{
  "features": { "containerd-snapshotter": false },
  "storage-driver": "vfs"
}
JSON
chown "${WAF_USER}:${WAF_USER}" "${WAF_HOME}/.config/docker/daemon.json"

usr systemctl --user enable docker.service >/dev/null 2>&1 || true
# Only (re)start the daemon when it is not already up on the vfs driver, so a
# restart-leg auto-start (user manager reaching default.target) is not disrupted.
driver="$(usr docker info --format '{{.Driver}}' 2>/dev/null || true)"
if [ "${driver}" != "vfs" ]; then
    log "restarting rootless Docker to apply vfs storage (current driver: ${driver:-none})"
    usr systemctl --user restart docker.service >/dev/null 2>&1 || true
fi
usr systemctl --user start docker.service >/dev/null 2>&1 || true
wait_for "rootless docker responsive" 90 usr docker info \
    || die "rootless Docker did not become responsive"
log "rootless Docker is responsive (storage driver: $(usr docker info --format '{{.Driver}}' 2>/dev/null || echo unknown))"

# 3. Stand-in image for the compose stack (real WAF image is covered by E2E).
if ! usr docker image inspect "${STANDIN_IMAGE}" >/dev/null 2>&1; then
    log "building WAF stand-in image"
    if ! usr docker build -t "${STANDIN_IMAGE}" \
            -f /opt/waf/waf-standin.Dockerfile /opt/waf \
            >/tmp/waf-standin-build.log 2>&1; then
        log "stand-in image build failed; tail of build log:"
        tail -n 25 /tmp/waf-standin-build.log 2>/dev/null | sed 's/^/[waf-boot-setup]   /' || true
        die "stand-in image build failed"
    fi
fi
log "stand-in image present"

# 4. Deployment deps required by the real compose.yaml.
log "materializing deployment deps"
cat > /opt/waf/.env <<EOF
WAF_IMAGE=${STANDIN_IMAGE}
WAF_FOG_ADDRESS=fog.boot-sim.invalid
WAF_METRICS_ADDRESS=${MGMT_IP}
WAF_BIND_ADDRESS=127.0.0.1
WAF_PROJECT_ROOT=${PROJECT_ROOT}
WAF_ACME_CONFIG_PATH=${PROJECT_ROOT}/acme/certificates.json
WAF_CROWDSEC_CONFIG_PATH=${PROJECT_ROOT}/crowdsec/bouncer.conf
WAF_STATE_ROOT=${STATE_ROOT}
WAF_AGENT_TOKEN_FILE=${PROJECT_ROOT}/agent/token
WAF_APPLICATION_NETWORK=${APP_NET}
WAF_MANAGEMENT_NETWORK=${MGMT_NET}
EOF

usr docker network create --subnet 172.28.0.0/24 "${APP_NET}"  >/dev/null 2>&1 || true
usr docker network create --subnet 172.28.1.0/24 "${MGMT_NET}" >/dev/null 2>&1 || true

install -d -m 0755 "${PROJECT_ROOT}/deployment/nginx/conf.d"
install -d -m 0755 "${PROJECT_ROOT}/deployment/appsec"
install -d -m 0755 "${PROJECT_ROOT}/acme"
install -d -m 0755 "${PROJECT_ROOT}/crowdsec"
install -d -m 0755 "${PROJECT_ROOT}/agent"
install -d -m 0755 "${STATE_ROOT}/data"
install -d -m 0755 "${STATE_ROOT}/logs"
# World-readable: the container runs as 65532, which rootless maps into the subuid range.
printf '' > "${PROJECT_ROOT}/deployment/nginx/conf.d/default.conf"
printf '[]\n' > "${PROJECT_ROOT}/deployment/appsec/local_policy.yaml"
printf '{}\n' > "${PROJECT_ROOT}/acme/certificates.json"
printf '' > "${PROJECT_ROOT}/crowdsec/bouncer.conf"
printf 'boot-sim-agent-token\n' > "${PROJECT_ROOT}/agent/token"
chmod -R a+rX "${PROJECT_ROOT}" "${STATE_ROOT}" /opt/waf/.env
chown -R "${WAF_USER}:${WAF_USER}" "${PROJECT_ROOT}" "${STATE_ROOT}" /opt/waf/.env

# 5. Install + enable + start the real waf-compose.service user unit.
install -d -m 0755 -o "${WAF_USER}" -g "${WAF_USER}" "${WAF_HOME}/.config/systemd/user"
install -m 0644 -o "${WAF_USER}" -g "${WAF_USER}" \
    /opt/waf/waf-compose.service "${WAF_HOME}/.config/systemd/user/waf-compose.service"
usr systemctl --user daemon-reload
usr systemctl --user enable waf-compose.service >/dev/null 2>&1 || true
# Use start (not restart): on the restart leg the user manager may already be
# auto-starting this enabled unit, and a restart would kill an in-progress bring-up.
usr systemctl --user start waf-compose.service >/dev/null 2>&1 || true

wait_for "waf-compose.service active" 90 \
    usr systemctl --user is-active waf-compose.service \
    || log "WARNING: waf-compose.service not active yet"
log "waf-compose.service state: $(usr systemctl --user is-active waf-compose.service 2>/dev/null || echo unknown)"
log "compose ps:"
usr docker compose --project-directory /opt/waf -f "${COMPOSE_FILE}" ps 2>&1 | sed 's/^/[waf-boot-setup]   /' || true
log "boot setup complete"
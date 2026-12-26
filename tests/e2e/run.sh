#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fixture=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
image='ghcr.io/openappsec/agent-unified@sha256:94d669cad15b40b4bef568abb0b00b09823b98276fa9c7154ae60961184a096e'

if [[ $(docker info --format '{{json .SecurityOptions}}') != *'"name=rootless"'* ]]; then
    printf 'This test requires a rootless Docker daemon\n' >&2
    exit 1
fi
for binary in jq openssl; do
    command -v "$binary" >/dev/null
done

work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/openappsec-e2e.XXXXXXXX")
network=${work##*/}
fog_name="$network-fog"
fog=''
waf=''
created_network=false

cleanup() {
    local status=$?
    trap - EXIT
    if ((status != 0)); then
        if [[ -n $waf ]]; then docker logs --tail 45 "$waf" >&2 || true; fi
        if [[ -n $fog ]]; then docker logs --tail 25 "$fog" >&2 || true; fi
    fi
    if [[ -n $waf ]]; then docker rm -f "$waf" >/dev/null || status=1; fi
    if [[ -n $fog ]]; then docker rm -f "$fog" >/dev/null || status=1; fi
    if $created_network; then docker network rm "$network" >/dev/null || status=1; fi
    rm -rf -- "$work" || status=1
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

openssl req -x509 -newkey rsa:2048 -nodes -days 2 \
    -subj '/CN=open-appsec CI fixture CA' \
    -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
    -addext 'keyUsage=critical,keyCertSign' \
    -keyout "$work/ca.key" -out "$work/ca.pem" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=fog' \
    -addext 'subjectAltName=DNS:fog' -addext 'extendedKeyUsage=serverAuth' \
    -keyout "$work/fog.key" -out "$work/fog.csr" >/dev/null 2>&1
openssl x509 -req -in "$work/fog.csr" -CA "$work/ca.pem" -CAkey "$work/ca.key" \
    -CAcreateserial -days 1 -copy_extensions copy -out "$work/fog.pem" >/dev/null 2>&1
openssl verify -CAfile "$work/ca.pem" -verify_hostname fog -purpose sslserver "$work/fog.pem"
ca_hash=$(openssl x509 -in "$work/ca.pem" -noout -hash)

# Keep the control and enforcement policies identical apart from the rule reference.
awk '$0 != "    exceptions: [ci-deny]" { print; next } { removed++ } END { exit (removed != 1) }' \
    "$fixture/local_policy.yaml" >"$work/control.yaml"
docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"
docker network create --internal "$network" >/dev/null
created_network=true
[[ $(docker network inspect --format '{{.Internal}}' "$network") == true ]]

fog=$(docker run --detach --init --name "$fog_name" --network "$network" --network-alias fog \
    --ipc private --read-only --cap-drop ALL --security-opt no-new-privileges=true \
    --mount "type=bind,src=$fixture/fog.py,dst=/fixture/fog.py,readonly" \
    --mount "type=bind,src=$work/fog.pem,dst=/fixture/fog.pem,readonly" \
    --mount "type=bind,src=$work/fog.key,dst=/fixture/fog.key,readonly" \
    --entrypoint /usr/bin/python3 "$image" -u /fixture/fog.py)

wait_for_policy() {
    local attempt
    for ((attempt = 1; attempt <= 60; attempt++)); do
        if [[ $(docker inspect --format '{{.State.Running}}' "$waf") != true ]]; then
            printf 'Unified WAF exited before its policy was ready\n' >&2
            return 1
        fi
        if docker exec "$waf" sh -ec '
            test -s /etc/cp/conf/waap/waap.policy
            test -S /dev/shm/check-point/cp-nano-attachment-registration
            test -S /dev/shm/check-point/cp-nano-http-transaction-handler-1
        ' && docker exec "$waf" curl --silent --fail --noproxy '*' --max-time 3 \
                http://127.0.0.1:18080/ci-ready >/dev/null; then
            return 0
        fi
        sleep 2
    done
    printf 'Timed out waiting for the real orchestration, policy, registrator and handler\n' >&2
    return 1
}

run_case() {
    local variant=$1 policy=$2
    printf '\nRunning %s policy in a fresh unified container\n' "$variant"
    waf=$(docker run --detach --init --name "$network-$variant" --network "$network" \
        --ipc private --security-opt no-new-privileges=true --env autoPolicyLoad=true \
        --mount "type=bind,src=$fixture/proxy.conf,dst=/etc/nginx/conf.d/ci.conf,readonly" \
        --mount "type=bind,src=$policy,dst=/ext/appsec/local_policy.yaml,readonly" \
        --mount "type=bind,src=$work/ca.pem,dst=/etc/ssl/certs/$ca_hash.0,readonly" \
        "$image" /cp-nano-agent --standalone --fog https://fog:18082 --no-upgrade)
    [[ $(docker inspect --format '{{.HostConfig.Privileged}} {{.HostConfig.IpcMode}}' "$waf") == 'false private' ]]
    [[ -z $(docker port "$waf") ]]
    wait_for_policy
    docker exec "$waf" curl --silent --show-error --fail --noproxy '*' --capath /etc/ssl/certs \
        --max-time 5 https://fog:18082/ready >/dev/null
    docker exec "$waf" awk '/"Registration status": "Succeeded/{ok=1} END {exit !ok}' \
        /etc/cp/conf/orchestration_status.json
    bash "$fixture/assert-enforcement.sh" "$waf" "$variant"
    docker exec "$waf" sh -ec '
        set -- /dev/shm/__cp_nano_rx_shared_memory_*__
        test -f "$1"
        set -- /dev/shm/__cp_nano_tx_shared_memory_*__
        test -f "$1"
    '
    docker rm -f "$waf" >/dev/null
    waf=''
}

[[ -z $(docker port "$fog") ]]
run_case control "$work/control.yaml"
run_case prevent "$fixture/local_policy.yaml"

# Require two fresh registrations and update checks, not a reused enrollment.
fog_logs=$(docker logs "$fog" 2>&1)
awk '/"POST \/agents HTTP\/1.1" 200 / { regs++ }
     /"POST \/oauth\/token\?grant_type=client_credentials HTTP\/1.1" 200 / { tokens++ }
     /"POST \/api\/v2\/agents\/resources HTTP\/1.1" 200 / { updates++ }
     END { printf "External mock: %d registrations, %d OAuth requests, %d update checks\n", regs, tokens, updates;
           exit !(regs >= 2 && tokens >= 2 && updates >= 2) }' <<<"$fog_logs"
printf 'Credential-free open-appsec enforcement passed with real attachment and IPC\n'

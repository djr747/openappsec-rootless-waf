#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fixture=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
source "$fixture/lib.sh"
reference='ghcr.io/openappsec/agent-unified@sha256:94d669cad15b40b4bef568abb0b00b09823b98276fa9c7154ae60961184a096e'
if [[ -n ${WAF_TEST_IMAGE:-} ]]; then
    export WAF_TEST_KIND=custom
    image=$(docker image inspect --format '{{.Id}}' "$WAF_TEST_IMAGE")
    printf 'Testing custom image ID %s\n' "$image"
else
    export WAF_TEST_KIND=reference
    image=$reference
    printf 'Testing the stock vendor reference image (not the custom image)\n'
fi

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
lapi=''
waf=''
created_network=false

cleanup() {
    local status=$?
    trap - EXIT
    if ((status != 0)); then
        if [[ -n $waf ]]; then
            docker logs --tail 45 "$waf" >&2 || true
            if [[ -d $work ]] && docker cp "$waf:/var/log/nano_agent/." "$work/nano_logs" >/dev/null 2>&1; then
                find "$work/nano_logs" -maxdepth 1 -type f -name 'cp-nano-prometheus.dbg*' -print -exec tail -n 100 {} \; >&2
            fi
            if [[ ${WAF_TEST_KIND:-} == custom ]]; then
                for diagnostic in orchestration-status policy handler-log attachment-config handler-debug orchestration-debug; do
                    printf '\n--- WAF diagnostic: %s ---\n' "$diagnostic" >&2
                    docker exec "$waf" /usr/local/bin/waf-runtime status "$diagnostic" >&2 || true
                done
            fi
        fi
        if [[ -n $fog ]]; then docker logs --tail 25 "$fog" >&2 || true; fi
        if [[ -n $lapi ]]; then docker logs --tail 25 "$lapi" >&2 || true; fi
    fi
    if [[ -n $waf ]]; then docker rm -f "$waf" >/dev/null || status=1; fi
    if [[ -n $lapi ]]; then docker rm -f "$lapi" >/dev/null || status=1; fi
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
    -addext 'subjectAltName=DNS:fog,IP:127.0.0.1' -addext 'extendedKeyUsage=serverAuth' \
    -keyout "$work/fog.key" -out "$work/fog.csr" >/dev/null 2>&1
openssl x509 -req -in "$work/fog.csr" -CA "$work/ca.pem" -CAkey "$work/ca.key" \
    -CAcreateserial -days 1 -copy_extensions copy -out "$work/fog.pem" >/dev/null 2>&1
openssl verify -CAfile "$work/ca.pem" -verify_hostname fog -purpose sslserver "$work/fog.pem"
ca_hash=$(openssl x509 -in "$work/ca.pem" -noout -hash)

python3 -c 'import json, yaml, sys; print(json.dumps(yaml.safe_load(open(sys.argv[1]))))' "$fixture/local_policy.yaml" >"$work/waap.policy"
chmod 0644 "$work/waap.policy"

awk '$0 != "    exceptions: [ci-deny]" { print; next } { removed++ } END { exit (removed != 1) }' \
    "$fixture/local_policy.yaml" >"$work/control.yaml"
chmod 0644 "$work/ca.pem" "$work/control.yaml"

docker image inspect "$reference" >/dev/null 2>&1 || docker pull "$reference"
docker image inspect "$WAF_PROBE_IMAGE" >/dev/null 2>&1 || docker pull "$WAF_PROBE_IMAGE"
docker network create --internal "$network" >/dev/null
created_network=true
[[ $(docker network inspect --format '{{.Internal}}' "$network") == true ]]

fog=$(docker run --detach --init --name "$fog_name" --network "$network" --network-alias fog \
    --ipc private --read-only --cap-drop ALL --security-opt no-new-privileges=true \
    --mount "type=bind,src=$fixture/fog.py,dst=/fixture/fog.py,readonly" \
    --mount "type=bind,src=$work/fog.pem,dst=/fixture/fog.pem,readonly" \
    --mount "type=bind,src=$work/fog.key,dst=/fixture/fog.key,readonly" \
    --mount "type=bind,src=$work/waap.policy,dst=/fixture/waap.policy,readonly" \
    --entrypoint /usr/bin/python3 "$reference" -u /fixture/fog.py)

if [[ $WAF_TEST_KIND == custom ]]; then
    printf '%s\n' 'ci-openappsec-token' >"$work/agent-token"
    chmod 0644 "$work/agent-token"
    cat >"$work/crowdsec-nginx-bouncer.conf" <<'EOF'
ENABLED=true
API_URL=http://crowdsec:8080
API_KEY=ci-crowdsec-key
USE_TLS_AUTH=false
CACHE_EXPIRATION=1
BOUNCING_ON_TYPE=all
FALLBACK_REMEDIATION=ban
REQUEST_TIMEOUT=3000
UPDATE_FREQUENCY=10
ENABLE_INTERNAL=false
MODE=live
RET_CODE=403
SSL_VERIFY=true
EOF
    chmod 0644 "$work/crowdsec-nginx-bouncer.conf"
    lapi=$(docker run --detach --init --name "$network-lapi" --network "$network" --network-alias crowdsec --read-only --cap-drop ALL --security-opt no-new-privileges=true --mount "type=bind,src=$fixture/../crowdsec/http_fixture.py,dst=/fixture.py,readonly" --entrypoint /usr/bin/python3 "$WAF_PROBE_IMAGE" -u /fixture.py lapi)
fi

inspection_ready() {
    if [[ $WAF_TEST_KIND == custom ]]; then
        waf_status "$waf" registration 2>/dev/null
    else
        docker exec "$waf" /usr/bin/test -s /etc/cp/conf/waap/waap.policy &&
            docker exec "$waf" /usr/bin/test -S /dev/shm/check-point/cp-nano-attachment-registration &&
            docker exec "$waf" /usr/bin/test -S /dev/shm/check-point/cp-nano-http-transaction-handler-1
    fi
}

wait_for_policy() {
    local attempt
    for ((attempt = 1; attempt <= 60; attempt++)); do
        if [[ $(docker inspect --format '{{.State.Running}}' "$waf") != true ]]; then
            printf 'Unified WAF exited before its policy was ready\n' >&2
            return 1
        fi
        if inspection_ready && waf_http "$waf" --silent --fail --max-time 3 \
                http://127.0.0.1:18080/ci-ready >/dev/null; then
            if [[ $WAF_TEST_KIND != custom ]]; then
                return 0
            fi
            if waf_status "$waf" policy-loaded; then
                return 0
            fi
        fi
        sleep 2
    done
    printf 'Timed out waiting for the real orchestration, policy, registrator and handler\n' >&2
    return 1
}

run_case() {
    local variant=$1 policy=$2
    local -a runtime=(--init --env autoPolicyLoad=true)
    local -a extra_mounts=()
    local -a args=(/cp-nano-agent --standalone --fog https://fog:18082 --no-upgrade)
    if [[ $WAF_TEST_KIND == custom ]]; then
        runtime=(--read-only --cap-drop ALL --env autoPolicyLoad=true --env FOG_ADDRESS=https://127.0.0.1:18082
            --tmpfs /tmp:uid=65532,gid=65532,mode=0750,nosuid,nodev,noexec
            --tmpfs /etc/cp/conf:uid=65532,gid=65532,mode=0750,nosuid,nodev,noexec
            --tmpfs /etc/cp/conf/waap:uid=65532,gid=65532,mode=0750,nosuid,nodev,noexec
            --tmpfs /etc/cp/data:uid=65532,gid=65532,mode=0750,nosuid,nodev,noexec
            --tmpfs /var/log/nano_agent:uid=65532,gid=65532,mode=0750,nosuid,nodev,noexec)
        args=()
        extra_mounts=(
            --mount "type=bind,src=$work/agent-token,dst=/run/secrets/openappsec_agent_token,readonly"
            --mount "type=bind,src=$work/crowdsec-nginx-bouncer.conf,dst=/etc/crowdsec/bouncers/crowdsec-nginx-bouncer.conf,readonly"
        )
    fi
    printf '\nRunning %s policy against the %s image\n' "$variant" "$WAF_TEST_KIND"
    if [[ $WAF_TEST_KIND == custom ]]; then
        waf_network=("container:$fog")
    else
        waf_network=("$network")
    fi
    waf=$(docker run --detach --name "$network-$variant" --network "${waf_network[@]}" \
        --ipc private --security-opt no-new-privileges=true "${runtime[@]}" \
        --mount "type=bind,src=$fixture/proxy.conf,dst=/etc/nginx/conf.d/ci.conf,readonly" \
        --mount "type=bind,src=$policy,dst=/ext/appsec/local_policy.yaml,readonly" \
        --mount "type=bind,src=$work/ca.pem,dst=/etc/ssl/certs/$ca_hash.0,readonly" \
        "${extra_mounts[@]}" \
        "$image" "${args[@]}")
    [[ $(docker inspect --format '{{.HostConfig.Privileged}} {{.HostConfig.IpcMode}}' "$waf") == 'false private' ]]
    [[ -z $(docker port "$waf") ]]
    wait_for_policy
    if [[ $WAF_TEST_KIND == custom ]]; then
        [[ $(docker inspect --format '{{.Image}} {{.HostConfig.ReadonlyRootfs}} {{json .HostConfig.CapDrop}} {{json .HostConfig.SecurityOpt}}' "$waf") == \
            "$image true [\"ALL\"] [\"no-new-privileges=true\"]" ]]
        docker top "$waf" -eo uid,gid,pid,comm | awk 'NR > 1 { if ($1 != 65532 || $2 != 65532) exit 1; n++ } END { if (n < 8) exit 1 }'
        docker export "$waf" | tar -tf - | awk '/^(bin|usr\/bin)\/(sh|bash|ash|dash|zsh|ksh|busybox|mksh|fish)$/ { print "Unexpected shell in runtime: " $0; bad=1 } END { exit bad }'
        waf_status "$waf" registration
    else
        docker exec "$waf" curl --silent --show-error --fail --noproxy '*' --capath /etc/ssl/certs \
            --max-time 5 https://fog:18082/ready >/dev/null
        docker exec "$waf" awk '/"Registration status": "Succeeded/{ok=1} END {exit !ok}' \
            /etc/cp/conf/orchestration_status.json
    fi
    bash "$fixture/assert-enforcement.sh" "$waf" "$variant"
    if [[ $WAF_TEST_KIND == custom ]]; then
        bash "$fixture/assert-metrics.sh" "$waf" "$network" fog "$variant"
        waf_status "$waf" ipc
    else
        test -n "$(docker exec "$waf" /bin/busybox find /dev/shm -maxdepth 1 -type f -name '__cp_nano_rx_shared_memory_*__' -print -quit)" &&
            test -n "$(docker exec "$waf" /bin/busybox find /dev/shm -maxdepth 1 -type f -name '__cp_nano_tx_shared_memory_*__' -print -quit)"
    fi
    docker rm -f "$waf" >/dev/null
    waf=''
}

[[ -z $(docker port "$fog") ]]
run_case control "$work/control.yaml"
run_case prevent "$fixture/local_policy.yaml"

fog_logs=$(docker logs "$fog" 2>&1)
awk '/"POST \/agents HTTP\/1.1" 200 / { regs++ }
     /"POST \/oauth\/token\?grant_type=client_credentials HTTP\/1.1" 200 / { tokens++ }
     /"POST \/api\/v2\/agents\/resources HTTP\/1.1" 200 / { updates++ }
     END { printf "External mock: %d registrations, %d OAuth requests, %d update checks\n", regs, tokens, updates;
           exit !(regs >= 2 && tokens >= 2 && updates >= 2) }' <<<"$fog_logs"
printf 'Credential-free open-appsec enforcement passed with real attachment and IPC\n'

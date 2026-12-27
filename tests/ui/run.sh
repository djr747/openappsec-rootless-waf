#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

image=${STATUS_UI_TEST_IMAGE:-openappsec-rootless-waf-status:ci}
export WAF_PROBE_IMAGE=${WAF_PROBE_IMAGE:-ghcr.io/openappsec/agent-unified@sha256:94d669cad15b40b4bef568abb0b00b09823b98276fa9c7154ae60961184a096e}
fixture=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
upstream_script="$fixture/../../docker/status-ui/test-upstream.py"
network="waf-status-test-$$"
metrics="waf-status-metrics-$$"
ui="waf-status-ui-$$"
created_network=false

cleanup() {
    local status=$?
    trap - EXIT
    docker rm -f "$ui" "$metrics" >/dev/null 2>&1 || status=1
    if $created_network; then docker network rm "$network" >/dev/null || status=1; fi
    exit "$status"
}
trap cleanup EXIT

if [[ $(docker info --format '{{json .SecurityOptions}}') != *'"name=rootless"'* ]]; then
    printf 'Status UI test requires a rootless Docker daemon\n' >&2
    exit 1
fi

docker network create --internal "$network" >/dev/null
created_network=true
metrics=$(docker run --detach --name "$metrics" --network "$network" --ipc private \
    --read-only --cap-drop ALL --security-opt no-new-privileges=true \
    --mount "type=bind,src=$upstream_script,dst=/fixture.py,readonly" \
    --entrypoint /usr/bin/python3 "$WAF_PROBE_IMAGE" -u /fixture.py)
ui=$(docker run --detach --name "$ui" --network "container:$metrics" --ipc private \
    --read-only --cap-drop ALL --security-opt no-new-privileges=true \
    --env WAF_METRICS_URL=http://127.0.0.1:9465/metrics "$image")

body=''
for ((attempt = 1; attempt <= 15; attempt++)); do
    if body=$(docker exec "$metrics" /usr/bin/curl --silent --show-error --fail --max-time 3 \
            http://127.0.0.1:8081/api/status); then
        break
    fi
    sleep 1
done
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["inspectionReady"] is True; assert d["components"]["nginx"] and d["components"]["handler"]; assert d["dropCounter"] == 2; print("Status API returned ready state and native deny counter")' "$body"
docker exec "$metrics" /usr/bin/curl --silent --show-error --fail --max-time 3 http://127.0.0.1:8081/ |
    python3 -c 'import sys; s=sys.stdin.read(); assert "WAF status" in s and "Read-only" in s; print("Read-only dashboard served")'
[[ $(docker inspect --format '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{json .HostConfig.CapDrop}} {{.HostConfig.IpcMode}}' "$ui") == '65532:65532 true ["ALL"] private' ]]
docker export "$ui" | tar -tf - | awk '/^(bin|usr\/bin)\/(sh|bash|ash|dash|zsh|ksh|busybox|mksh|fish)$/ { print "Unexpected shell in UI runtime: " $0; bad=1 } END { exit bad }'
printf 'Status UI runtime is non-root, read-only, shell-free and private-IPC\n'

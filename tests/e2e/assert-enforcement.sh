#!/usr/bin/env bash
set -Eeuo pipefail

container=${1:?Pass the disposable unified open-appsec container ID}
variant=${2:?Pass control or prevent}
case "$variant" in
    control|prevent) ;;
    *) printf 'Unknown policy variant: %s\n' "$variant" >&2; exit 2 ;;
esac

probe() {
    docker exec "$container" curl --silent --show-error --max-time 5 \
        --noproxy '*' --header 'Host: ci.openappsec.test' \
        --header "X-CI-Probe: $3" --write-out $'\nHTTP:%{http_code}\n' \
        "http://127.0.0.1:$1$2"
}

expect() {
    local name=$1 wanted=$2 observed=$3
    if [[ $observed != "$wanted" ]]; then
        printf '%s: expected %q, got %q\n' "$name" "$wanted" "$observed" >&2
        return 1
    fi
    printf '%s: passed\n' "$name"
}

backend=$'origin-canary\nHTTP:200'
expect 'Direct origin serves the denied canary' "$backend" "$(probe 18081 /ci-denied-path direct-origin)"
expect 'Proxied allowed canary reaches the origin' "$backend" "$(probe 18080 /ci-allowed-path through-allowed)"
target=$(probe 18080 /ci-denied-path through-target)
origin_log=$(docker exec "$container" awk '$1 ~ /^(direct-origin|through-allowed|through-target)$/ {print}' \
    /var/log/nginx/ci-origin.log)
grep -Fxq 'direct-origin /ci-denied-path 200' <<<"$origin_log"
grep -Fxq 'through-allowed /ci-allowed-path 200' <<<"$origin_log"

if [[ $variant == control ]]; then
    expect 'Proxy allows the same canary without the exception' "$backend" "$target"
    grep -Fxq 'through-target /ci-denied-path 200' <<<"$origin_log"
    exit 0
fi

expect 'open-appsec denies the canary through the proxy' 'HTTP:403' "${target##*$'\n'}"
if grep -q '^through-target ' <<<"$origin_log"; then
    printf 'The WAF denied the response but the blocked request reached the origin\n' >&2
    exit 1
fi

# Read the handler's own log, not the asynchronously forwarded container stdout.
for ((attempt = 1; attempt <= 15; attempt++)); do
    if docker exec "$container" sh -c '
        awk "/ci-denied-path/" /var/log/nano_agent/cp-nano-http-transaction-handler.log*
    ' | jq -R -e '
        fromjson? | select(
            .eventName == "Web Request" and
            .eventSource.serviceName == "HTTP Transaction Handler" and
            .eventSource.agentId == "ci-agent" and
            (.eventSource.exceptionIdList | length > 0) and
            .eventData.securityAction == "Prevent" and
            .eventData.httpUriPath == "/ci-denied-path"
        )' >/dev/null; then
        printf 'Real transaction handler logged Prevent for /ci-denied-path; origin did not receive it\n'
        exit 0
    fi
    sleep 1
done
printf 'No matching Prevent event from the transaction handler\n' >&2
exit 1

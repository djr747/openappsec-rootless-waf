#!/usr/bin/env bash
set -Eeuo pipefail

container=${1:?Pass the disposable WAF container}
network=${2:?Pass the isolated fixture network}
name=${3:?Pass the WAF container DNS name}
variant=${4:?Pass control or prevent}
fixture=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=lib.sh
source "$fixture/lib.sh"

if [[ $variant != control && $variant != prevent ]]; then
    printf 'Invalid test variant\n' >&2
    exit 2
fi

network_http() {
    docker run --rm --network "$network" --ipc private --cap-drop ALL --read-only \
        --security-opt no-new-privileges=true --entrypoint /usr/bin/curl "$WAF_PROBE_IMAGE" \
        --noproxy '*' -sS -o /dev/null --max-time 3 "$@"
}
public_code=$(network_http -w '%{http_code}' -H 'Host: ci.openappsec.test' "http://$name:18080/metrics")
[[ $public_code == 404 ]]

# A successful TCP/HTTP connection from the proxy network would expose a port.
for port in 7465 9465 12000; do
    path=metrics
    if [[ $port == 12000 ]]; then path=service-metrics; fi
    if network_http "http://$name:$port/$path" 2>/dev/null; then
        printf 'Unfiltered or management metrics URL reachable from the proxy network (port %s)\n' "$port" >&2
        exit 1
    fi
done

for ((attempt = 1; attempt <= 15; attempt++)); do
    body=$(waf_http "$container" --silent --show-error --max-time 5 \
        --write-out $'\nHTTP:%{http_code}\n' http://127.0.0.1:9465/metrics)
    if grep -Fxq 'waf_inspection_prerequisites_ready 1' <<<"$body" && awk -v variant="$variant" '
        $1 == "traffic_inspection_verdict_drop_counter" { drops=$2; found=1 }
        $1 !~ /^(#|waf_process_running|waf_inspection_prerequisites_ready|traffic_inspection_verdict_drop_counter)/ && index($1, "{") { labels=1 }
        END { exit !(found && (variant=="prevent" ? drops>0 : drops==0) && !labels) }' <<<"$body"; then
        printf 'Private metrics expose the attachment DROP counter for %s\n' "$variant"
        exit 0
    fi
    sleep 1
done
printf 'Private metrics did not report the expected attachment DROP counter for %s; response follows:\n%s\n' "$variant" "$body" >&2
printf 'Native exporter verdict and inspection metrics: ' >&2
waf_http "$container" --silent --show-error --max-time 5 http://127.0.0.1:7465/metrics |
    awk '$1 ~ /(traffic_inspection|drop_verdict_counter|successful_Inspection|fail_open_Inspection)/ {print; found=1} END {if (!found) print "NOT_FOUND"}' >&2 || true
exit 1

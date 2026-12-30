# Helpers for black-box tests. The curl client is not part of the WAF image.
WAF_PROBE_IMAGE=${WAF_PROBE_IMAGE:-ghcr.io/openappsec/agent-unified@sha256:94d669cad15b40b4bef568abb0b00b09823b98276fa9c7154ae60961184a096e}

waf_http() {
    local container=$1
    shift
    docker run --rm --network "container:$container" --ipc private --cap-drop ALL \
        --read-only --security-opt no-new-privileges=true \
        --entrypoint /usr/bin/curl "$WAF_PROBE_IMAGE" --noproxy '*' "$@"
}

waf_status() {
    docker exec "$1" /usr/local/bin/waf-runtime status "$2"
}

waf_origin_log() {
    if [[ ${WAF_TEST_KIND:-reference} == custom ]]; then
        waf_status "$1" origin-log
    else
        docker exec "$1" cat /tmp/ci-origin.log
    fi
}

waf_handler_logs() {
    if [[ ${WAF_TEST_KIND:-reference} == custom ]]; then
        waf_status "$1" handler-log
    else
        docker exec "$1" /bin/busybox find /var/log/nano_agent -maxdepth 1 -type f \
            -name 'cp-nano-http-transaction-handler.log*' -exec /bin/busybox cat {} +
    fi
}

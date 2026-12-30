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
        docker cp "$1:/var/log/nano_agent/." - | python3 -c '
import sys
import tarfile

with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
    for member in archive:
        if not member.isfile() or not member.name.rsplit("/", 1)[-1].startswith("cp-nano-http-transaction-handler.log"):
            continue
        stream = archive.extractfile(member)
        if stream is None:
            continue
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            sys.stdout.buffer.write(chunk)
'
    fi
}

waf_ipc_shared_memory() {
    docker cp "$1:/dev/shm/." - | python3 -c '
import sys
import tarfile

prefixes = ("__cp_nano_rx_shared_memory_", "__cp_nano_tx_shared_memory_")
names = set()
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
    for member in archive:
        if member.isfile():
            names.add(member.name.rsplit("/", 1)[-1])
missing = [
    prefix for prefix in prefixes
    if not any(name.startswith(prefix) and name.endswith("__") for name in names)
]
if missing:
    raise SystemExit("Missing IPC shared-memory files: " + ", ".join(missing))
'
}

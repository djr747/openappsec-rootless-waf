#!/usr/bin/env bash
set -Eeuo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
image_config="$repo_root/config/image-build.env"

if [[ $# -ne 2 || $1 != arm64 ]]; then
    printf 'Usage: %s arm64 <output-directory>\n' "${0##*/}" >&2
    exit 2
fi
output=$2
[[ -r "$image_config" ]] || {
    printf 'Missing image input file: %s\n' "$image_config" >&2
    exit 1
}
set -a
# shellcheck source=/dev/null
. "$image_config"
set +a
for name in OPENAPPSEC_SOURCE_AMD64 OPENAPPSEC_SOURCE_ARM64 OPENAPPSEC_SOURCE_REPOSITORY DHI_BUILD GO_BUILD DHI_RUNTIME; do
    [[ -n ${!name:-} ]] || {
        printf '%s is required in config/image-build.env\n' "$name" >&2
        exit 1
    }
done

mkdir -p "$output"
build=(
    docker buildx build --pull
    --platform linux/arm64
    --target openappsec-binaries
    --output "type=local,dest=$output"
    --provenance=false
    --build-arg "OPENAPPSEC_SOURCE_AMD64=$OPENAPPSEC_SOURCE_AMD64"
    --build-arg "OPENAPPSEC_SOURCE_ARM64=$OPENAPPSEC_SOURCE_ARM64"
    --build-arg "OPENAPPSEC_SOURCE_REPOSITORY=$OPENAPPSEC_SOURCE_REPOSITORY"
    --build-arg "DHI_BUILD=$DHI_BUILD"
    --build-arg "GO_BUILD=$GO_BUILD"
    --build-arg "DHI_RUNTIME=$DHI_RUNTIME"
)
if [[ -n ${DOCKER_CACHE_FROM:-} ]]; then
    read -r -a cache_from <<< "$DOCKER_CACHE_FROM"
    for cache_entry in "${cache_from[@]}"; do
        build+=(--cache-from "$cache_entry")
    done
fi
if [[ -n ${DOCKER_CACHE_TO:-} ]]; then
    read -r -a cache_to <<< "$DOCKER_CACHE_TO"
    for cache_entry in "${cache_to[@]}"; do
        build+=(--cache-to "$cache_entry")
    done
fi
"${build[@]}" --file "$repo_root/docker/waf/Dockerfile" "$repo_root"

installers="$output/output/nano-service-installers"
[[ -d $installers ]] || {
    printf 'OpenAppSec ARM64 exporter did not produce %s\n' "$installers" >&2
    exit 1
}
for name in \
    install-cp-nano-agent.sh \
    install-cp-nano-attachment-registration-manager.sh \
    install-cp-nano-agent-cache.sh \
    install-cp-nano-service-http-transaction-handler.sh \
    install-cp-nano-service-prometheus.sh; do
    [[ -f $installers/$name ]] || {
        printf 'OpenAppSec ARM64 exporter is missing %s\n' "$name" >&2
        exit 1
    }
done
[[ -x $installers/bin/yq ]] || {
    printf 'OpenAppSec ARM64 exporter is missing executable bin/yq\n' >&2
    exit 1
}
printf 'Verified ARM64 OpenAppSec binary payload in %s\n' "$installers"

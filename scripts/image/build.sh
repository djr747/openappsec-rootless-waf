#!/usr/bin/env bash
set -Eeuo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
image_config="$repo_root/config/image-build.env"

usage() {
    printf 'Usage: %s <waf|status-ui> [image:tag]\n' "${0##*/}" >&2
    exit 2
}

[[ $# -ge 1 && $# -le 2 ]] || usage
target=$1
case "$target" in
    waf) image=${2:-openappsec-rootless-waf:local} ;;
    status-ui) image=${2:-openappsec-rootless-waf-status:local} ;;
    *) usage ;;
esac

[[ -r "$image_config" ]] || {
    printf 'Missing image input file: %s\n' "$image_config" >&2
    exit 1
}
# The file contains only reviewed KEY=value assignments; it is not a secret file.
set -a
# shellcheck source=/dev/null
. "$image_config"
set +a

: "${GO_BUILD:?GO_BUILD is required in config/image-build.env}"
args=(--build-arg "GO_BUILD=$GO_BUILD")
if [[ $target == waf ]]; then
    : "${OPENAPPSEC_SOURCE:?OPENAPPSEC_SOURCE is required in config/image-build.env}"
    : "${DHI_BUILD:?DHI_BUILD is required in config/image-build.env}"
    : "${DHI_RUNTIME:?DHI_RUNTIME is required in config/image-build.env}"
    args+=(
        --build-arg "OPENAPPSEC_SOURCE=$OPENAPPSEC_SOURCE"
        --build-arg "DHI_BUILD=$DHI_BUILD"
        --build-arg "DHI_RUNTIME=$DHI_RUNTIME"
        --build-arg "CROWDSEC_BOUNCER_VERSION=$CROWDSEC_BOUNCER_VERSION"
        --build-arg "CROWDSEC_LUA_VERSION=$CROWDSEC_LUA_VERSION" \
        --build-arg "LUA_RESTY_CORE_VERSION=$LUA_RESTY_CORE_VERSION" \
        --build-arg "LUA_RESTY_LRUCACHE_VERSION=$LUA_RESTY_LRUCACHE_VERSION" \
        --build-arg "NGX_LUA_MODULE_VERSION=$NGX_LUA_MODULE_VERSION" \
        --build-arg "NGX_DEVEL_KIT_VERSION=$NGX_DEVEL_KIT_VERSION"
    )
fi

docker build --pull --file "$repo_root/docker/$target/Dockerfile" \
    --tag "$image" "${args[@]}" "$repo_root"

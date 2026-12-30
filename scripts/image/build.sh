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
    for name in OPENAPPSEC_SOURCE_AMD64 OPENAPPSEC_SOURCE_ARM64 OPENAPPSEC_SOURCE_REPOSITORY DHI_BUILD DHI_RUNTIME \
        CROWDSEC_BOUNCER_VERSION CROWDSEC_LUA_VERSION \
        CROWDSEC_BOUNCER_SHA256 CROWDSEC_LUA_SHA256 \
        LUA_RESTY_CORE_VERSION LUA_RESTY_LRUCACHE_VERSION \
        LUA_RESTY_CORE_SHA256 LUA_RESTY_LRUCACHE_SHA256 \
        NGX_LUA_MODULE_VERSION NGX_DEVEL_KIT_VERSION \
        NGX_LUA_MODULE_SHA256 NGX_DEVEL_KIT_SHA256 \
        NGINX_VERSION NGINX_CHECKSUM ATTACHMENT_REVISION \
        LEGO_VERSION LEGO_AMD64_SHA256 LEGO_ARM64_SHA256; do
        [[ -n ${!name:-} ]] || {
            printf '%s is required in config/image-build.env\n' "$name" >&2
            exit 1
        }
    done
    args+=(
        --build-arg "OPENAPPSEC_SOURCE_AMD64=$OPENAPPSEC_SOURCE_AMD64"
        --build-arg "OPENAPPSEC_SOURCE_ARM64=$OPENAPPSEC_SOURCE_ARM64"
        --build-arg "OPENAPPSEC_SOURCE_REPOSITORY=$OPENAPPSEC_SOURCE_REPOSITORY"
        --build-arg "DHI_BUILD=$DHI_BUILD"
        --build-arg "DHI_RUNTIME=$DHI_RUNTIME"
        --build-arg "CROWDSEC_BOUNCER_VERSION=$CROWDSEC_BOUNCER_VERSION"
        --build-arg "CROWDSEC_LUA_VERSION=$CROWDSEC_LUA_VERSION"
        --build-arg "CROWDSEC_BOUNCER_SHA256=$CROWDSEC_BOUNCER_SHA256"
        --build-arg "CROWDSEC_LUA_SHA256=$CROWDSEC_LUA_SHA256"
        --build-arg "LUA_RESTY_CORE_VERSION=$LUA_RESTY_CORE_VERSION"
        --build-arg "LUA_RESTY_LRUCACHE_VERSION=$LUA_RESTY_LRUCACHE_VERSION"
        --build-arg "LUA_RESTY_CORE_SHA256=$LUA_RESTY_CORE_SHA256"
        --build-arg "LUA_RESTY_LRUCACHE_SHA256=$LUA_RESTY_LRUCACHE_SHA256"
        --build-arg "NGX_LUA_MODULE_VERSION=$NGX_LUA_MODULE_VERSION"
        --build-arg "NGX_DEVEL_KIT_VERSION=$NGX_DEVEL_KIT_VERSION"
        --build-arg "NGX_LUA_MODULE_SHA256=$NGX_LUA_MODULE_SHA256"
        --build-arg "NGX_DEVEL_KIT_SHA256=$NGX_DEVEL_KIT_SHA256"
        --build-arg "NGINX_VERSION=$NGINX_VERSION"
        --build-arg "NGINX_CHECKSUM=$NGINX_CHECKSUM"
        --build-arg "ATTACHMENT_REVISION=$ATTACHMENT_REVISION" \
        --build-arg "LEGO_VERSION=$LEGO_VERSION" \
        --build-arg "LEGO_AMD64_SHA256=$LEGO_AMD64_SHA256" \
        --build-arg "LEGO_ARM64_SHA256=$LEGO_ARM64_SHA256"
    )
fi

attachment_context=()
openappsec_context=()
cleanup_context=''
if [[ $target == waf && -n ${OPENAPPSEC_ARM64_BINARIES_DIR:-} ]]; then
    if [[ ${DOCKER_BUILDX:-0} != 1 || ${DOCKER_PLATFORMS:-} != linux/arm64 ]]; then
        printf 'OPENAPPSEC_ARM64_BINARIES_DIR requires a single-platform ARM64 Buildx build\n' >&2
        exit 2
    fi
    binary_root=$OPENAPPSEC_ARM64_BINARIES_DIR
    installers="$binary_root/output/nano-service-installers"
    [[ -d $installers ]] || {
        printf 'OpenAppSec ARM64 binary directory is missing %s\n' "$installers" >&2
        exit 1
    }
    for name in \
        install-cp-nano-agent.sh \
        install-cp-nano-attachment-registration-manager.sh \
        install-cp-nano-agent-cache.sh \
        install-cp-nano-service-http-transaction-handler.sh \
        install-cp-nano-service-prometheus.sh; do
        [[ -f $installers/$name ]] || {
            printf 'OpenAppSec ARM64 binary payload is missing %s\n' "$name" >&2
            exit 1
        }
    done
    [[ -x $installers/bin/yq ]] || {
        printf 'OpenAppSec ARM64 binary payload is missing executable bin/yq\n' >&2
        exit 1
    }
    openappsec_context=(--build-context "openappsec-arm64-source=$binary_root")
fi
if [[ $target == waf ]]; then
    scratch_root=${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/tmp}
    mkdir -p "$scratch_root"
    cleanup_context=$(mktemp -d "$scratch_root/waf-build-context.XXXXXXXX")
    trap 'rm -rf -- "$cleanup_context"' EXIT
    mkdir -p "$cleanup_context/attachment"
    source_repo="$cleanup_context/attachment-repo"
    printf 'Checking out open-appsec attachment revision %s\n' "$ATTACHMENT_REVISION"
    git clone --quiet --filter=blob:none --no-checkout \
        https://github.com/openappsec/attachment.git "$source_repo"
    git -C "$source_repo" switch --quiet --detach "$ATTACHMENT_REVISION"
    git -C "$source_repo" archive "$ATTACHMENT_REVISION" | tar -x -C "$cleanup_context/attachment"
    if [[ -z "$(find "$cleanup_context/attachment" -mindepth 1 -print -quit)" ]]; then
        printf 'Attachment source archive is empty\n' >&2
        exit 1
    fi
    rm -rf -- "$source_repo"
    attachment_context=(--build-context "attachment-source=$cleanup_context/attachment")
fi

# Buildx is opt-in for release publishing and CI artifacts. The default path
# remains the existing single-image docker build used by local development.
build=(docker build --pull)
if [[ ${DOCKER_BUILDX:-0} != 1 ]]; then
    for name in DOCKER_METADATA_FILE DOCKER_CACHE_FROM DOCKER_CACHE_TO DOCKER_OUTPUT_FILE DOCKER_PROVENANCE; do
        if [[ -n ${!name:-} ]]; then
            printf '%s requires DOCKER_BUILDX=1\n' "$name" >&2
            exit 2
        fi
    done
fi
if [[ ${DOCKER_BUILDX:-0} == 1 ]]; then
    [[ -n ${DOCKER_PLATFORMS:-} ]] || {
        printf 'DOCKER_PLATFORMS is required when DOCKER_BUILDX=1\n' >&2
        exit 2
    }
    case ${DOCKER_PUSH:-0} in
        0|1) ;;
        *) printf 'DOCKER_PUSH must be 0 or 1\n' >&2; exit 2 ;;
    esac
    if [[ -n ${DOCKER_OUTPUT_FILE:-} ]]; then
        if [[ ${DOCKER_PUSH:-0} == 1 ]]; then
            printf 'DOCKER_OUTPUT_FILE cannot be combined with DOCKER_PUSH=1\n' >&2
            exit 2
        fi
        if [[ "$DOCKER_PLATFORMS" == *,* ]]; then
            printf 'DOCKER_OUTPUT_FILE requires a single-platform build\n' >&2
            exit 2
        fi
    elif [[ ${DOCKER_PUSH:-0} == 0 && "$DOCKER_PLATFORMS" == *,* ]]; then
        printf 'DOCKER_PUSH=0 cannot be used with multi-platform builds (--load does not support manifest lists)\n' >&2
        exit 2
    fi
    provenance=${DOCKER_PROVENANCE:-}
    if [[ -z $provenance ]]; then
        if [[ ${DOCKER_PUSH:-0} == 1 ]]; then
            provenance=true
        else
            provenance=false
        fi
    fi
    case $provenance in
        true|false) ;;
        *) printf 'DOCKER_PROVENANCE must be true or false\n' >&2; exit 2 ;;
    esac
    if [[ -n ${DOCKER_OUTPUT_FILE:-} && $provenance != false ]]; then
        printf 'DOCKER_OUTPUT_FILE requires DOCKER_PROVENANCE=false\n' >&2
        exit 2
    fi
    build=(docker buildx build --pull --platform "$DOCKER_PLATFORMS")
    if [[ -n ${DOCKER_OUTPUT_FILE:-} ]]; then
        build+=(--output "type=docker,dest=$DOCKER_OUTPUT_FILE")
    elif [[ ${DOCKER_PUSH:-0} == 1 ]]; then
        build+=(--push)
    else
        build+=(--load)
    fi
    build+=(--provenance="$provenance")
    # Cache entries are whitespace-delimited, single-line, and must not contain spaces.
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
    if [[ -n ${DOCKER_METADATA_FILE:-} ]]; then
        build+=(--metadata-file "$DOCKER_METADATA_FILE")
    fi
fi

tags=()
if [[ -n ${DOCKER_TAGS:-} ]]; then
    read -r -a tags <<< "$DOCKER_TAGS"
else
    tags=("$image")
fi
for tag in "${tags[@]}"; do
    [[ -n $tag ]] || { printf 'Image tags must not be empty\n' >&2; exit 2; }
    build+=(--tag "$tag")
done

"${build[@]}" --file "$repo_root/docker/$target/Dockerfile" \
    "${args[@]}" "${attachment_context[@]}" "${openappsec_context[@]}" "$repo_root"

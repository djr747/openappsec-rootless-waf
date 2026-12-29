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
    for name in OPENAPPSEC_SOURCE DHI_BUILD DHI_RUNTIME \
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
        --build-arg "OPENAPPSEC_SOURCE=$OPENAPPSEC_SOURCE"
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
cleanup_context=''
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

# Buildx is opt-in for release publishing. The default path remains the
# existing single-image docker build used by local development and CI.
build=(docker build --pull)
if [[ ${DOCKER_BUILDX:-0} == 1 ]]; then
    [[ -n ${DOCKER_PLATFORMS:-} ]] || {
        printf 'DOCKER_PLATFORMS is required when DOCKER_BUILDX=1\n' >&2
        exit 2
    }
    case ${DOCKER_PUSH:-0} in
        0|1) ;;
        *) printf 'DOCKER_PUSH must be 0 or 1\n' >&2; exit 2 ;;
    esac
    if [[ ${DOCKER_PUSH:-0} == 0 && "$DOCKER_PLATFORMS" == *,* ]]; then
        printf 'DOCKER_PUSH=0 cannot be used with multi-platform builds (--load does not support manifest lists)\n' >&2
        exit 2
    fi
    build=(docker buildx build --pull --platform "$DOCKER_PLATFORMS")
    if [[ ${DOCKER_PUSH:-0} == 1 ]]; then
        build+=(--push --provenance=true)
    else
        build+=(--load)
    fi
    if [[ -n ${DOCKER_METADATA_FILE:-} ]]; then
        build+=(--metadata-file "$DOCKER_METADATA_FILE")
    fi
elif [[ -n ${DOCKER_METADATA_FILE:-} ]]; then
    printf 'DOCKER_METADATA_FILE requires DOCKER_BUILDX=1\n' >&2
    exit 2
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
    "${args[@]}" "${attachment_context[@]}" "$repo_root"

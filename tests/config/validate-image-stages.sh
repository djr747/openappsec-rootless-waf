#!/usr/bin/env bash
set -Eeuo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
dockerfile="$repo/docker/waf/Dockerfile"

runtime='dhi.io/alpine-base:3.24'
inputs="$repo/config/image-build.env"
grep -Fqx 'ARG DHI_RUNTIME' "$dockerfile"
grep -Fqx 'FROM ${DHI_RUNTIME} AS runtime' "$dockerfile"
grep -Fq 'ARG NGX_LUA_MODULE_VERSION' "$dockerfile"
grep -Fq 'ARG NGX_DEVEL_KIT_VERSION' "$dockerfile"
grep -Fq -- '--add-module=/build/ngx_devel_kit --add-module=/build/lua-nginx-module' "$repo/scripts/image/build-nginx.sh"
grep -Fq 'lua5.1-cjson' "$dockerfile"
grep -Fq 'crowdsec_nginx.conf' "$repo/scripts/image/install-crowdsec.sh"
grep -Fq 'lua-resty-core/lib/resty/.' "$repo/scripts/image/install-crowdsec.sh"
grep -Fq 'lua-resty-lrucache/lib/resty/.' "$repo/scripts/image/install-crowdsec.sh"
grep -Fq 'LUA_RESTY_CORE_VERSION=v0.1.32' "$inputs"
grep -Fq 'LUA_RESTY_LRUCACHE_VERSION=v0.15' "$inputs"
grep -Fq 'NGX_LUA_MODULE_VERSION=v0.10.29' "$inputs"
grep -Fq 'NGX_DEVEL_KIT_VERSION=v0.3.4' "$inputs"
grep -Fqx 'CROWDSEC_BOUNCER_SHA256=886a3a343abb0838470ce6ec1f4a4e2053c4082ef3f238faf5debf99cf100523' "$inputs"
grep -Fqx 'CROWDSEC_LUA_SHA256=8d15e80886f08624d8435f82ffe7dca1309eb6104d146ae947619dc8c320d11d' "$inputs"
grep -Fqx 'LUA_RESTY_CORE_SHA256=da0d3f052ac2d0d181cd560e5bbf04a571636be41882a84af9e557cbe88a5104' "$inputs"
grep -Fqx 'LUA_RESTY_LRUCACHE_SHA256=8cf1a22e0d5b8f35cb0b2e14c58fcb3aa505a8fb6e956817f0cdb1f06593f072' "$inputs"
grep -Fqx 'NGX_LUA_MODULE_SHA256=ca2c2122b909529bf9d1a89e9a5763835a2bd2629def8cb279c550f638f0a78f' "$inputs"
grep -Fqx 'NGX_DEVEL_KIT_SHA256=14a28063294f645d457b1eb10e3c23bbba44398f1c5f021421b58b6f8ab31662' "$inputs"
for name in CROWDSEC_BOUNCER_SHA256 CROWDSEC_LUA_SHA256 LUA_RESTY_CORE_SHA256 LUA_RESTY_LRUCACHE_SHA256 NGX_LUA_MODULE_SHA256 NGX_DEVEL_KIT_SHA256; do
    grep -Fq "ARG $name" "$dockerfile"
    grep -Fq -- "--build-arg \"$name=\$$name\"" "$repo/scripts/image/build.sh"
done
grep -Fq 'sha256sum -c' "$repo/scripts/image/install-crowdsec.sh"
grep -Fq 'sha256sum -c' "$repo/scripts/image/build-nginx.sh"
grep -Fqx 'NGINX_VERSION=1.30.9' "$inputs"
grep -Fqx 'NGINX_CHECKSUM=ac9d2bdee6da1f98e12eedf25775048dab2ca2253a4979f54f0402eaaf414039' "$inputs"
grep -Fqx 'ATTACHMENT_REVISION=4c88f6389e301fd1958b0448f0e0ce01888a20c5' "$inputs"
grep -Fq 'git clone --quiet --filter=blob:none --no-checkout' "$repo/scripts/image/build.sh"
grep -Fq 'git -C "$source_repo" switch --quiet --detach "$ATTACHMENT_REVISION"' "$repo/scripts/image/build.sh"
grep -Fq 'git -C "$source_repo" archive "$ATTACHMENT_REVISION"' "$repo/scripts/image/build.sh"
grep -Fq 'find "$cleanup_context/attachment" -mindepth 1 -print -quit' "$repo/scripts/image/build.sh"
grep -Fq 'if [ -z "$(find /build/attachment-src -mindepth 1 -print -quit)" ]; then' "$repo/scripts/image/build-nginx.sh"
grep -Fq 'Attachment source directory is empty' "$repo/scripts/image/build-nginx.sh"
grep -Fq 'ARG LUA_RESTY_CORE_VERSION' "$dockerfile"
grep -Fq 'ARG LUA_RESTY_LRUCACHE_VERSION' "$dockerfile"
grep -Fq '"$LUA_RESTY_CORE_VERSION" "$LUA_RESTY_LRUCACHE_VERSION"' "$dockerfile"
for arg in NGINX_VERSION NGINX_CHECKSUM ATTACHMENT_REVISION; do
    grep -Fq "$arg=\$$arg" "$repo/scripts/image/build.sh"
    if grep -Eq "^ARG $arg=" "$dockerfile"; then
        printf '%s must be supplied by config/image-build.env, not defaulted in the Dockerfile\n' "$arg" >&2
        exit 1
    fi
done
grep -Fq 'RUN rm -f /bin/busybox /bin/sh /bin/ash /usr/bin/sh /usr/bin/ash' "$dockerfile"
grep -Fxq "DHI_RUNTIME=$runtime" "$inputs"
if grep -Eq '^(DHI_BUILD|DHI_RUNTIME|GO_BUILD)=.*@sha256:' "$inputs"; then
    printf 'DHI and Go references must remain mutable so routine builds receive base fixes\n' >&2
    exit 1
fi
grep -Fq 'docker build --pull' "$repo/scripts/image/build.sh"
if grep -Eq '^ARG (GO_BUILD|OPENAPPSEC_SOURCE_AMD64|OPENAPPSEC_SOURCE_ARM64|OPENAPPSEC_SOURCE_REPOSITORY|DHI_BUILD|DHI_RUNTIME)=' "$dockerfile"; then
    printf 'image references must be supplied by config/image-build.env, not Dockerfile defaults\n' >&2
    exit 1
fi
if grep -Fqx 'FROM scratch AS runtime' "$dockerfile"; then
    printf 'runtime stage must use the DHI runtime base, not scratch\n' >&2
    exit 1
fi
grep -Fq 'ARG LEGO_VERSION' "$dockerfile"
grep -Fq 'ARG LEGO_AMD64_SHA256' "$dockerfile"
grep -Fq 'ARG LEGO_ARM64_SHA256' "$dockerfile"
grep -Fq 'sha256sum -c' "$dockerfile"
grep -Fq '/usr/local/bin/lego' "$dockerfile"
grep -Fq '/var/lib/waf/acme' "$dockerfile"
for path in /etc/cp /etc/nginx /etc/crowdsec /usr/local/lua /usr/sbin/nginx /usr/local/bin/waf-runtime /usr/local/bin/lego; do
    grep -Fq -- "--from=rootfs $path $path" "$dockerfile" || {
        printf 'runtime stage does not copy required artifact path: %s\n' "$path" >&2
        exit 1
    }
done
grep -Fqx 'USER 65532:65532' "$dockerfile"
grep -Fqx '    resolver 127.0.0.11 valid=30s ipv6=off;' "$repo/docker/waf/nginx.conf"
printf 'DHI runtime stage, Docker DNS resolver, external base-image inputs, and required artifact copies verified\n'

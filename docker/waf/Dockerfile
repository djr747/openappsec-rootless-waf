# syntax=docker/dockerfile:1
ARG GO_BUILD
ARG OPENAPPSEC_SOURCE_AMD64
ARG OPENAPPSEC_SOURCE_ARM64
ARG OPENAPPSEC_SOURCE_REPOSITORY
ARG DHI_BUILD
ARG DHI_RUNTIME
ARG LEGO_VERSION
ARG LEGO_AMD64_SHA256
ARG LEGO_ARM64_SHA256
ARG CROWDSEC_BOUNCER_VERSION
ARG CROWDSEC_LUA_VERSION
ARG NGX_LUA_MODULE_VERSION
ARG NGX_DEVEL_KIT_VERSION

# The upstream registry publishes the current engine only for AMD64. Keep that
# verified image for AMD64 and build the matching source for ARM64 instead of
# mixing an older ARM64 beta engine into the 1.1.38 image.
FROM --platform=linux/amd64 ${OPENAPPSEC_SOURCE_AMD64} AS openappsec-amd64-source

FROM --platform=$TARGETPLATFORM ${DHI_BUILD} AS openappsec-arm64-source
ARG TARGETARCH
ARG OPENAPPSEC_SOURCE_ARM64
ARG OPENAPPSEC_SOURCE_REPOSITORY
RUN set -eu; \
    mkdir -p /output/nano-service-installers/bin; \
    if [ "${TARGETARCH:-}" != "arm64" ]; then exit 0; fi; \
    apk add --no-cache \
        bash build-base cmake coreutils curl-dev git linux-headers ninja pkgconf python3 \
        boost-dev openssl-dev pcre2-dev libxml2-dev gtest-dev hiredis-dev \
        libmaxminddb-dev redis-8.12-server redis-8.12-tools yq brotli-dev zlib-dev; \
    test -x /usr/bin/redis-server; \
    test -x /usr/bin/redis-cli; \
    git clone --quiet --filter=blob:none --no-checkout \
        "$OPENAPPSEC_SOURCE_REPOSITORY" /src; \
    git -C /src switch --quiet --detach "$OPENAPPSEC_SOURCE_ARM64"; \
    cd /src; \
    cmake -DCMAKE_INSTALL_PREFIX=/build_out -DCMAKE_POLICY_VERSION_MINIMUM=3.5 .; \
    make -j2 install; \
    make package; \
    if ! ls /build_out/install*.sh >/dev/null 2>&1; then \
        printf 'OpenAppSec package step did not produce install scripts\n' >&2; \
        exit 1; \
    fi; \
    cp /build_out/install*.sh /output/nano-service-installers/; \
    cp /usr/bin/yq /output/nano-service-installers/bin/yq; \
    chmod +x /output/nano-service-installers/*.sh /output/nano-service-installers/bin/yq; \
    printf 'Built ARM64 OpenAppSec source at %s\n' "$OPENAPPSEC_SOURCE_ARM64"

FROM scratch AS openappsec-binaries
COPY --from=openappsec-arm64-source /output/nano-service-installers/ /output/nano-service-installers/

FROM --platform=$TARGETPLATFORM ${DHI_BUILD} AS openappsec-source
ARG TARGETARCH
ARG CROWDSEC_BOUNCER_VERSION
ARG CROWDSEC_LUA_VERSION
ARG CROWDSEC_BOUNCER_SHA256
ARG CROWDSEC_LUA_SHA256
ARG LUA_RESTY_CORE_VERSION
ARG LUA_RESTY_LRUCACHE_VERSION
ARG LUA_RESTY_CORE_SHA256
ARG LUA_RESTY_LRUCACHE_SHA256
COPY --from=openappsec-amd64-source /nano-service-installers/ /source/amd64/
COPY --from=openappsec-arm64-source /output/nano-service-installers/ /source/arm64/
COPY scripts/image/install-openappsec.sh /tmp/install-openappsec.sh
COPY scripts/image/configure-openappsec.py /tmp/configure-openappsec.py
COPY scripts/image/install-crowdsec.sh /tmp/install-crowdsec.sh
RUN set -eu; \
    apk add --no-cache \
        bash zlib brotli libstdc++ boost icu-libs curl libunwind libxml2 pcre2 \
        ca-certificates coreutils python3 gdb; \
    case "${TARGETARCH:-}" in \
        amd64) selected=/source/amd64 ;; \
        arm64) selected=/source/arm64 ;; \
        *) printf 'Unsupported OpenAppSec architecture: %s\n' "${TARGETARCH:-}" >&2; exit 1 ;; \
    esac; \
    mkdir -p /nano-service-installers /output; \
    cp -a "$selected"/. /nano-service-installers/; \
    /bin/sh /tmp/install-openappsec.sh && \
    python3 /tmp/configure-openappsec.py /output/opt/waf/seed && \
    /bin/sh /tmp/install-crowdsec.sh "$CROWDSEC_BOUNCER_VERSION" "$CROWDSEC_LUA_VERSION" \
        "$LUA_RESTY_CORE_VERSION" "$LUA_RESTY_LRUCACHE_VERSION" \
        "$CROWDSEC_BOUNCER_SHA256" "$CROWDSEC_LUA_SHA256" \
        "$LUA_RESTY_CORE_SHA256" "$LUA_RESTY_LRUCACHE_SHA256"

FROM ${GO_BUILD} AS launcher
WORKDIR /src
COPY docker/waf/runtime/*.go ./
RUN --network=none gofmt -w *.go && GO111MODULE=off CGO_ENABLED=0 go test -v && \
    GO111MODULE=off CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o /waf-runtime main.go metrics.go status.go nginx.go drop_bridge.go acme.go

FROM ${DHI_BUILD} AS acme
ARG LEGO_VERSION
ARG LEGO_AMD64_SHA256
ARG LEGO_ARM64_SHA256
ARG TARGETARCH
RUN set -eu; \
    apk add --no-cache curl tar; \
    case "${TARGETARCH:-amd64}" in \
        amd64) architecture=amd64; expected="$LEGO_AMD64_SHA256" ;; \
        arm64) architecture=arm64; expected="$LEGO_ARM64_SHA256" ;; \
        *) printf 'Unsupported ACME client architecture: %s\n' "${TARGETARCH:-}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/go-acme/lego/releases/download/v${LEGO_VERSION}/lego_v${LEGO_VERSION}_linux_${architecture}.tar.gz" -o /tmp/lego.tar.gz; \
    printf '%s  %s\n' "$expected" /tmp/lego.tar.gz | sha256sum -c -; \
    tar -xzf /tmp/lego.tar.gz -C /tmp; \
    test -x /tmp/lego; \
    /tmp/lego --version; \
    mkdir -p /output/usr/local/bin; \
    cp /tmp/lego /output/usr/local/bin/lego; \
    chmod 0755 /output/usr/local/bin/lego

FROM ${DHI_BUILD} AS nginx-build
ARG NGINX_VERSION
ARG NGINX_CHECKSUM
ARG ATTACHMENT_REVISION
ARG NGX_LUA_MODULE_VERSION
ARG NGX_DEVEL_KIT_VERSION
ARG NGX_LUA_MODULE_SHA256
ARG NGX_DEVEL_KIT_SHA256
RUN apk add --no-cache build-base linux-headers pcre2-dev zlib-dev openssl-dev curl cmake ninja pkgconf brotli-dev libxml2-dev python3 patch luajit-dev
COPY scripts/image/build-nginx.sh /build-nginx.sh
COPY docker/waf/attachment-drop-counter.patch /attachment-drop-counter.patch
COPY --from=attachment-source / /build/attachment-src/
RUN sh /build-nginx.sh "$NGINX_VERSION" "$NGINX_CHECKSUM" "$ATTACHMENT_REVISION" "$NGX_LUA_MODULE_VERSION" "$NGX_DEVEL_KIT_VERSION" \
    "$NGX_LUA_MODULE_SHA256" "$NGX_DEVEL_KIT_SHA256"

FROM ${DHI_BUILD} AS compat
RUN apk add --no-cache gcc musl-dev
COPY docker/waf/runtime/exec-compat.c /exec-compat.c
RUN cc -Wall -Wextra -Werror -O2 -fPIC -shared -pthread -o /libwafexec.so /exec-compat.c

FROM ${DHI_BUILD} AS rootfs
RUN apk add --no-cache luajit lua5.1-cjson
COPY --from=openappsec-source /output/ /
COPY --from=acme /output/ /
COPY --from=nginx-build /output/ /
COPY --from=compat /libwafexec.so /opt/waf/libwafexec.so
COPY --from=launcher /waf-runtime /usr/local/bin/waf-runtime
COPY docker/waf/nginx.conf /etc/nginx/nginx.conf
RUN mkdir -p /etc/nginx/conf.d /etc/crowdsec/bouncers /etc/cp/conf /etc/cp/data /var/log/nano_agent /tmp/waf-run /etc/waf/certs /etc/waf/acme /var/lib/acme-webroot /var/lib/waf/acme && \
    chown -R 65532:65532 /etc/cp /var/log/nano_agent /tmp/waf-run /etc/waf /var/lib/acme-webroot /var/lib/waf

FROM ${DHI_RUNTIME} AS runtime
USER 0
RUN rm -f /bin/busybox /bin/sh /bin/ash /usr/bin/sh /usr/bin/ash
COPY --chown=65532:65532 --from=rootfs /etc/cp /etc/cp
COPY --chown=65532:65532 --from=rootfs /etc/nginx /etc/nginx
COPY --chown=65532:65532 --from=rootfs /etc/crowdsec /etc/crowdsec
COPY --chown=65532:65532 --from=rootfs /usr/local/lua /usr/local/lua
COPY --chown=65532:65532 --from=rootfs /etc/waf /etc/waf
COPY --chown=65532:65532 --from=rootfs /var/lib/acme-webroot /var/lib/acme-webroot
COPY --chown=65532:65532 --from=rootfs /var/log/nano_agent /var/log/nano_agent
COPY --chown=65532:65532 --from=rootfs /usr/lib /usr/lib
COPY --chown=65532:65532 --from=rootfs /usr/sbin/nginx /usr/sbin/nginx
COPY --chown=65532:65532 --from=rootfs /usr/local/bin/waf-runtime /usr/local/bin/waf-runtime
COPY --chown=65532:65532 --from=rootfs /usr/local/bin/lego /usr/local/bin/lego
COPY --chown=65532:65532 --from=rootfs /var/lib/waf/acme /var/lib/waf/acme
COPY --chown=65532:65532 --from=rootfs /opt/waf /opt/waf
USER 65532:65532
ENV HOME=/tmp \
    LD_LIBRARY_PATH=/usr/lib:/lib:/usr/lib/cpnano:/opt/waf/openappsec-lib:/opt/waf/nginx-lib \
    WAF_METRICS_BIND=127.0.0.1:9465 \
    WAF_ACME_CONFIG=/etc/waf/acme/certificates.json
ENTRYPOINT ["/usr/local/bin/waf-runtime"]

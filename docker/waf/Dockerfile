# syntax=docker/dockerfile:1
ARG GO_BUILD=docker.io/library/golang:1.26-alpine@sha256:4d2cf55d41880773be5cf6ad35fbdd53d3555d44e476a7892594482eac973bbe
ARG OPENAPPSEC_SOURCE=ghcr.io/openappsec/agent-unified@sha256:94d669cad15b40b4bef568abb0b00b09823b98276fa9c7154ae60961184a096e
ARG DHI_BUILD=dhi.io/alpine-base:3.24-dev@sha256:997640aa063978bb275e6343b4b1c5bf6bb50a74abdc4cd3f2201c0588bc13db

FROM ${OPENAPPSEC_SOURCE} AS vendor
COPY install-vendor.sh /tmp/install-vendor.sh
COPY configure-vendor.py /tmp/configure-vendor.py
RUN /bin/sh /tmp/install-vendor.sh && \
    python3 /tmp/configure-vendor.py /output/opt/waf/seed

FROM ${GO_BUILD} AS launcher
WORKDIR /src
COPY runtime/*.go ./
RUN --network=none gofmt -w *.go && GO111MODULE=off CGO_ENABLED=0 go test -v && \
    GO111MODULE=off CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o /waf-runtime main.go metrics.go status.go nginx.go drop_bridge.go

FROM ${DHI_BUILD} AS nginx-build
ARG NGINX_VERSION=1.30.9
ARG NGINX_CHECKSUM=ac9d2bdee6da1f98e12eedf25775048dab2ca2253a4979f54f0402eaaf414039
ARG ATTACHMENT_REVISION=4c88f6389e301fd1958b0448f0e0ce01888a20c5
RUN apk add --no-cache build-base linux-headers pcre2-dev zlib-dev openssl-dev curl cmake ninja pkgconf brotli-dev libxml2-dev python3 patch
COPY build-nginx.sh /build-nginx.sh
COPY attachment-drop-counter.patch /attachment-drop-counter.patch
RUN sh /build-nginx.sh "$NGINX_VERSION" "$NGINX_CHECKSUM" "$ATTACHMENT_REVISION"

FROM ${DHI_BUILD} AS compat
RUN apk add --no-cache gcc musl-dev
COPY runtime/exec-compat.c /exec-compat.c
RUN cc -Wall -Wextra -Werror -O2 -fPIC -shared -pthread -o /libwafexec.so /exec-compat.c

FROM ${DHI_BUILD} AS rootfs
COPY --from=vendor /output/ /
COPY --from=nginx-build /output/ /
COPY --from=compat /libwafexec.so /opt/waf/libwafexec.so
COPY --from=launcher /waf-runtime /usr/local/bin/waf-runtime
COPY nginx.conf /etc/nginx/nginx.conf
RUN mkdir -p /etc/nginx/conf.d /etc/cp/conf /etc/cp/data /var/log/nano_agent /tmp/waf-run /etc/waf/certs /var/lib/acme-webroot && \
    chown -R 65532:65532 /etc/cp /var/log/nano_agent /tmp/waf-run && \
    mkdir -p /tmp/waf-build && cp /bin/busybox /tmp/waf-build/busybox && \
    /tmp/waf-build/busybox find /bin /sbin /usr/bin /usr/sbin -type l | \
      while IFS= read -r link; do \
        case "$(/tmp/waf-build/busybox readlink "$link")" in *busybox) /tmp/waf-build/busybox rm -f "$link";; esac; \
      done && \
    /tmp/waf-build/busybox rm -rf /bin/busybox /tmp/waf-build /bin/sh /usr/bin/sh /bin/ash /usr/bin/ash

FROM scratch AS runtime
COPY --from=rootfs / /
USER 65532:65532
ENV HOME=/tmp \
    LD_LIBRARY_PATH=/usr/lib:/lib:/usr/lib/cpnano:/opt/waf/vendor-lib:/opt/waf/nginx-lib \
    WAF_METRICS_BIND=127.0.0.1:9465
ENTRYPOINT ["/usr/local/bin/waf-runtime"]

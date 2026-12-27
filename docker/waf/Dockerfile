# syntax=docker/dockerfile:1
ARG GO_BUILD
ARG OPENAPPSEC_SOURCE
ARG DHI_BUILD
ARG DHI_RUNTIME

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
    chown -R 65532:65532 /etc/cp /var/log/nano_agent /tmp/waf-run /etc/waf /var/lib/acme-webroot

FROM ${DHI_RUNTIME} AS runtime
USER 0
RUN rm -f /bin/busybox /bin/sh /bin/ash /usr/bin/sh /usr/bin/ash
COPY --chown=65532:65532 --from=rootfs /etc/cp /etc/cp
COPY --chown=65532:65532 --from=rootfs /etc/nginx /etc/nginx
COPY --chown=65532:65532 --from=rootfs /etc/waf /etc/waf
COPY --chown=65532:65532 --from=rootfs /var/lib/acme-webroot /var/lib/acme-webroot
COPY --chown=65532:65532 --from=rootfs /var/log/nano_agent /var/log/nano_agent
COPY --chown=65532:65532 --from=rootfs /usr/lib /usr/lib
COPY --chown=65532:65532 --from=rootfs /usr/sbin/nginx /usr/sbin/nginx
COPY --chown=65532:65532 --from=rootfs /usr/local/bin/waf-runtime /usr/local/bin/waf-runtime
COPY --chown=65532:65532 --from=rootfs /opt/waf /opt/waf
USER 65532:65532
ENV HOME=/tmp \
    LD_LIBRARY_PATH=/usr/lib:/lib:/usr/lib/cpnano:/opt/waf/vendor-lib:/opt/waf/nginx-lib \
    WAF_METRICS_BIND=127.0.0.1:9465
ENTRYPOINT ["/usr/local/bin/waf-runtime"]

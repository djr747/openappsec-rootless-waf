#!/bin/sh
# Build stage only: use one configured nginx source tree for nginx and the module.
set -eu
version=$1
checksum=$2
revision=$3
jobs=${BUILD_JOBS:-4}
mkdir -p /build/nginx-src /build/attachment-src /output/etc/nginx /output/usr/sbin /output/usr/lib/nginx/modules /output/opt/waf/nginx-lib
curl -fsSLo /build/nginx.tar.gz "https://nginx.org/download/nginx-$version.tar.gz"
printf '%s  /build/nginx.tar.gz\n' "$checksum" | sha256sum -c -
tar -xzf /build/nginx.tar.gz -C /build/nginx-src --strip-components=1
curl -fsSLo /build/attachment.tar.gz "https://codeload.github.com/openappsec/attachment/tar.gz/$revision"
tar -xzf /build/attachment.tar.gz -C /build/attachment-src --strip-components=1
patch -d /build/attachment-src -p1 < /attachment-drop-counter.patch
cd /build/nginx-src
./configure --prefix=/etc/nginx --sbin-path=/usr/sbin/nginx \
    --conf-path=/etc/nginx/nginx.conf --modules-path=/usr/lib/nginx/modules \
    --pid-path=/tmp/nginx.pid --error-log-path=/dev/stderr --http-log-path=/dev/stdout \
    --http-client-body-temp-path=/tmp/nginx-client --http-proxy-temp-path=/tmp/nginx-proxy \
    --http-fastcgi-temp-path=/tmp/nginx-fastcgi --http-uwsgi-temp-path=/tmp/nginx-uwsgi \
    --http-scgi-temp-path=/tmp/nginx-scgi --with-compat --with-threads \
    --with-http_ssl_module --with-http_v2_module --with-http_realip_module \
    --with-http_stub_status_module
make -j"$jobs"
awk '/^ALL_INCS =/{inside=1; sub(/^ALL_INCS =/, "")} inside {for (i=1; i<=NF; i++) if ($i == "-I") print $(i+1); if ($0 !~ /\\$/) exit}' \
    objs/Makefile > include_paths.mk
test -s include_paths.mk
printf '%s\n' '-O2 -fPIC' > cc_flags.mk
cmake -S /build/attachment-src -B /build/module -G Ninja \
    -DCMAKE_INSTALL_PREFIX=/build -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_BUILD_TYPE=Release
cmake --build /build/module --target ngx_module -j "$jobs"
install -m 0755 objs/nginx /output/usr/sbin/nginx
module=$(find /build/module -type f -name libngx_module.so)
test -f "$module"
install -m 0755 "$module" /output/usr/lib/nginx/modules/ngx_cp_attachment_module.so
install -m 0644 conf/mime.types /output/etc/nginx/mime.types
for library in libshmem_ipc_2.so libosrc_nginx_attachment_util.so libosrc_compression_utils.so; do
    path=$(find /build/module -type f -name "$library")
    if [ -n "$path" ]; then install -m 0755 "$path" /output/opt/waf/nginx-lib/; fi
done
cp -L /usr/lib/libpcre2-8.so.0 /output/opt/waf/nginx-lib/

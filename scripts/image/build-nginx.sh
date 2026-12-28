#!/bin/sh
# Build NGINX, its open-appsec attachment, and CrowdSec's Lua module together.
set -eu
version=$1
checksum=$2
revision=$3
lua_module_version=$4
devel_kit_version=$5
lua_module_checksum=$6
devel_kit_checksum=$7
jobs=${BUILD_JOBS:-4}
mkdir -p /build/nginx-src /build/attachment-src /build/lua-nginx-module /build/ngx_devel_kit \
    /output/etc/nginx /output/usr/sbin /output/usr/lib/nginx/modules /output/opt/waf/nginx-lib
if [ -z "$(find /build/attachment-src -mindepth 1 -print -quit)" ]; then
    printf 'Attachment source directory is empty\n' >&2
    exit 1
fi
curl --retry 5 --retry-all-errors --retry-delay 2 -fsSLo /build/nginx.tar.gz "https://nginx.org/download/nginx-$version.tar.gz"
printf '%s  /build/nginx.tar.gz\n' "$checksum" | sha256sum -c -
tar -xzf /build/nginx.tar.gz -C /build/nginx-src --strip-components=1
echo "Using open-appsec attachment revision $revision from the external build context"
echo "Fetching lua-nginx-module $lua_module_version"
curl -fsSLo /build/lua-nginx-module.tar.gz "https://codeload.github.com/openresty/lua-nginx-module/tar.gz/refs/tags/$lua_module_version"
printf '%s  /build/lua-nginx-module.tar.gz\n' "$lua_module_checksum" | sha256sum -c -
tar -xzf /build/lua-nginx-module.tar.gz -C /build/lua-nginx-module --strip-components=1
echo "Fetching ngx_devel_kit $devel_kit_version"
curl -fsSLo /build/ngx-devel-kit.tar.gz "https://codeload.github.com/vision5/ngx_devel_kit/tar.gz/refs/tags/$devel_kit_version"
printf '%s  /build/ngx-devel-kit.tar.gz\n' "$devel_kit_checksum" | sha256sum -c -
tar -xzf /build/ngx-devel-kit.tar.gz -C /build/ngx_devel_kit --strip-components=1
patch -d /build/attachment-src -p1 < /attachment-drop-counter.patch
cd /build/nginx-src
LUAJIT_LIB=/usr/lib LUAJIT_INC=/usr/include/luajit-2.1 ./configure \
    --prefix=/etc/nginx --sbin-path=/usr/sbin/nginx \
    --conf-path=/etc/nginx/nginx.conf --modules-path=/usr/lib/nginx/modules \
    --pid-path=/tmp/nginx.pid --error-log-path=/dev/stderr --http-log-path=/dev/stdout \
    --http-client-body-temp-path=/tmp/nginx-client --http-proxy-temp-path=/tmp/nginx-proxy \
    --http-fastcgi-temp-path=/tmp/nginx-fastcgi --http-uwsgi-temp-path=/tmp/nginx-uwsgi \
    --http-scgi-temp-path=/tmp/nginx-scgi --with-compat --with-threads \
    --with-http_ssl_module --with-http_v2_module --with-http_realip_module \
    --with-http_stub_status_module \
    --add-module=/build/ngx_devel_kit --add-module=/build/lua-nginx-module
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

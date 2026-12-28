#!/bin/sh
# Install CrowdSec's official NGINX bouncer Lua files into a staging root.
set -eu
bouncer_version=$1
lua_bouncer_version=$2
lua_resty_core_version=$3
lua_resty_lrucache_version=$4
bouncer_checksum=$5
lua_bouncer_checksum=$6
lua_resty_core_checksum=$7
lua_resty_lrucache_checksum=$8
root=/build/crowdsec
out=/output/usr/local/lua/crowdsec
mkdir -p "$root" "$out/plugins" "$out/resty" /output/etc/nginx/conf.d

curl -fsSLo "$root/bouncer.tar.gz" \
    "https://codeload.github.com/crowdsecurity/cs-nginx-bouncer/tar.gz/refs/tags/$bouncer_version"
printf '%s  %s\n' "$bouncer_checksum" "$root/bouncer.tar.gz" | sha256sum -c -
curl -fsSLo "$root/lua.tar.gz" \
    "https://codeload.github.com/crowdsecurity/lua-cs-bouncer/tar.gz/refs/tags/$lua_bouncer_version"
printf '%s  %s\n' "$lua_bouncer_checksum" "$root/lua.tar.gz" | sha256sum -c -
curl -fsSLo "$root/lua-resty-core.tar.gz" \
    "https://codeload.github.com/openresty/lua-resty-core/tar.gz/refs/tags/$lua_resty_core_version"
printf '%s  %s\n' "$lua_resty_core_checksum" "$root/lua-resty-core.tar.gz" | sha256sum -c -
curl -fsSLo "$root/lua-resty-lrucache.tar.gz" \
    "https://codeload.github.com/openresty/lua-resty-lrucache/tar.gz/refs/tags/$lua_resty_lrucache_version"
printf '%s  %s\n' "$lua_resty_lrucache_checksum" "$root/lua-resty-lrucache.tar.gz" | sha256sum -c -
mkdir -p "$root/bouncer" "$root/lua" "$root/lua-resty-core" "$root/lua-resty-lrucache"
tar -xzf "$root/bouncer.tar.gz" -C "$root/bouncer" --strip-components=1
tar -xzf "$root/lua.tar.gz" -C "$root/lua" --strip-components=1
tar -xzf "$root/lua-resty-core.tar.gz" -C "$root/lua-resty-core" --strip-components=1
tar -xzf "$root/lua-resty-lrucache.tar.gz" -C "$root/lua-resty-lrucache" --strip-components=1

# The release Makefile composes these same upstream trees into its package.
cp -R "$root/lua/lib/." "$out/"
cp -R "$root/lua-resty-core/lib/resty/." "$out/resty/"
cp -R "$root/lua-resty-lrucache/lib/resty/." "$out/resty/"
for dependency in "$root/bouncer/vendor"/*; do
    [ -d "$dependency/lib" ] || continue
    cp -R "$dependency/lib/." "$out/"
done
install -m 0644 "$root/bouncer/nginx/crowdsec_nginx.conf" \
    /output/etc/nginx/conf.d/crowdsec_nginx.conf
install -m 0644 "$root/bouncer/LICENSE" /output/usr/local/lua/crowdsec/LICENSE

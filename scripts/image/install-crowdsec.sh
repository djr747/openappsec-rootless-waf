#!/bin/sh
# Install CrowdSec's official NGINX bouncer Lua files into a staging root.
set -eu
bouncer_version=$1
lua_bouncer_version=$2
root=/build/crowdsec
out=/output/usr/local/lua/crowdsec
mkdir -p "$root" "$out/plugins" /output/etc/nginx/conf.d

curl -fsSLo "$root/bouncer.tar.gz" \
    "https://codeload.github.com/crowdsecurity/cs-nginx-bouncer/tar.gz/refs/tags/$bouncer_version"
curl -fsSLo "$root/lua.tar.gz" \
    "https://codeload.github.com/crowdsecurity/lua-cs-bouncer/tar.gz/refs/tags/$lua_bouncer_version"
mkdir -p "$root/bouncer" "$root/lua"
tar -xzf "$root/bouncer.tar.gz" -C "$root/bouncer" --strip-components=1
tar -xzf "$root/lua.tar.gz" -C "$root/lua" --strip-components=1

# The release Makefile composes these same upstream trees into its package.
cp -R "$root/lua/lib/." "$out/"
for dependency in "$root/bouncer/vendor"/*; do
    [ -d "$dependency/lib" ] || continue
    cp -R "$dependency/lib/." "$out/"
done
install -m 0644 "$root/bouncer/nginx/crowdsec_nginx.conf" \
    /output/etc/nginx/conf.d/crowdsec_nginx.conf
install -m 0644 "$root/bouncer/LICENSE" /output/usr/local/lua/crowdsec/LICENSE

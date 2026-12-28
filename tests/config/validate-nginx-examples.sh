#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

if [[ -z ${WAF_TEST_IMAGE:-} ]]; then
    printf 'Set WAF_TEST_IMAGE to the exact custom image to validate.\n' >&2
    exit 2
fi

if [[ $(docker info --format '{{json .SecurityOptions}}') != *'"name=rootless"'* ]]; then
    printf 'This test requires a rootless Docker daemon.\n' >&2
    exit 1
fi

test_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
examples="$test_root/examples/nginx/conf.d"
work=$(mktemp -d "${TMPDIR:-/tmp}/waf-nginx-config.XXXXXXXX")
cleanup() { rm -rf -- "$work"; }
trap cleanup EXIT

openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
    -subj '/CN=app-one.example.test' \
    -addext 'subjectAltName=DNS:app-one.example.test,DNS:app-two.example.test' \
    -keyout "$work/privkey.pem" -out "$work/fullchain.pem" >/dev/null 2>&1
mkdir -p "$work/live/app-one" "$work/live/app-two"
for host in app-one app-two; do
    cp "$work/fullchain.pem" "$work/live/$host/fullchain.pem"
    cp "$work/privkey.pem" "$work/live/$host/privkey.pem"
done
chmod 0755 "$work/live" "$work/live"/*
chmod 0644 "$work/fullchain.pem" "$work/privkey.pem" "$work/live"/*/fullchain.pem "$work/live"/*/privkey.pem

user=$(docker image inspect --format '{{.Config.User}}' "$WAF_TEST_IMAGE")
[[ $user == 65532:65532 ]] || { printf 'Expected image user 65532:65532; got %s\n' "$user" >&2; exit 1; }

docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges=true \
    --add-host app-one:127.0.0.1 --add-host app-two:127.0.0.1 \
    --tmpfs /tmp:uid=65532,gid=65532,mode=0750,nosuid,nodev,noexec \
    --mount "type=bind,src=$examples,dst=/etc/nginx/conf.d,readonly" \
    --mount "type=bind,src=$work/live,dst=/etc/waf/certs,readonly" \
    --entrypoint /usr/sbin/nginx "$WAF_TEST_IMAGE" -t -c /etc/nginx/nginx.conf

printf 'Validated multi-host tunnel/direct NGINX examples against %s\n' "$WAF_TEST_IMAGE"

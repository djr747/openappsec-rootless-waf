#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() { printf 'certificate deployment error: %s\n' "$*" >&2; exit 1; }

: "${RENEWED_LINEAGE:?Certbot must set RENEWED_LINEAGE for the renewed certificate.}"
: "${WAF_CERT_ROOT:=${HOME}/.local/share/waf/certs}"
: "${WAF_CONTAINER:=waf}"
subuid_file=${WAF_SUBUID_FILE:-/etc/subuid}
subuid_user=${WAF_SUBUID_USER:-$(id -un)}
[[ -r $subuid_file ]] || fail "subordinate UID mapping file is not readable: $subuid_file"
mapfile -t subuid_entries < <(awk -F: -v user="$subuid_user" '$1 == user { print $2 ":" $3 }' "$subuid_file")
(( ${#subuid_entries[@]} == 1 )) || fail "expected exactly one subordinate UID mapping for $subuid_user"
IFS=: read -r subuid_start subuid_count <<< "${subuid_entries[0]}"
[[ $subuid_start =~ ^[0-9]+$ && $subuid_count =~ ^[0-9]+$ ]] || fail "invalid subordinate UID mapping for $subuid_user"
(( subuid_count >= 65536 )) || fail "subordinate UID mapping for $subuid_user is shorter than 65536 IDs"

for command in docker flock install mv openssl rm setfacl; do
    command -v "$command" >/dev/null 2>&1 || fail "required command not found: $command"
done
[[ -r "$RENEWED_LINEAGE/fullchain.pem" && -r "$RENEWED_LINEAGE/privkey.pem" ]] || fail 'renewed certificate lineage is incomplete'

name=${RENEWED_LINEAGE%/}
name=${name##*/}
[[ $name =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$ ]] || fail 'renewed certificate name is not safe for a path component'

mapped_uid=$((subuid_start + 65531))
install -d -m 0700 "$WAF_CERT_ROOT"
exec 9>"$WAF_CERT_ROOT/.deploy.lock"
flock -n 9 || fail 'another certificate deployment is already running'

stage="$WAF_CERT_ROOT/.${name}.stage.$$"
backup="$WAF_CERT_ROOT/.${name}.rollback.$$"
target="$WAF_CERT_ROOT/$name"
old_saved=0
new_installed=0
committed=0
cleanup() {
    status=$?
    if (( committed == 0 )); then
        if (( new_installed == 1 )); then rm -rf -- "$target"; fi
        rm -rf -- "$stage"
        if (( old_saved == 1 )); then mv -- "$backup" "$target" || status=1; fi
    else
        rm -rf -- "$backup" "$stage"
    fi
    exit "$status"
}
trap cleanup EXIT

mkdir -m 0700 -- "$stage"
install -m 0600 "$RENEWED_LINEAGE/fullchain.pem" "$stage/fullchain.pem"
install -m 0600 "$RENEWED_LINEAGE/privkey.pem" "$stage/privkey.pem"
openssl x509 -in "$stage/fullchain.pem" -noout >/dev/null || fail 'renewed certificate is not a valid X.509 certificate'
openssl pkey -in "$stage/privkey.pem" -noout >/dev/null 2>&1 || fail 'renewed private key is invalid or encrypted'
setfacl -m "u:${mapped_uid}:--x" "$WAF_CERT_ROOT" "$stage"
setfacl -m "u:${mapped_uid}:r--" "$stage/fullchain.pem" "$stage/privkey.pem"

if [[ -e $target ]]; then
    mv -- "$target" "$backup"
    old_saved=1
fi
mv -- "$stage" "$target"
new_installed=1

if ! docker exec "$WAF_CONTAINER" /usr/sbin/nginx -t; then
    fail 'NGINX configuration or renewed certificate validation failed; restoring prior files'
fi
if ! docker exec "$WAF_CONTAINER" /usr/sbin/nginx -s reload; then
    fail 'NGINX reload failed; restoring prior certificate files'
fi
committed=1
printf 'Certificate %s installed; NGINX validated and reloaded.\n' "$name"

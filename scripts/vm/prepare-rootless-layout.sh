#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() { printf 'layout preparation error: %s\n' "$*" >&2; exit 1; }
: "${WAF_STATE_ROOT:?Set WAF_STATE_ROOT to a private persistent state directory.}"
: "${WAF_CERT_ROOT:?Set WAF_CERT_ROOT to the private certificate directory.}"
: "${WAF_ACME_WEBROOT:?Set WAF_ACME_WEBROOT to the HTTP-01 challenge webroot.}"
: "${WAF_SUBUID_START:?Set WAF_SUBUID_START to the subordinate UID range start for the rootless Docker account.}"
[[ $WAF_SUBUID_START =~ ^[0-9]+$ ]] || fail 'WAF_SUBUID_START must be numeric'
command -v setfacl >/dev/null 2>&1 || fail 'setfacl is required (install the acl package)'

mapped_uid=$((WAF_SUBUID_START + 65531))
for directory in "$WAF_STATE_ROOT/data" "$WAF_STATE_ROOT/logs" "$WAF_CERT_ROOT" "$WAF_ACME_WEBROOT"; do
    install -d -m 0700 "$directory"
done
for directory in "$WAF_STATE_ROOT/data" "$WAF_STATE_ROOT/logs"; do
    setfacl -m "u:${mapped_uid}:rwx,d:u:${mapped_uid}:rwx" "$directory"
done
for directory in "$WAF_CERT_ROOT" "$WAF_ACME_WEBROOT"; do
    setfacl -m "u:${mapped_uid}:r-x,d:u:${mapped_uid}:r-x" "$directory"
done
printf 'Rootless bind-mount paths prepared for container UID 65532 (mapped host UID %s).\n' "$mapped_uid"

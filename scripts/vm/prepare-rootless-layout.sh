#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() { printf 'layout preparation error: %s\n' "$*" >&2; exit 1; }
: "${WAF_STATE_ROOT:?Set WAF_STATE_ROOT to a private persistent state directory.}"
: "${WAF_CERT_ROOT:?Set WAF_CERT_ROOT to the private certificate directory.}"
: "${WAF_ACME_WEBROOT:?Set WAF_ACME_WEBROOT to the HTTP-01 challenge webroot.}"
: "${WAF_SECRET_ROOT:?Set WAF_SECRET_ROOT to the private deployment secret directory.}"
: "${WAF_AGENT_TOKEN_FILE:?Set WAF_AGENT_TOKEN_FILE to the open-appsec token file.}"
: "${WAF_CROWDSEC_CONFIG_PATH:?Set WAF_CROWDSEC_CONFIG_PATH to the bouncer configuration file.}"
: "${WAF_SUBUID_START:?Set WAF_SUBUID_START to the subordinate UID range start for the rootless Docker account.}"
[[ $WAF_SUBUID_START =~ ^[0-9]+$ ]] || fail 'WAF_SUBUID_START must be numeric'
runtime_user=${WAF_RUNTIME_USER:-waf-runtime}
runtime_uid=$(id -u "$runtime_user") || fail "runtime account does not exist: $runtime_user"
runtime_gid=$(id -g "$runtime_user") || fail "runtime account has no primary group: $runtime_user"
command -v setfacl >/dev/null 2>&1 || fail 'setfacl is required (install the acl package)'

mapped_uid=$((WAF_SUBUID_START + 65531))
for directory in "$WAF_STATE_ROOT/data" "$WAF_STATE_ROOT/logs" "$WAF_CERT_ROOT" "$WAF_ACME_WEBROOT" "$WAF_SECRET_ROOT"; do
    install -d -o "$runtime_uid" -g "$runtime_gid" -m 0700 "$directory"
done
for directory in "$WAF_STATE_ROOT/data" "$WAF_STATE_ROOT/logs"; do
    setfacl -m "u:${mapped_uid}:rwx,d:u:${mapped_uid}:rwx" "$directory"
done
for directory in "$WAF_CERT_ROOT" "$WAF_ACME_WEBROOT"; do
    setfacl -m "u:${mapped_uid}:r-x,d:u:${mapped_uid}:r-x" "$directory"
done
# The rootless host UID mapped to container UID 65532 must traverse every
# parent directory, but it does not need directory-list permission there.
secret_parent=$(dirname -- "$WAF_SECRET_ROOT")
while :; do
    setfacl -m "u:${mapped_uid}:--x" "$secret_parent"
    [[ $secret_parent == / ]] && break
    secret_parent=$(dirname -- "$secret_parent")
done
# Local Compose secrets are bind-mounted files. Grant the remapped container
# identity traverse-only access to the secret directory and read-only access to
# the two declared files; do not make either the directory or secrets world-readable.
setfacl -m "u:${mapped_uid}:--x" "$WAF_SECRET_ROOT"
for secret_file in "$WAF_AGENT_TOKEN_FILE" "$WAF_CROWDSEC_CONFIG_PATH"; do
    [[ -f $secret_file && ! -L $secret_file ]] || fail "secret must be an existing regular non-symlink file: $secret_file"
    setfacl -m "u:${mapped_uid}:r--" "$secret_file"
done
printf 'Rootless bind-mount paths prepared for container UID 65532 (mapped host UID %s).\n' "$mapped_uid"
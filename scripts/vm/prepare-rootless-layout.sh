#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() { printf 'layout preparation error: %s\n' "$*" >&2; exit 1; }

# Parse only the path assignments used by this helper. Never source or eval
# a runtime-writable Compose file in a privileged shell.
if [[ ${1:-} == "--env-file" ]]; then
    [[ $# -eq 2 ]] || fail "Usage: ${0##*/} [--env-file FILE]"
    env_file=$2
    [[ $env_file == /* && -f $env_file && ! -L $env_file ]] || \
        fail "Environment file must be a regular, non-symlink absolute path: $env_file"

    declare -A env_values=()
    key=
    value=
    while IFS='=' read -r key value || [[ -n $key ]]; do
        key=${key%$'\r'}
        value=${value%$'\r'}
        case $key in
            WAF_PROJECT_ROOT|WAF_STATE_ROOT|WAF_ACME_CONFIG_PATH|WAF_SECRET_ROOT|WAF_AGENT_TOKEN_FILE|WAF_CROWDSEC_CONFIG_PATH)
                [[ -z ${env_values[$key]+present} ]] || fail "Duplicate $key in $env_file"
                env_values[$key]=$value
                ;;
        esac
    done < "$env_file"

    for name in WAF_PROJECT_ROOT WAF_STATE_ROOT WAF_ACME_CONFIG_PATH WAF_SECRET_ROOT WAF_AGENT_TOKEN_FILE WAF_CROWDSEC_CONFIG_PATH; do
        [[ -n ${env_values[$name]+present} ]] || fail "Missing $name in $env_file"
        printf -v "$name" '%s' "${env_values[$name]}"
        export "$name"
    done
elif [[ $# -gt 0 ]]; then
    fail "Usage: ${0##*/} [--env-file FILE]"
fi

: "${WAF_PROJECT_ROOT:?Set WAF_PROJECT_ROOT to the private deployment root.}"
: "${WAF_STATE_ROOT:?Set WAF_STATE_ROOT to a private persistent state directory.}"
: "${WAF_ACME_CONFIG_PATH:?Set WAF_ACME_CONFIG_PATH to the declarative ACME manifest.}"
: "${WAF_SECRET_ROOT:?Set WAF_SECRET_ROOT to the private deployment secret directory.}"
: "${WAF_AGENT_TOKEN_FILE:?Set WAF_AGENT_TOKEN_FILE to the open-appsec token file.}"
: "${WAF_CROWDSEC_CONFIG_PATH:?Set WAF_CROWDSEC_CONFIG_PATH to the bouncer configuration file.}"
: "${WAF_SUBUID_START:?Set WAF_SUBUID_START to the subordinate UID range start for the rootless Docker account.}"
[[ $WAF_SUBUID_START =~ ^[0-9]+$ ]] || fail 'WAF_SUBUID_START must be numeric'

require_normalized_absolute_path() {
    local name=$1
    local value=$2
    [[ $value == /* ]] || fail "$name must be an absolute path"
    [[ $value == / || $value != */ ]] || fail "$name must be normalized: trailing slash"
    [[ $value != *'//'* ]] || fail "$name must be normalized: duplicate slash"
    [[ $value != *'/./'* && $value != */. ]] || fail "$name must be normalized: current-directory component"
    [[ $value != *'/../'* && $value != */.. ]] || fail "$name must be normalized: parent-directory component"
}
for path_variable in WAF_PROJECT_ROOT WAF_STATE_ROOT WAF_SECRET_ROOT WAF_ACME_CONFIG_PATH WAF_AGENT_TOKEN_FILE WAF_CROWDSEC_CONFIG_PATH; do
    require_normalized_absolute_path "$path_variable" "${!path_variable}"
done
[[ $WAF_PROJECT_ROOT != / && -d $WAF_PROJECT_ROOT && ! -L $WAF_PROJECT_ROOT ]] || \
    fail 'WAF_PROJECT_ROOT must be an existing non-symlink deployment directory'

runtime_user=${WAF_RUNTIME_USER:-waf-runtime}
runtime_uid=$(id -u "$runtime_user") || fail "runtime account does not exist: $runtime_user"
runtime_gid=$(id -g "$runtime_user") || fail "runtime account has no primary group: $runtime_user"
command -v setfacl >/dev/null 2>&1 || fail 'setfacl is required (install the acl package)'

mapped_uid=$((WAF_SUBUID_START + 65531))
policy_file="$WAF_PROJECT_ROOT/deployment/appsec/local_policy.yaml"
nginx_conf_dir="$WAF_PROJECT_ROOT/deployment/nginx/conf.d"
[[ -f $policy_file && ! -L $policy_file ]] || \
    fail "private policy must be an existing regular non-symlink file: $policy_file"
[[ -d $nginx_conf_dir && ! -L $nginx_conf_dir ]] || \
    fail "private NGINX configuration must be an existing non-symlink directory: $nginx_conf_dir"
shopt -s nullglob
route_files=("$nginx_conf_dir"/*.conf)
shopt -u nullglob
((${#route_files[@]} > 0)) || fail "private NGINX configuration contains no .conf files: $nginx_conf_dir"
for declared_file in \
    "$WAF_ACME_CONFIG_PATH" "$WAF_AGENT_TOKEN_FILE" "$WAF_CROWDSEC_CONFIG_PATH" \
    "$policy_file" "${route_files[@]}"; do
    [[ -f $declared_file && ! -L $declared_file ]] || \
        fail "declared file must be an existing regular non-symlink file: $declared_file"
done

grant_traverse_parents() {
    local path=$1
    local parent
    parent=$(dirname -- "$path")
    while :; do
        setfacl -m "u:${mapped_uid}:--x" "$parent"
        [[ $parent == / ]] && break
        parent=$(dirname -- "$parent")
    done
}

for directory in "$WAF_STATE_ROOT/data" "$WAF_STATE_ROOT/logs" "$WAF_SECRET_ROOT"; do
    install -d -o "$runtime_uid" -g "$runtime_gid" -m 0700 "$directory"
done
for directory in "$WAF_STATE_ROOT/data" "$WAF_STATE_ROOT/logs"; do
    setfacl -m "u:${mapped_uid}:rwx,d:u:${mapped_uid}:rwx" "$directory"
done
# The rootless host UID mapped to container UID 65532 must traverse every
# parent directory, but it does not need directory-list permission there.
grant_traverse_parents "$WAF_SECRET_ROOT"
setfacl -m "u:${mapped_uid}:--x" "$WAF_SECRET_ROOT"
for declared_file in "$WAF_ACME_CONFIG_PATH" "$WAF_AGENT_TOKEN_FILE" "$WAF_CROWDSEC_CONFIG_PATH"; do
    grant_traverse_parents "$declared_file"
    setfacl -m "u:${mapped_uid}:r--" "$declared_file"
done

# Compose bind-mounts the private policy and NGINX routes. Grant traverse-only
# access to their parents, read/traverse access to the route directory, and
# read-only access to each file; never make private configuration world-readable.
grant_traverse_parents "$policy_file"
grant_traverse_parents "$nginx_conf_dir"
setfacl -m "u:${mapped_uid}:r-x" "$nginx_conf_dir"
for declared_file in "$policy_file" "${route_files[@]}"; do
    setfacl -m "u:${mapped_uid}:r--" "$declared_file"
done
printf 'Rootless bind-mount paths prepared for container UID 65532 (mapped host UID %s).\n' "$mapped_uid"

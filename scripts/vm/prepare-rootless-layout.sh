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
        if [[ $key =~ ^[[:space:]]*export[[:space:]]+(WAF_PROJECT_ROOT|WAF_STATE_ROOT|WAF_ACME_CONFIG_PATH|WAF_SECRET_ROOT|WAF_AGENT_TOKEN_FILE|WAF_CROWDSEC_CONFIG_PATH)[[:space:]]*$ ]]; then
            fail "Unsupported assignment syntax for $key; use plain KEY=VALUE"
        fi
        case $key in
            WAF_PROJECT_ROOT|WAF_STATE_ROOT|WAF_ACME_CONFIG_PATH|WAF_SECRET_ROOT|WAF_AGENT_TOKEN_FILE|WAF_CROWDSEC_CONFIG_PATH)
                [[ ${value:0:1} != "'" && ${value:0:1} != '"' ]] || \
                    fail "Quoted values are not supported in $key; use plain KEY=VALUE"
                printf -v backtick '%b' '\x60'
                case $value in
                    *"$"*|*"$backtick"*) fail "Shell expansion is not supported in $key" ;;
                esac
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

# The environment file is writable by the runtime user. Project, state, and
# secret paths have separate trusted boundaries selected by the privileged caller.
command -v realpath >/dev/null 2>&1 || fail 'realpath is required for path containment checks'
canonical_allowed_root() {
    local name=$1
    local value=$2
    local canonical
    require_normalized_absolute_path "$name" "$value"
    [[ $value != / && -d $value && ! -L $value ]] || \
        fail "Allowed root must be an existing non-symlink directory: $value"
    canonical=$(realpath -e -- "$value") || fail "Could not resolve allowed root: $value"
    [[ $canonical != / ]] || fail 'Allowed roots must not resolve to /'
    printf '%s\n' "$canonical"
}
canonical_project_root=$(canonical_allowed_root WAF_ALLOWED_PROJECT_ROOT "${WAF_ALLOWED_PROJECT_ROOT:-/opt/waf}") || exit 1
canonical_state_root=$(canonical_allowed_root WAF_ALLOWED_STATE_ROOT "${WAF_ALLOWED_STATE_ROOT:-/home/waf-runtime/.local/share/waf/state}") || exit 1
canonical_secret_root=$(canonical_allowed_root WAF_ALLOWED_SECRET_ROOT "${WAF_ALLOWED_SECRET_ROOT:-/home/waf-runtime/.config/waf/secrets}") || exit 1

canonical_contained_path() {
    local value=$1
    local allowed_root=$2
    local canonical
    canonical=$(realpath -m -- "$value") || fail "Could not resolve path: $value"
    if [[ $canonical == "$allowed_root" || $canonical == "$allowed_root"/* ]]; then
        printf '%s\n' "$canonical"
        return 0
    fi
    fail "path must be within allowed root $allowed_root: $value"
}

[[ $WAF_PROJECT_ROOT != / && -d $WAF_PROJECT_ROOT && ! -L $WAF_PROJECT_ROOT ]] || \
    fail 'WAF_PROJECT_ROOT must be an existing non-symlink deployment directory'
for path_variable in WAF_STATE_ROOT WAF_SECRET_ROOT; do
    [[ ! -L ${!path_variable} ]] || fail "$path_variable must not be a symlink"
done
for path_variable in WAF_ACME_CONFIG_PATH WAF_AGENT_TOKEN_FILE WAF_CROWDSEC_CONFIG_PATH; do
    value=${!path_variable}
    [[ -f $value && ! -L $value ]] || \
        fail "declared file must be an existing regular non-symlink file: $value"
done
for path_variable in WAF_PROJECT_ROOT WAF_STATE_ROOT WAF_SECRET_ROOT; do
    case $path_variable in
        WAF_PROJECT_ROOT) allowed_root=$canonical_project_root ;;
        WAF_STATE_ROOT) allowed_root=$canonical_state_root ;;
        WAF_SECRET_ROOT) allowed_root=$canonical_secret_root ;;
    esac
    canonical=$(canonical_contained_path "${!path_variable}" "$allowed_root") || exit 1
    [[ $canonical == "$allowed_root" ]] || \
        fail "$path_variable must equal its dedicated allowed root: $allowed_root"
    printf -v "$path_variable" '%s' "$canonical"
    export "$path_variable"
done
for path_variable in WAF_ACME_CONFIG_PATH WAF_AGENT_TOKEN_FILE WAF_CROWDSEC_CONFIG_PATH; do
    canonical=$(canonical_contained_path "${!path_variable}" "$canonical_secret_root") || exit 1
    printf -v "$path_variable" '%s' "$canonical"
    export "$path_variable"
done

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

for directory in "$WAF_STATE_ROOT/data" "$WAF_STATE_ROOT/logs"; do
    [[ ! -L $directory ]] || fail "state directory must not be a symlink: $directory"
done
state_data_dir=$(canonical_contained_path "$WAF_STATE_ROOT/data" "$canonical_state_root") || exit 1
state_log_dir=$(canonical_contained_path "$WAF_STATE_ROOT/logs" "$canonical_state_root") || exit 1
policy_file=$(canonical_contained_path "$policy_file" "$canonical_project_root") || exit 1
nginx_conf_dir=$(canonical_contained_path "$nginx_conf_dir" "$canonical_project_root") || exit 1
shopt -s nullglob
route_files=("$nginx_conf_dir"/*.conf)
shopt -u nullglob
((${#route_files[@]} > 0)) || fail "private NGINX configuration contains no .conf files: $nginx_conf_dir"
canonical_route_files=()
for route_file in "${route_files[@]}"; do
    [[ -f $route_file && ! -L $route_file ]] || \
        fail "declared file must be an existing regular non-symlink file: $route_file"
    canonical_route=$(canonical_contained_path "$route_file" "$canonical_project_root") || exit 1
    canonical_route_files+=("$canonical_route")
done
route_files=("${canonical_route_files[@]}")

grant_traverse_parents() {
    local path=$1
    local allowed_root=$2
    local parent
    [[ $path == "$allowed_root" || $path == "$allowed_root"/* ]] || \
        fail "ACL path escapes allowed root $allowed_root: $path"
    [[ $path != "$allowed_root" ]] || return 0
    parent=$(dirname -- "$path")
    while :; do
        [[ $parent == "$allowed_root" || $parent == "$allowed_root"/* ]] || \
            fail "ACL path escapes allowed root $allowed_root: $path"
        setfacl -m "u:${mapped_uid}:--x" -- "$parent"
        [[ $parent != "$allowed_root" ]] || return 0
        [[ $parent != / ]] || fail "ACL path escapes allowed root $allowed_root: $path"
        parent=$(dirname -- "$parent")
    done
}

for directory in "$state_data_dir" "$state_log_dir" "$WAF_SECRET_ROOT"; do
    install -d -o "$runtime_uid" -g "$runtime_gid" -m 0700 "$directory"
done
for directory in "$state_data_dir" "$state_log_dir"; do
    setfacl -m "u:${mapped_uid}:rwx,d:u:${mapped_uid}:rwx" "$directory"
done
# The rootless host UID mapped to container UID 65532 must traverse parents
# within an allowed root, but it does not need directory-list permission there.
grant_traverse_parents "$WAF_SECRET_ROOT" "$canonical_secret_root"
setfacl -m "u:${mapped_uid}:--x" "$WAF_SECRET_ROOT"
for declared_file in "$WAF_ACME_CONFIG_PATH" "$WAF_AGENT_TOKEN_FILE" "$WAF_CROWDSEC_CONFIG_PATH"; do
    grant_traverse_parents "$declared_file" "$canonical_secret_root"
    setfacl -m "u:${mapped_uid}:r--" "$declared_file"
done

# Compose bind-mounts the private policy and NGINX routes. Grant traverse-only
# access to their parents, read/traverse access to the route directory, and
# read-only access to each file; never make private configuration world-readable.
grant_traverse_parents "$policy_file" "$canonical_project_root"
grant_traverse_parents "$nginx_conf_dir" "$canonical_project_root"
setfacl -m "u:${mapped_uid}:r-x" "$nginx_conf_dir"
for declared_file in "$policy_file" "${route_files[@]}"; do
    setfacl -m "u:${mapped_uid}:r--" "$declared_file"
done
printf 'Rootless bind-mount paths prepared for container UID 65532 (mapped host UID %s).\n' "$mapped_uid"

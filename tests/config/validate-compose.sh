#!/usr/bin/env bash
set -Eeuo pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
scratch_root=${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/tmp}
mkdir -p "$scratch_root"
test_dir=$(mktemp -d "$scratch_root/waf-compose-test.XXXXXX")
trap 'rm -rf "$test_dir"' EXIT
: > "$test_dir/agent-token"
chmod 0600 "$test_dir/agent-token"
: > "$test_dir/crowdsec-nginx-bouncer.conf"
chmod 0600 "$test_dir/crowdsec-nginx-bouncer.conf"
printf '%s\n' '{"version":1,"email":"ops@example.test","server":"letsencrypt","acceptTermsOfService":true,"certificates":[]}' > "$test_dir/certificates.json"
chmod 0600 "$test_dir/certificates.json"

cd "$repo_root"
config=$(WAF_PROJECT_ROOT="$repo_root" \
  WAF_IMAGE=openappsec-rootless-waf:test \
  WAF_FOG_ADDRESS=https://fog.example.test \
  WAF_BIND_ADDRESS=192.0.2.20 \
  WAF_METRICS_ADDRESS=198.51.100.20 \
  WAF_APPLICATION_NETWORK=waf-app-test \
  WAF_MANAGEMENT_NETWORK=waf-management-test \
  WAF_ACME_CONFIG_PATH="$test_dir/certificates.json" \
  WAF_STATE_ROOT="$test_dir/state" \
  WAF_SECRET_ROOT="$test_dir" \
  WAF_AGENT_TOKEN_FILE="$test_dir/agent-token" \
  WAF_CROWDSEC_CONFIG_PATH="$test_dir/crowdsec-nginx-bouncer.conf" \
  docker compose --project-directory "$repo_root" \
    -f "$repo_root/examples/deployment/compose.yaml" config --format json)

python3 -c '
import json, sys
from pathlib import Path
repo_root = Path(sys.argv[1])
compose = json.load(sys.stdin)
waf = compose["services"]["waf"]
assert waf["image"] == "openappsec-rootless-waf:test"
assert waf["user"] == "65532:65532"
assert waf["read_only"] is True
assert "ALL" in waf["cap_drop"]
assert "no-new-privileges:true" in waf["security_opt"]
assert waf.get("privileged", False) is False
assert waf.get("ipc") != "host"
assert "env_file" not in waf
assert "AGENT_TOKEN" not in waf.get("environment", {})
assert any(secret["source"] == "openappsec_agent_token" for secret in waf["secrets"])
assert compose["secrets"]["openappsec_agent_token"]["file"].endswith("/agent-token")
e2e = (repo_root / "tests/e2e/run.sh").read_text()
assert "dst=/run/secrets/openappsec_agent_token,readonly" in e2e
assert "ci-openappsec-token" in e2e
assert waf["networks"]["management"]["ipv4_address"] == "198.51.100.20"
assert {port["published"] for port in waf["ports"]} == {"18080", "18443"}
mounts = {volume["target"]: volume for volume in waf["volumes"]}
for target in ("/etc/nginx/conf.d", "/ext/appsec/local_policy.yaml", "/etc/waf/acme/certificates.json", "/etc/crowdsec/bouncers/crowdsec-nginx-bouncer.conf"):
    assert mounts[target]["read_only"] is True, target
assert mounts["/etc/waf/acme/certificates.json"]["source"].endswith("/certificates.json")
assert waf["environment"]["WAF_ACME_REQUIRED"] == "true"
assert mounts["/etc/nginx/conf.d"]["source"] == str(repo_root / "deployment/nginx/conf.d")
assert mounts["/ext/appsec/local_policy.yaml"]["source"] == str(repo_root / "deployment/appsec/local_policy.yaml")
assert (repo_root / "examples/nginx/conf.d").is_dir()
assert (repo_root / "examples/appsec/local_policy.yaml").is_file()
for target in ("/var/lib/waf/acme", "/var/lib/acme-webroot"):
    assert mounts[target]["type"] == "volume", target
    assert not mounts[target].get("read_only", False), target
assert "/etc/waf/certs" not in mounts
tmpfs_targets = {
    entry["target"] if isinstance(entry, dict) else entry.split(":", 1)[0]
    for entry in waf.get("tmpfs", [])
}
assert "/etc/waf/certs" in tmpfs_targets
assert {"waf_acme_state", "waf_acme_webroot"} <= set(compose.get("volumes", {}))
compose_text = (repo_root / "examples/deployment/compose.yaml").read_text()
assert "WAF_PROJECT_ROOT" in compose_text
assert "WAF_CERT_ROOT" not in compose_text
assert "WAF_ACME_WEBROOT" not in compose_text
assert "Certbot" not in compose_text
assert compose["networks"]["applications"]["external"] is True
assert compose["networks"]["management"]["external"] is True
print("Compose deployment security and network invariants passed")
' "$repo_root" <<< "$config"

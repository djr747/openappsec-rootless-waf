#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
image=${WAF_TEST_IMAGE:?Set WAF_TEST_IMAGE to the custom WAF image}
probe=${WAF_PROBE_IMAGE:-ghcr.io/openappsec/agent-unified@sha256:94d669cad15b40b4bef568abb0b00b09823b98276fa9c7154ae60961184a096e}
scratch=${TMPDIR:-${RUNNER_TEMP:-/tmp}}
work=$(mktemp -d "$scratch/crowdsec-e2e.XXXXXXXX")
network="${work##*/}"
lapi=''
origin=''
waf=''
cleanup() {
  status=$?
  trap - EXIT
  if ((status != 0)); then
    [[ -z $waf ]] || docker logs "$waf" >&2 || true
    [[ -z $origin ]] || docker logs "$origin" >&2 || true
    [[ -z $lapi ]] || docker logs "$lapi" >&2 || true
  fi
  [[ -z $waf ]] || docker rm -f "$waf" >/dev/null || status=1
  [[ -z $origin ]] || docker rm -f "$origin" >/dev/null || status=1
  [[ -z $lapi ]] || docker rm -f "$lapi" >/dev/null || status=1
  docker network rm "$network" >/dev/null 2>&1 || status=1
  rm -rf -- "$work"
  exit "$status"
}
trap cleanup EXIT
[[ $(docker info --format '{{json .SecurityOptions}}') == *'"name=rootless"'* ]] || { echo 'CrowdSec integration test requires rootless Docker' >&2; exit 1; }
mkdir -p "$work/conf" "$work/bouncer"
chmod 0755 "$work/conf" "$work/bouncer"
cat >"$work/conf/00-crowdsec-test.conf" <<'EOF'
server {
    listen 8080;
    set_real_ip_from 172.30.55.4/32;
    real_ip_header X-Forwarded-For;
    real_ip_recursive on;
    location / {
        proxy_pass http://origin:8081;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
EOF
cat >"$work/bouncer/crowdsec-nginx-bouncer.conf" <<'EOF'
ENABLED=true
API_URL=http://crowdsec:8080
API_KEY=ci-crowdsec-key
USE_TLS_AUTH=false
CACHE_EXPIRATION=1
BOUNCING_ON_TYPE=all
FALLBACK_REMEDIATION=ban
REQUEST_TIMEOUT=3000
UPDATE_FREQUENCY=10
ENABLE_INTERNAL=false
MODE=live
RET_CODE=403
SSL_VERIFY=true
EOF
chmod 0644 "$work/conf/00-crowdsec-test.conf" "$work/bouncer/crowdsec-nginx-bouncer.conf"
docker network create --internal --subnet 172.30.55.0/24 "$network" >/dev/null
lapi=$(docker run -d --name "$network-lapi" --network "$network" --network-alias crowdsec \
  --ip 172.30.55.2 --user 65532:65532 --read-only --cap-drop ALL --security-opt no-new-privileges=true \
  --mount "type=bind,src=$repo/tests/crowdsec/http_fixture.py,dst=/fixture.py,readonly" \
  --entrypoint /usr/bin/python3 "$probe" -u /fixture.py lapi)
origin=$(docker run -d --name "$network-origin" --network "$network" --network-alias origin \
  --ip 172.30.55.5 --user 65532:65532 --read-only --cap-drop ALL --security-opt no-new-privileges=true \
  --mount "type=bind,src=$repo/tests/crowdsec/http_fixture.py,dst=/fixture.py,readonly" \
  --entrypoint /usr/bin/python3 "$probe" -u /fixture.py origin)
waf=$(docker run -d --name "$network-waf" --network "$network" --ip 172.30.55.3 \
  --user 65532:65532 --read-only --cap-drop ALL --security-opt no-new-privileges=true \
  --tmpfs /tmp:uid=65532,gid=65532,mode=0750,nosuid,nodev,noexec \
  --mount "type=bind,src=$work/conf/00-crowdsec-test.conf,dst=/etc/nginx/conf.d/00-crowdsec-test.conf,readonly" \
  --mount "type=bind,src=$work/bouncer,dst=/etc/crowdsec/bouncers,readonly" \
  --entrypoint /usr/sbin/nginx "$image" -g 'daemon off;')
for attempt in $(seq 1 30); do
  if docker run --rm --network "$network" --ip 172.30.55.4 --cap-drop ALL --read-only \
      --entrypoint /usr/bin/curl "$probe" --noproxy '*' -fsS --max-time 2 http://172.30.55.3:8080/ready >/dev/null 2>&1; then break; fi
  sleep 1
done
status=$(docker run --rm --network "$network" --ip 172.30.55.4 --cap-drop ALL --read-only \
  --entrypoint /usr/bin/curl "$probe" --noproxy '*' -sS -o /dev/null -w '%{http_code}' \
  -H 'X-Forwarded-For: 198.51.100.44' http://172.30.55.3:8080/blocked)
[[ $status == 403 ]] || { echo "banned trusted client returned $status, expected 403" >&2; exit 1; }
status=$(docker run --rm --network "$network" --ip 172.30.55.4 --cap-drop ALL --read-only \
  --entrypoint /usr/bin/curl "$probe" --noproxy '*' -sS -o /dev/null -w '%{http_code}' \
  -H 'X-Forwarded-For: 198.51.100.45' http://172.30.55.3:8080/allowed)
[[ $status == 200 ]] || { echo "allowed client returned $status, expected 200" >&2; exit 1; }
status=$(docker run --rm --network "$network" --ip 172.30.55.6 --cap-drop ALL --read-only \
  --entrypoint /usr/bin/curl "$probe" --noproxy '*' -sS -o /dev/null -w '%{http_code}' \
  -H 'X-Forwarded-For: 198.51.100.44' http://172.30.55.3:8080/spoof)
[[ $status == 200 ]] || { echo "untrusted forwarded header returned $status, expected 200" >&2; exit 1; }
logs=$(docker logs "$origin" 2>&1)
grep -Fq 'path=/allowed' <<<"$logs"
grep -Fq 'path=/spoof' <<<"$logs"
if grep -Fq 'path=/blocked' <<<"$logs"; then echo 'banned request reached the origin' >&2; exit 1; fi
lapi_logs=$(docker logs "$lapi" 2>&1)
grep -Fq 'ip=198.51.100.44' <<<"$lapi_logs"
printf 'CrowdSec real NGINX bouncer passed: ban=403 before origin; allowed request reached origin; untrusted X-Forwarded-For was ignored.\n'

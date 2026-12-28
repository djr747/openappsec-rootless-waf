#!/bin/sh
# Collect only the runtime executables, libraries and non-identity configuration.
set -eu
cd /nano-service-installers
./install-cp-nano-agent.sh --install --container_mode --skip_registration --hybrid_mode --ignore all
./install-cp-nano-attachment-registration-manager.sh --install
./install-cp-nano-agent-cache.sh --install
./install-cp-nano-service-http-transaction-handler.sh --install
PROMETHEUS=true ./install-cp-nano-service-prometheus.sh --install
mkdir -p /output/etc/cp /output/usr/lib /output/opt/waf/seed /output/opt/waf/openappsec-lib
for file in \
    orchestration/cp-nano-orchestration \
    attachmentRegistrator/cp-nano-attachment-registrator \
    agentCache/cp-nano-agent-cache \
    HttpTransactionHandler/cp-nano-http-transaction-handler \
    prometheus/cp-nano-prometheus bin/yq; do
    install -D -m 0755 "/etc/cp/$file" "/output/etc/cp/$file"
    LD_LIBRARY_PATH=/usr/lib/cpnano /lib/ld-musl-*.so.1 --list "/etc/cp/$file" 2>/dev/null |
        awk '$2 == "=>" && $3 ~ /^\/usr\/lib\// && $3 !~ /^\/usr\/lib\/cpnano\// { print $3 }' |
        while IFS= read -r dep; do cp -L "$dep" /output/opt/waf/openappsec-lib/; done
 done
cp -a /usr/lib/cpnano /output/usr/lib/
cp -a /etc/cp/certs /output/etc/cp/
for file in /etc/cp/conf/cp-nano-*-conf.json /etc/cp/conf/redis.conf /etc/cp/conf/policy.json \
    /etc/cp/conf/settings.json /etc/cp/conf/ignore-packages.txt; do
    cp "$file" /output/opt/waf/seed/
 done
cp -a /etc/cp/conf/waap /etc/cp/conf/ips /output/opt/waf/seed/
# Do not pack enrollment data, debug traces, watchdog scripts, or installers.
chmod -R a+rX /output/etc/cp /output/usr/lib /output/opt/waf

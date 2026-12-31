# Nested boot-persistence simulation image.
#
# Reproduces the production guest's runtime shape inside a single container so
# the boot-persistence path can be exercised unattended in hosted CI:
#   - systemd as PID 1 with a lingering waf-runtime user manager
#   - rootless Docker for waf-runtime (system Docker daemon disabled, as on the guest)
#   - the real waf-compose.service user unit + examples/deployment/compose.yaml
#
# The WAF runtime image itself is NOT rebuilt here; a lightweight stand-in image
# satisfies the compose stack's image reference so "compose up" can be proven to
# bring the stack up at boot. Real WAF enforcement stays covered by the E2E suite.
FROM debian:13
ENV DEBIAN_FRONTEND=noninteractive

# Base tooling + systemd + the rootless-Docker prerequisites the guest installs.
RUN apt-get update && apt-get install -y --no-install-recommends \
        systemd systemd-sysv dbus dbus-user-session libpam-systemd kmod procps \
        acl ca-certificates curl gnupg uidmap slirp4netns iptables iproute2 \
    && rm -rf /var/lib/apt/lists/*

# Docker CE + rootless extras from the official trixie repo (same source as the guest).
RUN install -d -m 0755 /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian trixie stable" \
        > /etc/apt/sources.list.d/docker.list \
    && apt-get update && apt-get install -y --no-install-recommends \
        docker-ce docker-ce-cli containerd.io docker-compose-plugin docker-ce-rootless-extras \
    && rm -rf /var/lib/apt/lists/*

# waf-runtime user with subordinate ID ranges + lingering, matching the guest.
RUN useradd -m -s /bin/bash waf-runtime \
    && usermod --add-subuids 231072-296607 --add-subgids 231072-296607 waf-runtime \
    && install -d -m 0755 /var/lib/systemd/linger \
    && touch /var/lib/systemd/linger/waf-runtime

# The guest disables the system Docker daemon; only rootless Docker runs.
RUN systemctl disable docker.service docker.socket 2>/dev/null || true

# Deployment assets: the real unit + compose template + stand-in image recipe.
COPY scripts/certificates/waf-compose.service /opt/waf/waf-compose.service
COPY examples/deployment/compose.yaml        /opt/waf/examples/deployment/compose.yaml
COPY tests/boot-sim/waf-standin.Dockerfile   /opt/waf/waf-standin.Dockerfile
COPY tests/boot-sim/boot-setup.sh            /usr/local/sbin/waf-boot-setup.sh
RUN chmod 0755 /usr/local/sbin/waf-boot-setup.sh \
    && install -d -o waf-runtime -g waf-runtime /opt/waf

# Unattended boot-time setup (rootless Docker + compose stack). Runs every boot.
COPY tests/boot-sim/waf-boot-setup.service /etc/systemd/system/waf-boot-setup.service
RUN systemctl enable waf-boot-setup.service

STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
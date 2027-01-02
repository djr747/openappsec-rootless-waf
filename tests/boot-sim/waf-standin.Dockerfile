# Lightweight stand-in for the WAF runtime image, used ONLY by the boot-persistence
# simulation. Its sole job is to satisfy the compose stack's image reference and
# stay running so "docker compose up" can be proven to bring the stack up at boot.
#
# The real, hardened WAF runtime image (docker/waf/Dockerfile) is exercised by the
# end-to-end suite; this stand-in intentionally carries no WAF logic and must not be
# mistaken for it. It runs as the compose stack's non-root user (65532) and under
# read_only, so it needs no writable rootfs and no shell.
FROM alpine:3.20
CMD ["tail", "-f", "/dev/null"]
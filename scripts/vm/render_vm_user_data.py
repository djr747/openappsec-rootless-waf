#!/usr/bin/env python3
"""Render a generic, hardened cloud-init seed for the Debian KVM example."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
from pathlib import Path


def _networks(value: str, label: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    result: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for raw in value.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            result.append(ipaddress.ip_network(raw, strict=False))
        except ValueError as exc:
            raise ValueError(f"invalid {label} network") from exc
    if not result:
        raise ValueError(f"at least one {label} network is required")
    return result


def _source_rule(network: ipaddress.IPv4Network | ipaddress.IPv6Network, port: int) -> str:
    family = "ip" if network.version == 4 else "ip6"
    return f"        {family} saddr {network} tcp dport {port} accept"


def render_user_data(ssh_key: str, password_hash: str, admin: str, ingress: str) -> str:
    ssh_key = ssh_key.strip()
    key_fields = ssh_key.split(maxsplit=2)
    supported_key_types = {
        "ssh-ed25519",
        "ssh-rsa",
        "ecdsa-sha2-nistp256",
    }
    if (
        "\n" in ssh_key
        or len(key_fields) < 2
        or key_fields[0] not in supported_key_types
        or not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", key_fields[1])
    ):
        raise ValueError("SSH public key must be a supported single-line OpenSSH public key")
    if not re.fullmatch(r"\$(?:6\$[^$\s]+\$[^$\s]+|y\$[^$\s]+\$[^$\s]+\$[^$\s]+)", password_hash):
        raise ValueError("administrator password file must contain a complete SHA-512 or yescrypt password hash")

    admin_networks = _networks(admin, "administrator source")
    ingress_networks = _networks(ingress, "ingress source")
    lines = [
        "#cloud-config",
        "hostname: waf-appliance",
        "manage_etc_hosts: true",
        "users:",
        "  - name: waf-operator",
        "    gecos: WAF operator",
        "    groups: [sudo]",
        '    sudo: "ALL=(ALL:ALL) ALL"',
        "    shell: /bin/bash",
        "    lock_passwd: false",
        f"    hashed_passwd: {json.dumps(password_hash)}",
        "    ssh_authorized_keys:",
        f"      - {json.dumps(ssh_key)}",
        "  - name: waf-runtime",
        "    gecos: WAF rootless runtime",
        "    groups: []",
        "    shell: /bin/bash",
        "    lock_passwd: true",
        "    homedir: /home/waf-runtime",
        "package_update: true",
        "package_upgrade: true",
        "packages:",
        "  - apparmor",
        "  - apparmor-utils",
        "  - acl",
        "  - ca-certificates",
        "  - certbot",
        "  - python3-certbot-dns-rfc2136",
        "  - curl",
        "  - dbus-user-session",
        "  - gnupg",
        "  - git",
        "  - nftables",
        "  - slirp4netns",
        "  - uidmap",
        "  - unattended-upgrades",
        "  - systemd-timesyncd",
        "write_files:",
        "  - path: /etc/ssh/sshd_config.d/90-waf-hardening.conf",
        "    owner: root:root",
        "    permissions: '0644'",
        "    content: |",
        "      PermitRootLogin no",
        "      PasswordAuthentication no",
        "      KbdInteractiveAuthentication no",
        "      PermitEmptyPasswords no",
        "      AuthenticationMethods publickey",
        "      AllowUsers waf-operator",
        "  - path: /etc/apt/apt.conf.d/20auto-upgrades",
        "    owner: root:root",
        "    permissions: '0644'",
        "    content: |",
        '      APT::Periodic::Update-Package-Lists "1";',
        '      APT::Periodic::Unattended-Upgrade "1";',
        "  - path: /etc/systemd/journald.conf.d/90-waf-persistent.conf",
        "    owner: root:root",
        "    permissions: '0644'",
        "    content: |",
        "      [Journal]",
        "      Storage=persistent",
        "      SystemMaxUse=200M",
        "  - path: /etc/nftables.conf",
        "    owner: root:root",
        "    permissions: '0640'",
        "    content: |",
        "      flush ruleset",
        "      table inet filter {",
        "        chain input {",
        "          type filter hook input priority filter; policy drop;",
        "          iifname lo accept",
        "          ct state established,related accept",
        "          ip protocol icmp accept",
        "          ip6 nexthdr ipv6-icmp accept",
        "          udp sport 67 udp dport 68 accept",
        "          udp sport 547 udp dport 546 accept",
    ]
    lines.extend(_source_rule(net, 22) for net in admin_networks)
    for net in ingress_networks:
        lines.append(_source_rule(net, 18080))
        lines.append(_source_rule(net, 18443))
    lines.extend(
        [
            "        }",
            "        chain forward {",
            "          type filter hook forward priority filter; policy drop;",
            "        }",
            "        chain output {",
            "          type filter hook output priority filter; policy accept;",
            "        }",
            "      }",
            "runcmd:",
            "  - [sh, -c, 'install -d -m 0755 /etc/apt/keyrings']",
            "  - [sh, -c, 'curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc']",
            "  - [sh, -c, 'chmod a+r /etc/apt/keyrings/docker.asc']",
            "  - [sh, -c, 'printf \"Types: deb\\nURIs: https://download.docker.com/linux/debian\\nSuites: trixie\\nComponents: stable\\nArchitectures: %s\\nSigned-By: /etc/apt/keyrings/docker.asc\\n\" \"$(dpkg --print-architecture)\" > /etc/apt/sources.list.d/docker.sources']",
            "  - [sh, -c, 'apt-get update']",
            "  - [sh, -c, 'DEBIAN_FRONTEND=noninteractive apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin docker-ce-rootless-extras']",
            "  - [sh, -c, 'systemctl disable --now docker.service docker.socket || true']",
            "  - [sh, -c, 'usermod --add-subuids 231072-296607 --add-subgids 231072-296607 waf-runtime']",
            "  - [sh, -c, 'loginctl enable-linger waf-runtime']",
            "  - [sh, -c, 'systemctl start user@$(id -u waf-runtime).service']",
            "  - [sh, -c, 'uid=$(id -u waf-runtime); runuser -u waf-runtime -- env HOME=/home/waf-runtime XDG_RUNTIME_DIR=/run/user/$uid DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus dockerd-rootless-setuptool.sh install']",
            "  - [sh, -c, 'uid=$(id -u waf-runtime); runuser -u waf-runtime -- env HOME=/home/waf-runtime XDG_RUNTIME_DIR=/run/user/$uid DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus systemctl --user enable --now docker.service']",
            "  - [sh, -c, 'systemctl enable --now nftables apparmor systemd-timesyncd']",
            "  - [sh, -c, 'systemctl restart ssh']",
            "  - [sh, -c, 'install -d -o waf-runtime -g waf-runtime -m 0750 /opt/waf']",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh-public-key-file", required=True, type=Path)
    parser.add_argument("--admin-password-hash-file", required=True, type=Path)
    parser.add_argument("--admin-cidrs", required=True)
    parser.add_argument("--ingress-cidrs", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    try:
        key = args.ssh_public_key_file.read_text(encoding="utf-8")
        password_hash = args.admin_password_hash_file.read_text(encoding="utf-8").strip()
        output = render_user_data(key, password_hash, args.admin_cidrs, args.ingress_cidrs)
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as seed_file:
            seed_file.write(output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

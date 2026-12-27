#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() { printf 'error: %s\n' "$*" >&2; exit 1; }
require() { command -v "$1" >/dev/null 2>&1 || fail "required command not found: $1"; }

: "${WAF_VM_NAME:=waf-appliance}"
: "${WAF_LIBVIRT_NETWORK:?Set WAF_LIBVIRT_NETWORK to the operator-created isolated KVM network.}"
: "${WAF_VM_STORAGE_DIR:?Set WAF_VM_STORAGE_DIR to the operator-selected VM storage directory.}"
: "${WAF_ADMIN_CIDRS:?Set WAF_ADMIN_CIDRS to comma-separated administrator source CIDRs.}"
: "${WAF_INGRESS_CIDRS:?Set WAF_INGRESS_CIDRS to comma-separated ingress source CIDRs.}"
: "${WAF_SSH_PUBLIC_KEY_FILE:?Set WAF_SSH_PUBLIC_KEY_FILE to a local public-key file.}"
: "${WAF_ADMIN_PASSWORD_HASH_FILE:?Set WAF_ADMIN_PASSWORD_HASH_FILE to a local SHA-512/yescrypt hash file.}"
: "${WAF_VM_MEMORY_MB:=4096}"
: "${WAF_VM_VCPUS:=2}"
: "${WAF_VM_DISK_SIZE:=24G}"

[[ $WAF_VM_NAME =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}$ ]] || fail 'invalid VM name'
[[ -r $WAF_SSH_PUBLIC_KEY_FILE ]] || fail 'SSH public-key file is not readable'
[[ -r $WAF_ADMIN_PASSWORD_HASH_FILE ]] || fail 'administrator password-hash file is not readable'
[[ -d $WAF_VM_STORAGE_DIR && -w $WAF_VM_STORAGE_DIR ]] || fail 'VM storage directory must already exist and be writable'

for binary in curl sha512sum qemu-img virt-install virsh cloud-localds python3; do require "$binary"; done

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
disk="$WAF_VM_STORAGE_DIR/$WAF_VM_NAME.qcow2"
seed="$WAF_VM_STORAGE_DIR/$WAF_VM_NAME-cloud-init.iso"
[[ ! -e $disk && ! -e $seed ]] || fail 'VM disk or cloud-init seed already exists; refusing to overwrite'
virsh net-info "$WAF_LIBVIRT_NETWORK" >/dev/null 2>&1 || fail 'operator-selected libvirt network does not exist or is inaccessible'

work_parent=${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/tmp}
mkdir -p "$work_parent"
work=$(mktemp -d "$work_parent/waf-kvm-build.XXXXXXXX")
cleanup() { rm -rf -- "$work"; }
trap cleanup EXIT

image="$work/debian-13-genericcloud-amd64.qcow2"
image_url='https://cloud.debian.org/images/cloud/trixie/latest/debian-13-genericcloud-amd64.qcow2'
expected_sha512='95353a3ba8480eb3560ccbb6cff82738d9d0fb066cc30fff9ce8d6978468f8cb82d5b935b8f150d3f481f33dba62be6b2236e7a79111e33569762269867a2e42'
curl --fail --silent --show-error --location "$image_url" --output "$image"
printf '%s  %s\n' "$expected_sha512" "$image" | sha512sum --check --status || fail 'Debian cloud image checksum mismatch; do not boot it'

python3 "$repo_root/scripts/vm/render_vm_user_data.py" \
    --ssh-public-key-file "$WAF_SSH_PUBLIC_KEY_FILE" \
    --admin-password-hash-file "$WAF_ADMIN_PASSWORD_HASH_FILE" \
    --admin-cidrs "$WAF_ADMIN_CIDRS" \
    --ingress-cidrs "$WAF_INGRESS_CIDRS" \
    --output "$work/user-data.yaml"
printf 'instance-id: %s\nlocal-hostname: waf-appliance\n' "$WAF_VM_NAME" >"$work/meta-data.yaml"

qemu-img convert -p -O qcow2 "$image" "$disk"
qemu-img resize "$disk" "$WAF_VM_DISK_SIZE"
cloud-localds "$seed" "$work/user-data.yaml" "$work/meta-data.yaml"
chmod 0600 "$disk" "$seed"

virt-install \
    --connect qemu:///system \
    --name "$WAF_VM_NAME" \
    --memory "$WAF_VM_MEMORY_MB" \
    --vcpus "$WAF_VM_VCPUS" \
    --osinfo name=debian13 \
    --import \
    --disk "path=$disk,format=qcow2,bus=virtio" \
    --disk "path=$seed,device=cdrom" \
    --network "network=$WAF_LIBVIRT_NETWORK,model=virtio" \
    --graphics none \
    --console pty,target_type=serial \
    --autostart \
    --noautoconsole

printf 'Created VM %s using a checksum-verified Debian 13 cloud image.\n' "$WAF_VM_NAME"
printf 'Cloud-init seed is retained at %s with mode 0600; remove it after first-boot validation.\n' "$seed"
printf 'The image build does not modify the selected libvirt network or host firewall.\n'

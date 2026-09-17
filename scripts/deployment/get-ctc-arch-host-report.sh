#!/usr/bin/env sh
# Read-only readiness report for a candidate CTC ARCH company host (Linux).
# Changes nothing, installs nothing, prints no secrets. Run with sudo for full
# firewall/disk-encryption detail. Review before sharing (hostnames, IPs, MACs).
set -u

section() { printf '\n== %s\n' "$1"; }
try() { "$@" 2>/dev/null || echo "unavailable"; }

section "host"
echo "collected_at: $(date -Is)"
echo "hostname: $(hostname -f 2>/dev/null || hostname)"
echo "os: $(. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME")"
echo "kernel: $(uname -r)"
echo "uptime: $(uptime -p 2>/dev/null)"
echo "timezone: $(try timedatectl show -p Timezone --value)"
echo "cpu: $(nproc) threads, $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2-)"
echo "memory: $(free -h | awk '/Mem:/ {print $2}')"
echo "running_as_root: $([ "$(id -u)" = 0 ] && echo yes || echo no)"

section "disks"
df -hT -x tmpfs -x devtmpfs -x overlay 2>/dev/null
echo "encrypted block devices (LUKS):"; try lsblk -o NAME,TYPE,FSTYPE,MOUNTPOINT | grep -i crypt || echo "none detected"

section "network"
ip -4 -brief address 2>/dev/null
ip route show default 2>/dev/null
echo "dns:"; try resolvectl status | grep -E 'DNS Servers|DNS Domain' || grep -E '^(nameserver|search)' /etc/resolv.conf
echo "dhcp leases (if DHCP):"; try ls /var/lib/dhcp /var/lib/NetworkManager 2>/dev/null
try nmcli -t -f NAME,DEVICE,TYPE connection show --active
echo "links (MAC):"; ip -brief link 2>/dev/null

section "firewall"
try ufw status verbose
try firewall-cmd --state
try nft list ruleset | head -40

section "ports 80/443 in use"
try ss -ltnp | awk 'NR==1 || /:80 |:443 /'

section "software"
echo "docker: $(try docker version --format '{{.Server.Version}} ({{.Server.Os}}/{{.Server.Arch}})')"
echo "docker compose: $(try docker compose version --short)"
echo "docker service enabled at boot: $(try systemctl is-enabled docker)"
echo "git: $(try git --version)"
echo "pwsh: $(try pwsh -NoProfile -Command '$PSVersionTable.PSVersion.ToString()')"
echo "python3: $(try python3 --version)"

section "existing CTC ARCH resources"
try docker ps -a --format '{{.Names}}' | grep -E 'ctc|open-webui|litellm' || echo "none"
try docker volume ls --format '{{.Name}}' | grep -E 'ctc|open-webui' || echo "none"

section "internet egress (TCP 443)"
for target in api.openai.com openrouter.ai ghcr.io; do
  if timeout 5 sh -c "exec 3<>/dev/tcp/$target/443" 2>/dev/null || timeout 5 bash -c "exec 3<>/dev/tcp/$target/443" 2>/dev/null; then
    echo "$target: reachable"
  else
    echo "$target: NOT reachable (or no bash /dev/tcp support)"
  fi
done

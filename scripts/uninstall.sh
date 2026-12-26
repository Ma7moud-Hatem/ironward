#!/bin/bash
set -euo pipefail

if [ "$EUID" -ne 0 ]; then
  echo "Run with sudo: sudo ./scripts/uninstall.sh"
  exit 1
fi

DESKTOP_USER="${SUDO_USER:-$(logname 2>/dev/null || echo root)}"
DESKTOP_HOME="$(getent passwd "$DESKTOP_USER" | cut -d: -f6)"

systemctl disable --now ironward.service 2>/dev/null || true
rm -f /etc/systemd/system/ironward.service
systemctl daemon-reload

# Clean Ironward fenced block from /etc/hosts cleanly
python3 - <<'PY'
import sys
sys.path.insert(0, "/opt/ironward")
try:
    from daemon.enforcement import write_hosts_atomic, teardown_iptables, flush_dns_cache
    write_hosts_atomic([], "/etc/hosts")
    teardown_iptables()
    flush_dns_cache()
except Exception as exc:
    print("Cleanup warning:", exc)
PY

rm -f /etc/opt/chrome/policies/managed/ironward.json
rm -f /etc/opt/chrome/native-messaging-hosts/com.ironward.host.json
rm -f /usr/lib/mozilla/native-messaging-hosts/com.ironward.host.json
rm -f /usr/local/bin/ironward
rm -f "$DESKTOP_HOME/.local/share/applications/ironward.desktop"
rm -f "$DESKTOP_HOME/.config/autostart/ironward-tray.desktop"
rm -rf /opt/ironward

echo "Ironward removed cleanly. Data kept in /var/lib/ironward (delete manually if desired)."
echo "Legacy /usr/local/bin/{block,unblock}-* scripts were never modified."

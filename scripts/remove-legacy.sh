#!/bin/bash
set -euo pipefail

if [ "$EUID" -ne 0 ]; then
  echo "Run with sudo: sudo ./scripts/remove-legacy.sh"
  exit 1
fi

BACKUP_DIR="/var/lib/ironward/legacy-backup/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

echo "==> 1. Backing up /etc/hosts and legacy scripts to $BACKUP_DIR"
cp -a /etc/hosts "$BACKUP_DIR/hosts.bak"
for name in block-fb unblock-fb block-tiktok unblock-tiktok block-youtube unblock-youtube; do
  if [ -f "/usr/local/bin/$name" ]; then
    cp -a "/usr/local/bin/$name" "$BACKUP_DIR/$name.bak"
  fi
done

echo "==> 2. Stopping any running legacy block/unblock processes"
pkill -f '/usr/local/bin/(un)?block-(fb|tiktok|youtube)' 2>/dev/null || true

echo "==> 3. Removing old unmanaged fb/tiktok/youtube lines from /etc/hosts (preserving Ironward block & all else)"
python3 - <<'PY'
import os, re, tempfile

BEGIN = "# BEGIN IRONWARD MANAGED BLOCK"
END = "# END IRONWARD MANAGED BLOCK"
OLD_DOMAINS = (
    "facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com",
    "tiktok.com", "www.tiktok.com", "m.tiktok.com",
    "youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be",
)

with open("/etc/hosts", "r", encoding="utf-8", errors="replace") as f:
    lines = f.read().splitlines()

out = []
in_iw = False
removed = 0
for line in lines:
    s = line.strip()
    if s == BEGIN:
        in_iw = True
        out.append(line)
        continue
    if s == END:
        in_iw = False
        out.append(line)
        continue
    if not in_iw and s and not s.startswith("#"):
        parts = s.split()
        if len(parts) >= 2 and parts[0] in ("127.0.0.1", "0.0.0.0", "::1") and parts[1].lower() in OLD_DOMAINS:
            removed += 1
            continue
    out.append(line)

new_text = "\n".join(out) + "\n"
fd, tmp = tempfile.mkstemp(prefix=".hosts-clean-", dir="/etc")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(new_text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, "/etc/hosts")
finally:
    if os.path.exists(tmp):
        os.unlink(tmp)
print(f"    Removed {removed} stale unmanaged host line(s).")
PY

echo "==> 4. Removing legacy /usr/local/bin/{block,unblock}-{fb,tiktok,youtube} scripts (backed up above)"
rm -f /usr/local/bin/block-fb /usr/local/bin/unblock-fb \
      /usr/local/bin/block-tiktok /usr/local/bin/unblock-tiktok \
      /usr/local/bin/block-youtube /usr/local/bin/unblock-youtube

echo "==> 5. Flushing DNS cache & reconciling Ironward"
systemd-resolve --flush-caches 2>/dev/null || resolvectl flush-caches 2>/dev/null || true
systemctl restart ironward.service

echo ""
echo "==> Done! Legacy terminal blocker fully stopped and cleaned."
echo "    Backups saved in: $BACKUP_DIR"
echo "    Check /etc/hosts: cat /etc/hosts"
echo "    Check Ironward:   ironward diag"

#!/bin/bash
set -euo pipefail

if [ "$EUID" -ne 0 ]; then
  echo "Run with sudo: sudo ./scripts/install.sh"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DESKTOP_USER="${SUDO_USER:-$(logname 2>/dev/null || echo root)}"
DESKTOP_HOME="$(getent passwd "$DESKTOP_USER" | cut -d: -f6)"
INSTALL_DIR="/opt/ironward"

echo "==> Installing Ironward for user: $DESKTOP_USER ($DESKTOP_HOME)"
echo "    Note: existing /usr/local/bin/{block,unblock}-* scripts are LEFT COMPLETELY UNTOUCHED."

# 1. Verify UI production build exists
if [ ! -f "$REPO_DIR/ui/dist/index.html" ]; then
  echo "==> Building React UI bundle..."
  sudo -u "$DESKTOP_USER" bash -c "cd '$REPO_DIR/ui' && npm run build"
fi

# 2. Backup /etc/hosts and existing Firefox policy (never touch legacy scripts)
BACKUP_DIR="/var/lib/ironward/backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
cp -a /etc/hosts "$BACKUP_DIR/hosts.bak"
[ -f /etc/firefox/policies/policies.json ] && cp -a /etc/firefox/policies/policies.json "$BACKUP_DIR/firefox-policies.json.bak" || true
[ -f /etc/opt/chrome/policies/managed/ironward.json ] && cp -a /etc/opt/chrome/policies/managed/ironward.json "$BACKUP_DIR/chrome-ironward.json.bak" || true
chmod 700 /var/lib/ironward "$BACKUP_DIR"

# 3. Install runtime files into root-owned /opt/ironward (anti-tamper)
mkdir -p "$INSTALL_DIR"
rm -rf "$INSTALL_DIR/daemon" "$INSTALL_DIR/cli" "$INSTALL_DIR/native-host" "$INSTALL_DIR/tray" "$INSTALL_DIR/extension" "$INSTALL_DIR/ui"
cp -r "$REPO_DIR/daemon" "$INSTALL_DIR/daemon"
cp -r "$REPO_DIR/cli" "$INSTALL_DIR/cli"
cp -r "$REPO_DIR/native-host" "$INSTALL_DIR/native-host"
cp -r "$REPO_DIR/tray" "$INSTALL_DIR/tray"
cp -r "$REPO_DIR/extension" "$INSTALL_DIR/extension"
mkdir -p "$INSTALL_DIR/ui"
cp -r "$REPO_DIR/ui/dist" "$INSTALL_DIR/ui/dist"

chmod 755 "$INSTALL_DIR/daemon/ironward_daemon.py" "$INSTALL_DIR/cli/ironward" \
          "$INSTALL_DIR/native-host/ironward_native_host.py" "$INSTALL_DIR/tray/ironward_tray.py"
ln -sf "$INSTALL_DIR/cli/ironward" /usr/local/bin/ironward

# 4. Compute deterministic Chrome extension ID for unpacked path OR allow wildcard developer loading
# Note: user updates allowed_origins in Chrome manifest after loading unpacked once if needed.
CHROME_EXT_DIR="$DESKTOP_HOME/.local/share/ironward/chrome-extension"
mkdir -p "$CHROME_EXT_DIR"
cp -r "$INSTALL_DIR/extension/chrome/"* "$CHROME_EXT_DIR/"
chown -R "$DESKTOP_USER:$DESKTOP_USER" "$DESKTOP_HOME/.local/share/ironward"

# 5. Native Messaging manifests (preserve existing real Chrome extension ID if already configured)
mkdir -p /etc/opt/chrome/native-messaging-hosts /usr/lib/mozilla/native-messaging-hosts
EXISTING_CHROME_ID="IRONWARD_CHROME_EXT_ID"
if [ -f /etc/opt/chrome/native-messaging-hosts/com.ironward.host.json ]; then
  FOUND_ID="$(grep -oE 'chrome-extension://[a-p]{32}/' /etc/opt/chrome/native-messaging-hosts/com.ironward.host.json | head -n 1 | cut -d/ -f3 || true)"
  if [ -n "$FOUND_ID" ]; then
    EXISTING_CHROME_ID="$FOUND_ID"
  fi
fi
cat > /etc/opt/chrome/native-messaging-hosts/com.ironward.host.json <<EOF
{
  "name": "com.ironward.host",
  "description": "Ironward exact-second blocker native messaging bridge",
  "path": "/opt/ironward/native-host/ironward_native_host.py",
  "type": "stdio",
  "allowed_origins": [
    "chrome-extension://${EXISTING_CHROME_ID}/"
  ]
}
EOF
cat > /usr/lib/mozilla/native-messaging-hosts/com.ironward.host.json <<EOF
{
  "name": "com.ironward.host",
  "description": "Ironward exact-second blocker native messaging bridge",
  "path": "/opt/ironward/native-host/ironward_native_host.py",
  "type": "stdio",
  "allowed_extensions": [
    "ironward@local"
  ]
}
EOF
chmod 644 /etc/opt/chrome/native-messaging-hosts/com.ironward.host.json /usr/lib/mozilla/native-messaging-hosts/com.ironward.host.json

# 6. Install systemd service with desktop user injected (always restart so code & DB migrations take effect!)
sed "s/__IRONWARD_USER__/$DESKTOP_USER/" "$SCRIPT_DIR/ironward.service" > /etc/systemd/system/ironward.service
systemctl daemon-reload
systemctl enable ironward.service
systemctl restart ironward.service

# 7. Desktop launcher & tray autostart
mkdir -p "$DESKTOP_HOME/.local/share/applications" "$DESKTOP_HOME/.config/autostart"
cp "$SCRIPT_DIR/ironward.desktop" "$DESKTOP_HOME/.local/share/applications/ironward.desktop"
cp "$SCRIPT_DIR/ironward-tray.desktop" "$DESKTOP_HOME/.config/autostart/ironward-tray.desktop"
chown "$DESKTOP_USER:$DESKTOP_USER" \
  "$DESKTOP_HOME/.local/share/applications/ironward.desktop" \
  "$DESKTOP_HOME/.config/autostart/ironward-tray.desktop"

echo ""
echo "==> Ironward installed and daemon running!"
echo "    Launch UI:  ironward ui  (or search 'Ironward' in Applications)"
echo "    CLI check:  ironward diag"
echo "    Backups:    $BACKUP_DIR"
echo ""
echo "    One-time browser extension setup:"
echo "    1. Chrome:  open chrome://extensions -> enable Developer mode -> Load unpacked:"
echo "                $CHROME_EXT_DIR"
echo "                Enable 'Allow in Incognito', copy the Extension ID, then run:"
echo "                sudo sed -i 's/IRONWARD_CHROME_EXT_ID/<YOUR_ID>/' /etc/opt/chrome/native-messaging-hosts/com.ironward.host.json"
echo "    2. Firefox: open about:debugging#/runtime/this-firefox -> Load Temporary Add-on:"
echo "                /opt/ironward/extension/firefox/manifest.json"
echo ""

#!/usr/bin/env python3
"""Ultra-lightweight GTK3 AppIndicator3 tray + desktop notifications + subtle audio cue."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AppIndicator3", "0.1")
gi.require_version("Notify", "0.7")
from gi.repository import AppIndicator3, GLib, Gtk, Notify


SOCKET_PATH = os.environ.get("IRONWARD_SOCKET", "/run/ironward/daemon.sock")
CLI_BIN = "/opt/ironward/cli/ironward" if os.path.isfile("/opt/ironward/cli/ironward") else os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cli", "ironward"
)


def _write_icon_svgs(icon_dir: str) -> Dict[str, str]:
    templates = {
        "guarded": ("#1FB981", "#0F1216"),
        "unlocked": ("#F0A020", "#0F1216"),
        "strict": ("#E5484D", "#0F1216"),
        "offline": ("#636E7E", "#0F1216"),
    }
    paths: Dict[str, str] = {}
    for name, (accent, bg) in templates.items():
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 128 128" fill="none">
  <path d="M40 16 H88 L112 40 V88 L88 112 H40 L16 88 V40 Z" fill="{bg}" stroke="{accent}" stroke-width="8"/>
  <path d="M40 34 V94" stroke="#E6ECF5" stroke-width="11" stroke-linecap="square"/>
  <path d="M88 34 V94" stroke="#E6ECF5" stroke-width="11" stroke-linecap="square"/>
  <path d="M40 50 L64 78 L88 50" stroke="{accent}" stroke-width="10" stroke-linecap="square" stroke-linejoin="miter"/>
  <rect x="26" y="59" width="76" height="12" rx="2.5" fill="#F0A83A"/>
</svg>"""
        p = os.path.join(icon_dir, f"ironward-{name}.svg")
        with open(p, "w", encoding="utf-8") as f:
            f.write(svg)
        paths[name] = p
    return paths


def fmt_mmss(secs: int) -> str:
    secs = max(0, int(secs))
    m, s = divmod(secs, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}h{m:02d}m"
    return f"{m:02d}:{s:02d}"


def play_system_chime(kind: str = "lock") -> None:
    def _run() -> None:
        if shutil.which("canberra-gtk-play"):
            sound_id = "bell" if kind == "warn" else "complete"
            subprocess.run(
                ["canberra-gtk-play", "-i", sound_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    threading.Thread(target=_run, daemon=True).start()


def ipc_request(method: str, path: str, body: Dict[str, Any] = None) -> None:
    def _send() -> None:
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(4)
            s.connect(SOCKET_PATH)
            s.sendall((json.dumps({"method": method, "path": path, "body": body or {}}) + "\n").encode("utf-8"))
            s.recv(4096)
            s.close()
        except OSError:
            pass
    threading.Thread(target=_send, daemon=True).start()


class IronwardTray:
    def __init__(self) -> None:
        Notify.init("Ironward")
        self.icon_dir = tempfile.mkdtemp(prefix="ironward-icons-")
        self.icons = _write_icon_svgs(self.icon_dir)
        self.state: Dict[str, Any] = {}
        self.connected = False

        self.indicator = AppIndicator3.Indicator.new(
            "ironward-tray",
            self.icons["offline"],
            AppIndicator3.IndicatorCategory.SYSTEM_SERVICES,
        )
        self.indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)
        self.indicator.set_title("Ironward")
        self._rebuild_menu()

        threading.Thread(target=self._daemon_listener, daemon=True).start()
        GLib.timeout_add(1000, self._tick_label)
        GLib.timeout_add(20000, self._send_heartbeat)

    def _notify(self, title: str, body: str, urgency: int = Notify.Urgency.NORMAL) -> None:
        settings = self.state.get("settings", {}).get("notifications", {})
        if not settings.get("enabled", True):
            return
        n = Notify.Notification.new(title, body, self.icons["guarded"])
        n.set_urgency(urgency)
        try:
            n.show()
        except Exception:
            pass

    def _send_heartbeat(self) -> bool:
        ipc_request("POST", "/api/heartbeat", {"client": "tray"})
        return True

    def _daemon_listener(self) -> None:
        while True:
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.connect(SOCKET_PATH)
                sock.sendall(b'{"action":"subscribe","client":"tray"}\n')
                self.connected = True
                buf = b""
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        if not line.strip():
                            continue
                        try:
                            msg = json.loads(line.decode("utf-8"))
                            GLib.idle_add(self._handle_event, msg)
                        except Exception:
                            pass
            except OSError:
                self.connected = False
                GLib.idle_add(self._set_offline)
            time.sleep(2.0)

    def _set_offline(self) -> bool:
        self.indicator.set_icon_full(self.icons["offline"], "Daemon offline")
        self.indicator.set_label("offline", "")
        return False

    def _handle_event(self, msg: Dict[str, Any]) -> bool:
        mtype = msg.get("type")
        payload = msg.get("payload") or {}
        if mtype == "STATE":
            self.state = payload
            self._rebuild_menu()
            self._tick_label()
        elif mtype == "WARN_LOCK":
            label = payload.get("label", "Site")
            rem = payload.get("remaining_secs", 10)
            self._notify(f"Ironward — Locking in {rem}s", f"{label} will close at 00:00.", Notify.Urgency.NORMAL)
            if self.state.get("settings", {}).get("audio", {}).get("alert_sound", True):
                play_system_chime("warn")
        elif mtype == "LOCK_NOW":
            labels = ", ".join(payload.get("labels", [])) or "Target"
            if self.state.get("settings", {}).get("notifications", {}).get("on_lock", True):
                self._notify("Ironward — Locked", f"{labels} closed and sealed.", Notify.Urgency.LOW)
            if self.state.get("settings", {}).get("audio", {}).get("alert_sound", True):
                play_system_chime("lock")
        elif mtype == "UNLOCKED":
            if self.state.get("settings", {}).get("notifications", {}).get("on_unlock", True):
                dur = fmt_mmss(int(payload.get("duration_secs", 60)))
                self._notify("Ironward — Timed Unlock", f"{payload.get('label', '')} open for {dur}.", Notify.Urgency.LOW)
        return False

    def _tick_label(self) -> bool:
        if not self.connected or not self.state:
            return True
        now_ms = int(time.time() * 1000)
        unlocks = [u for u in self.state.get("active_unlocks", []) if u["expires_at_ms"] > now_ms]
        strict_locks = [s for s in self.state.get("strict_locks", []) if s["expires_at_ms"] > now_ms]
        if unlocks:
            soonest = min(unlocks, key=lambda x: x["expires_at_ms"])
            rem = (soonest["expires_at_ms"] - now_ms) // 1000
            self.indicator.set_icon_full(self.icons["unlocked"], "Unlocked")
            short_lbl = soonest["label"][:8]
            self.indicator.set_label(f"{short_lbl} {fmt_mmss(rem)}", "")
        elif strict_locks:
            soonest = min(strict_locks, key=lambda x: x["expires_at_ms"])
            rem = (soonest["expires_at_ms"] - now_ms) // 1000
            self.indicator.set_icon_full(self.icons["strict"], "Strict Lock")
            self.indicator.set_label(f"STRICT {fmt_mmss(rem)}", "")
        else:
            self.indicator.set_icon_full(self.icons["guarded"], "All guarded")
            self.indicator.set_label("", "")
        return True

    def _rebuild_menu(self) -> None:
        menu = Gtk.Menu()

        open_item = Gtk.MenuItem(label="Open Ironward Dashboard")
        open_item.connect("activate", lambda _: subprocess.Popen([CLI_BIN, "ui"], start_new_session=True))
        menu.append(open_item)

        menu.append(Gtk.SeparatorMenuItem())

        now_ms = int(time.time() * 1000)
        unlocks: List[Dict[str, Any]] = [u for u in self.state.get("active_unlocks", []) if u["expires_at_ms"] > now_ms]
        if unlocks:
            for u in unlocks:
                rem = fmt_mmss((u["expires_at_ms"] - now_ms) // 1000)
                item = Gtk.MenuItem(label=f"Lock {u['label']} Now ({rem})")
                uid = u["id"]
                item.connect("activate", lambda _, target=uid: ipc_request("POST", "/api/lock", {"unlock_id": target}))
                menu.append(item)
            menu.append(Gtk.SeparatorMenuItem())
        else:
            s = self.state.get("summary", {})
            info = Gtk.MenuItem(label=f"All Guarded · {s.get('layers_live', 0)}/{s.get('layers_total', 6)} layers live")
            info.set_sensitive(False)
            menu.append(info)

        panic_item = Gtk.MenuItem(label="Panic Lock All Now")
        panic_item.connect("activate", lambda _: ipc_request("POST", "/api/panic"))
        menu.append(panic_item)

        strict_1h = Gtk.MenuItem(label="Start Strict Focus (1 hour)")
        strict_1h.connect("activate", lambda _: ipc_request("POST", "/api/strict-lock", {
            "label": "Tray Strict Focus",
            "duration_secs": 3600,
            "group_ids": [],
            "lock_settings": True,
        }))
        menu.append(strict_1h)

        menu.append(Gtk.SeparatorMenuItem())

        quit_item = Gtk.MenuItem(label="Hide Tray Icon (Daemon Keeps Running)")
        quit_item.connect("activate", lambda _: Gtk.main_quit())
        menu.append(quit_item)

        menu.show_all()
        self.indicator.set_menu(menu)


def main() -> None:
    IronwardTray()
    Gtk.main()


if __name__ == "__main__":
    main()

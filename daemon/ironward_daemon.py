#!/usr/bin/env python3
"""Ironward root asyncio daemon: exact-to-the-second blocking, API, WS, and Unix socket."""

import argparse
import asyncio
import datetime
import grp
import json
import mimetypes
import os
import pwd
import secrets
import shutil
import signal
import socket
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlparse

# Allow running directly as script (python3 /opt/ironward/daemon/ironward_daemon.py)
if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from daemon import (
    CHROME_NM_PATH,
    DEFAULT_DB_PATH,
    DEFAULT_HOSTS_PATH,
    DEFAULT_HTTP_HOST,
    DEFAULT_HTTP_PORT,
    DEFAULT_SOCKET_PATH,
    DEFAULT_TOKEN_PATH,
    DEFAULT_UI_DIR,
    FIREFOX_NM_PATH,
    GROUP_COLORS,
    HOSTS_BEGIN,
    HOSTS_END,
    VERSION,
)
from daemon.db import IronwardDB, now_ms
from daemon.enforcement import (
    expand_domains,
    flush_dns_cache,
    kill_matching_processes,
    kill_sockets_for_ips,
    list_user_processes,
    read_hosts_block,
    resolve_domain_ips,
    sync_iptables_rules,
    write_hosts_atomic,
)
from daemon.legacy_import import (
    SCHEDULE_WEAKEN_OATH,
    SETTINGS_WEAKEN_OATH,
    inspect_legacy_scripts,
)
from daemon.matcher import validate_rule_pattern
from daemon.oath import OathChallengeManager
from daemon.policies import sync_browser_policies, verify_browser_policies
from daemon.quotes import select_feedback_message
from daemon.scheduler import (
    compute_effective_rules,
    evaluate_strict_state,
    get_active_schedules,
    is_settings_strict_locked,
    next_schedule_summary,
)
from daemon.ws_http import (
    encode_ws_frame,
    format_http_response,
    make_ws_accept,
    parse_cookies,
    read_http_request,
    read_ws_frame,
)


def _detect_desktop_user() -> str:
    return os.environ.get("IRONWARD_USER") or os.environ.get("SUDO_USER") or "root"


class IronwardDaemon:
    def __init__(
        self,
        db_path: str = DEFAULT_DB_PATH,
        hosts_path: str = DEFAULT_HOSTS_PATH,
        ui_dir: str = DEFAULT_UI_DIR,
        http_host: str = DEFAULT_HTTP_HOST,
        http_port: int = DEFAULT_HTTP_PORT,
        socket_path: str = DEFAULT_SOCKET_PATH,
        token_path: str = DEFAULT_TOKEN_PATH,
        manage_os: bool = True,
    ) -> None:
        self.db = IronwardDB(db_path)
        self.oath = OathChallengeManager()
        self.hosts_path = hosts_path
        self.ui_dir = ui_dir
        self.http_host = http_host
        self.http_port = http_port
        self.socket_path = socket_path
        self.token_path = token_path
        self.manage_os = manage_os
        self.desktop_user = _detect_desktop_user()

        self.token = self._load_or_create_token()
        self.ws_clients: Set[asyncio.StreamWriter] = set()
        self.ipc_subscribers: Set[asyncio.StreamWriter] = set()
        self.client_heartbeats: Dict[str, int] = {}  # {"chrome": ts_ms, "firefox": ts_ms, "tray": ts_ms}
        self._wake_event = asyncio.Event()
        self._running = True
        self._last_ip_refresh_ms = 0
        self._last_proc_check_ms = 0
        self._last_policy_sync_sig = ""
        self._current_quote: Optional[Dict[str, str]] = None
        self._last_quote_ts_ms = 0
        self._last_schedule_sig = ""

    def _load_or_create_token(self) -> str:
        token = secrets.token_urlsafe(32)
        parent = os.path.dirname(self.token_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self.token_path, "w", encoding="utf-8") as f:
            f.write(token + "\n")
        os.chmod(self.token_path, 0o600)
        if self.manage_os:
            try:
                pw = pwd.getpwnam(self.desktop_user)
                os.chown(self.token_path, pw.pw_uid, pw.pw_gid)
            except (KeyError, PermissionError):
                pass
        return token

    # ---------- State & Enforcement ----------
    def get_feedback(self, force_rotate: bool = False) -> Dict[str, str]:
        ts = now_ms()
        if not force_rotate and self._current_quote and (ts - self._last_quote_ts_ms < 180000):
            return self._current_quote
        settings = self.db.get_settings()
        insights = self.db.get_insights()
        strict_locks = self.db.list_strict_locks(active_only=True)
        schedules = self.db.list_schedules()
        strict_active = bool(strict_locks) or any(s.get("strict") for s in get_active_schedules(schedules))
        insights["strict_active"] = strict_active
        recent = settings.get("feedback", {}).get("recent_quotes", [])
        chosen = select_feedback_message(
            stats=insights,
            quotes=self.db.list_quotes(),
            recent_texts=recent,
            dynamic_enabled=bool(settings.get("feedback", {}).get("dynamic_enabled", True)),
            force_rotate=force_rotate,
        )
        new_recent = ([chosen["text"]] + [x for x in recent if x != chosen["text"]])[:10]
        self.db.update_settings({"feedback": {"recent_quotes": new_recent}})
        self._current_quote = chosen
        self._last_quote_ts_ms = ts
        return chosen

    def build_public_state(self) -> Dict[str, Any]:
        ts = now_ms()
        dt = datetime.datetime.now()
        groups = self.db.list_groups()
        unlocks = self.db.list_active_unlocks()
        schedules = self.db.list_schedules()
        strict_locks = self.db.list_strict_locks(active_only=True)
        settings = self.db.get_settings()
        insights = self.db.get_insights()

        eff = compute_effective_rules(groups, unlocks, ts)
        lock_settings_active, lock_settings_reason = is_settings_strict_locked(
            strict_locks, schedules, bool(settings.get("strict", {}).get("lock_settings_during_strict", True)), ts, dt
        )

        # Annotate groups with live status
        group_views = []
        for g in groups:
            is_strict, strict_reason = evaluate_strict_state(
                g["id"], g["strict_only"], schedules, strict_locks, ts, dt
            )
            g_unlocks = [u for u in unlocks if u["group_id"] == g["id"] and u["expires_at_ms"] > ts]
            enabled_rules = [r for r in g["rules"] if r["enabled"]]
            last_lock = self.db.get_last_lock_ts_for_group(g["id"])
            cooldown_rem = 0
            if g["cooldown_secs"] > 0 and last_lock:
                rem = int(g["cooldown_secs"] - (ts - last_lock) // 1000)
                cooldown_rem = max(0, rem)
            group_views.append({
                **g,
                "color_hex": GROUP_COLORS.get(g["color"], "#3B82F6"),
                "enabled_count": len(enabled_rules),
                "total_count": len(g["rules"]),
                "is_unlocked": len(g_unlocks) > 0,
                "unlocked_count": len(g_unlocks),
                "is_strict": is_strict,
                "strict_reason": strict_reason,
                "cooldown_remaining_secs": cooldown_rem,
                "schedule_summary": next_schedule_summary(g["id"], schedules, dt),
            })

        diag = self.run_diagnostics_light()
        live_layers = sum(1 for item in diag["layers"] if item["ok"])
        total_layers = len(diag["layers"])

        return {
            "version": VERSION,
            "server_now_ms": ts,
            "groups": group_views,
            "active_unlocks": [u for u in unlocks if u["expires_at_ms"] > ts],
            "schedules": schedules,
            "strict_locks": strict_locks,
            "settings_locked": lock_settings_active,
            "settings_locked_reason": lock_settings_reason,
            "effective_browser_rules": eff["browser_rules"],
            "effective_blocked_domains": eff["blocked_domains"],
            "effective_blocked_apps": eff["blocked_apps"],
            "settings": settings,
            "feedback": self.get_feedback(force_rotate=False),
            "summary": {
                "current_streak_secs": insights["current_streak_secs"],
                "longest_streak_secs": insights["longest_streak_secs"],
                "blocked_today": insights["blocked_today"],
                "unlocks_today": insights["unlocks_today"],
                "unlocked_secs_today": insights["unlocked_secs_today"],
                "last_unlock_secs": insights["last_unlock_secs"],
                "last_lock_drift_ms": insights["last_lock_drift_ms"],
                "layers_live": live_layers,
                "layers_total": total_layers,
            },
            "connections": {
                "chrome": self._conn_live("chrome", ts),
                "firefox": self._conn_live("firefox", ts),
                "tray": self._conn_live("tray", ts),
            },
        }

    def _conn_live(self, name: str, ts_ms: int) -> bool:
        last = self.client_heartbeats.get(name, 0)
        return (ts_ms - last) < 45000

    def run_diagnostics_light(self) -> Dict[str, Any]:
        ts = now_ms()
        settings = self.db.get_settings()
        layers_cfg = settings.get("layers", {})
        hosts_domains = read_hosts_block(self.hosts_path)
        hosts_has_marker = False
        if os.path.isfile(self.hosts_path):
            try:
                with open(self.hosts_path, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                hosts_has_marker = (HOSTS_BEGIN in txt and HOSTS_END in txt) or not self._has_any_blocked_domains()
            except OSError:
                hosts_has_marker = False

        pol = verify_browser_policies()
        ss_ok = shutil.which("ss") is not None and (os.geteuid() == 0 or not self.manage_os)
        resolved_ok = shutil.which("systemd-resolve") is not None or shutil.which("resolvectl") is not None
        ext_ok = self._conn_live("chrome", ts) or self._conn_live("firefox", ts)
        chrome_nm_ok = os.path.isfile(CHROME_NM_PATH)
        ff_nm_ok = os.path.isfile(FIREFOX_NM_PATH)

        layers = [
            {
                "id": "hosts",
                "name": "/etc/hosts Guard",
                "enabled": bool(layers_cfg.get("hosts", True)),
                "ok": hosts_has_marker if layers_cfg.get("hosts", True) else True,
                "detail": f"{len(hosts_domains)} entries (IPv4 + IPv6)" if hosts_has_marker else "Managed block missing",
            },
            {
                "id": "dns_flush",
                "name": "DNS Cache Flush",
                "enabled": bool(layers_cfg.get("dns_flush", True)),
                "ok": resolved_ok,
                "detail": "systemd-resolved active" if resolved_ok else "No flush binary found",
            },
            {
                "id": "socket_kill",
                "name": "Socket Kill (ss -K)",
                "enabled": bool(layers_cfg.get("socket_kill", True)),
                "ok": ss_ok,
                "detail": "SOCK_DESTROY armed" if ss_ok else "Requires root daemon",
            },
            {
                "id": "chrome_policy",
                "name": "Chrome Policy",
                "enabled": bool(layers_cfg.get("browser_policies", True)),
                "ok": pol["chrome"]["ok"] if layers_cfg.get("browser_policies", True) else True,
                "detail": pol["chrome"]["detail"],
            },
            {
                "id": "firefox_policy",
                "name": "Firefox Policy",
                "enabled": bool(layers_cfg.get("browser_policies", True)),
                "ok": pol["firefox"]["ok"] if layers_cfg.get("browser_policies", True) else True,
                "detail": pol["firefox"]["detail"],
            },
            {
                "id": "extensions",
                "name": "Instant-Close Extension",
                "enabled": True,
                "ok": ext_ok,
                "detail": (
                    f"Chrome: {'live' if self._conn_live('chrome', ts) else 'offline'} · "
                    f"Firefox: {'live' if self._conn_live('firefox', ts) else 'offline'}"
                ),
            },
        ]

        return {
            "layers": layers,
            "native_hosts": {"chrome": chrome_nm_ok, "firefox": ff_nm_ok},
            "tray_connected": self._conn_live("tray", ts),
            "hosts_entry_count": len(hosts_domains),
            "root_active": os.geteuid() == 0,
            "manage_os": self.manage_os,
            "legacy_scripts": inspect_legacy_scripts(),
        }

    def run_diagnostics_full(self) -> Dict[str, Any]:
        diag = self.run_diagnostics_light()
        # Live resolution probe for first blocked domain
        eff = compute_effective_rules(self.db.list_groups(), self.db.list_active_unlocks(), now_ms())
        probe = {"tested": None, "resolved_ips": [], "blocked_verified": False}
        if eff["blocked_domains"] and self.manage_os:
            target = eff["blocked_domains"][0]
            probe["tested"] = target
            try:
                infos = socket.getaddrinfo(target, None)
                ips = sorted({info[4][0] for info in infos})
                probe["resolved_ips"] = ips
                probe["blocked_verified"] = bool(ips) and all(ip in ("0.0.0.0", "127.0.0.1", "::1", "::") for ip in ips)
            except Exception as exc:
                probe["error"] = str(exc)
        diag["dns_probe"] = probe
        return diag

    def _has_any_blocked_domains(self) -> bool:
        eff = compute_effective_rules(self.db.list_groups(), self.db.list_active_unlocks(), now_ms())
        return bool(eff["blocked_domains"])

    def apply_enforcement(
        self,
        just_locked_domains: Optional[List[str]] = None,
        just_locked_apps: Optional[List[str]] = None,
        force_policy: bool = False,
        refresh_ips: bool = False,
    ) -> Dict[str, Any]:
        ts = now_ms()
        settings = self.db.get_settings()
        layers = settings.get("layers", {})
        groups = self.db.list_groups()
        unlocks = self.db.list_active_unlocks()
        eff = compute_effective_rules(groups, unlocks, ts)

        # Cache real IPs for unlocked domains BEFORE they get blocked again
        if refresh_ips and eff["unlocked_domains"] and self.manage_os:
            expanded_un = expand_domains(eff["unlocked_domains"])
            resolved = resolve_domain_ips(expanded_un)
            for dom, entries in resolved.items():
                self.db.save_resolved_ips(dom, entries)

        hosts_changed = False
        if self.manage_os and layers.get("hosts", True):
            expanded = expand_domains(eff["blocked_domains"], eff["sub_map"])
            hosts_changed = write_hosts_atomic(expanded, self.hosts_path)
            if hosts_changed and layers.get("dns_flush", True):
                flush_dns_cache()
        elif self.manage_os and not layers.get("hosts", True):
            hosts_changed = write_hosts_atomic([], self.hosts_path)
            if hosts_changed and layers.get("dns_flush", True):
                flush_dns_cache()

        # Destroy open sockets for newly locked domains immediately
        sockets_killed = 0
        if self.manage_os and just_locked_domains and layers.get("socket_kill", True):
            target_expanded = expand_domains(just_locked_domains)
            ips = self.db.get_resolved_ips_for_domains(target_expanded)
            if ips:
                sockets_killed = kill_sockets_for_ips(ips)

        # Sync iptables chain when enabled (or remove when disabled)
        if self.manage_os:
            if layers.get("iptables", False):
                all_expanded = expand_domains(eff["blocked_domains"], eff["sub_map"])
                ips = self.db.get_resolved_ips_for_domains(all_expanded)
                sync_iptables_rules(ips, enabled=True)
            else:
                sync_iptables_rules([], enabled=False)

        # Sync browser managed policies only when signature changes (or forced)
        if self.manage_os:
            sig = json.dumps({
                "pol": bool(layers.get("browser_policies", True)),
                "ub": bool(layers.get("chrome_url_blocklist", False)),
                "d": eff["blocked_domains"] if layers.get("chrome_url_blocklist", False) else [],
                "u": eff["blocked_url_rules"] if layers.get("chrome_url_blocklist", False) else [],
            }, sort_keys=True)
            if force_policy or sig != self._last_policy_sync_sig:
                sync_browser_policies(
                    enabled=bool(layers.get("browser_policies", True)),
                    blocked_domains=eff["blocked_domains"],
                    url_rules=eff["blocked_url_rules"],
                    chrome_url_blocklist=bool(layers.get("chrome_url_blocklist", False)),
                )
                self._last_policy_sync_sig = sig

        # Kill blocked desktop processes
        killed_procs: List[Dict] = []
        if self.manage_os and layers.get("process_killer", True):
            targets = just_locked_apps if just_locked_apps is not None else eff["blocked_apps"]
            if targets:
                killed_procs = kill_matching_processes(targets, immediate_sigkill=bool(just_locked_apps))
                for kp in killed_procs:
                    self.db.log_event(
                        "blocked_app",
                        label=kp["pattern"],
                        detail=kp,
                    )

        return {
            "hosts_changed": hosts_changed,
            "sockets_killed": sockets_killed,
            "killed_procs": killed_procs,
            "effective": eff,
        }

    # ---------- Broadcast ----------
    async def broadcast(self, event_type: str, payload: Dict[str, Any]) -> None:
        msg = json.dumps({"type": event_type, "payload": payload})
        frame = encode_ws_frame(msg.encode("utf-8"))
        dead_ws = []
        for w in list(self.ws_clients):
            try:
                w.write(frame)
                await w.drain()
            except Exception:
                dead_ws.append(w)
        for w in dead_ws:
            self.ws_clients.discard(w)

        line = (msg + "\n").encode("utf-8")
        dead_ipc = []
        for w in list(self.ipc_subscribers):
            try:
                w.write(line)
                await w.drain()
            except Exception:
                dead_ipc.append(w)
        for w in dead_ipc:
            self.ipc_subscribers.discard(w)

    async def broadcast_state(self) -> None:
        state = self.build_public_state()
        await self.broadcast("STATE", state)

    def _wake_scheduler(self) -> None:
        self._wake_event.set()

    # ---------- Actions ----------
    async def _lock_expired_or_selected(
        self,
        unlock_records: List[Dict[str, Any]],
        event_kind: str = "lock_auto",
    ) -> Dict[str, Any]:
        actual_ms = now_ms()
        locked_domains: List[str] = []
        locked_apps: List[str] = []
        groups_map = {g["id"]: g for g in self.db.list_groups()}

        for u in unlock_records:
            drift = actual_ms - int(u["expires_at_ms"]) if event_kind == "lock_auto" else 0
            actual_dur = max(0, (actual_ms - int(u["started_at_ms"])) // 1000)
            self.db.log_event(
                event_kind,
                group_id=u["group_id"],
                rule_id=u["target_id"] if u["scope"] == "rule" else None,
                label=u["label"],
                duration_secs=actual_dur,
                drift_ms=drift if event_kind == "lock_auto" else None,
                detail={"planned_secs": u["duration_secs"], "scope": u["scope"]},
                ts_ms=actual_ms,
            )
            g = groups_map.get(u["group_id"])
            if g:
                for r in g["rules"]:
                    if not r["enabled"]:
                        continue
                    if u["scope"] == "group" or r["id"] == u["target_id"]:
                        if r["kind"] == "domain":
                            locked_domains.append(r["pattern"])
                        elif r["kind"] == "app":
                            locked_apps.append(r["pattern"])

        # First broadcast LOCK_NOW to browsers BEFORE shell ops so tabs vanish in <20ms!
        eff_after = compute_effective_rules(self.db.list_groups(), self.db.list_active_unlocks(), actual_ms)
        await self.broadcast("LOCK_NOW", {
            "reason": event_kind,
            "labels": [u["label"] for u in unlock_records],
            "domains": sorted(set(locked_domains)),
            "rules": eff_after["browser_rules"],
            "open_new_tab_when_last_closed": bool(
                self.db.get_settings().get("browser", {}).get("open_new_tab_when_last_closed", False)
            ),
            "ts_ms": actual_ms,
        })

        res = self.apply_enforcement(
            just_locked_domains=sorted(set(locked_domains)),
            just_locked_apps=sorted(set(locked_apps)),
        )
        # Rotate feedback after a return to lock so clean returns are acknowledged immediately
        self.get_feedback(force_rotate=False)
        await self.broadcast_state()
        return {"locked": len(unlock_records), "sockets_killed": res["sockets_killed"]}

    async def handle_panic_lock(self) -> Dict[str, Any]:
        unlocks = self.db.clear_all_unlocks()
        self.db.log_event("panic_lock", label="Panic Lock Engaged", detail={"cleared_unlocks": len(unlocks)})
        eff = compute_effective_rules(self.db.list_groups(), [], now_ms())
        await self.broadcast("LOCK_NOW", {
            "reason": "panic_lock",
            "labels": ["All Groups"],
            "domains": eff["blocked_domains"],
            "rules": eff["browser_rules"],
            "open_new_tab_when_last_closed": bool(
                self.db.get_settings().get("browser", {}).get("open_new_tab_when_last_closed", False)
            ),
            "ts_ms": now_ms(),
        })
        res = self.apply_enforcement(
            just_locked_domains=eff["blocked_domains"],
            just_locked_apps=eff["blocked_apps"],
        )
        self.get_feedback(force_rotate=True)
        await self.broadcast_state()
        return {"ok": True, "cleared": len(unlocks), "sockets_killed": res["sockets_killed"]}

    def _resolve_action_oath(self, action: str, target_id: str) -> Tuple[Optional[str], str, str]:
        """Return (phrase_or_none, display_label, group_name_or_error) for any oath-gated action."""
        if action in ("disable_rule", "delete_rule", "edit_rule"):
            r = self.db.get_rule(target_id)
            if not r:
                return None, "", "Rule not found."
            g = self.db.get_group(r["group_id"])
            if not g:
                return None, "", "Parent group not found."
            return (r["oath_phrase"] or g["oath_phrase"]), r["label"], g["name"]
        if action in ("disable_group", "delete_group", "edit_group"):
            g = self.db.get_group(target_id)
            if not g:
                return None, "", "Group not found."
            return g["oath_phrase"], g["name"], g["name"]
        if action in ("disable_schedule", "delete_schedule"):
            found = [s for s in self.db.list_schedules() if s["id"] == target_id]
            if not found:
                return None, "", "Schedule not found."
            return SCHEDULE_WEAKEN_OATH, found[0]["name"], "Schedule"
        if action == "weaken_settings":
            return SETTINGS_WEAKEN_OATH, "Protection Settings", "System"
        return None, "", "Invalid oath action."

    def _check_action_oath(
        self,
        action: str,
        target_id: str,
        body: Dict[str, Any],
        settings: Dict[str, Any],
    ) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Verify server-side oath for weakening mutations when require_oath_for_all is enabled."""
        if not bool(settings.get("strict", {}).get("require_oath_for_all", True)):
            return True, None
        nonce = str(body.get("oath_nonce", ""))
        typed = str(body.get("oath_text", ""))
        if not nonce:
            return False, {
                "error": "Arabic oath confirmation is required for this action.",
                "oath_required": True,
                "action": action,
                "target_id": target_id,
            }
        bypass_speed = not bool(settings.get("oath", {}).get("enforce_speed_floor", True))
        ok, err, _elapsed = self.oath.verify_and_consume(nonce, action, target_id, typed, bypass_speed_check=bypass_speed)
        if not ok:
            return False, {"error": err, "oath_required": True, "action": action, "target_id": target_id}
        return True, None

    def _is_settings_weakening(self, current: Dict[str, Any], patch: Dict[str, Any]) -> bool:
        if "layers" in patch and isinstance(patch["layers"], dict):
            cur_layers = current.get("layers", {})
            for k, v in patch["layers"].items():
                if cur_layers.get(k) is True and v is False:
                    return True
        if "oath" in patch and isinstance(patch["oath"], dict):
            if current.get("oath", {}).get("enforce_speed_floor", True) and patch["oath"].get("enforce_speed_floor") is False:
                return True
        if "strict" in patch and isinstance(patch["strict"], dict):
            cur_st = current.get("strict", {})
            for k in ("lock_settings_during_strict", "require_oath_for_group_disable", "require_oath_for_all"):
                if cur_st.get(k, True) and patch["strict"].get(k) is False:
                    return True
        return False

    def _resolve_target_oath(self, scope: str, target_id: str) -> Tuple[Optional[Dict], Optional[Dict], str]:
        if scope == "group":
            g = self.db.get_group(target_id)
            if not g:
                return None, None, "Group not found."
            return g, None, g["oath_phrase"]
        if scope == "rule":
            r = self.db.get_rule(target_id)
            if not r:
                return None, None, "Rule not found."
            g = self.db.get_group(r["group_id"])
            if not g:
                return None, None, "Parent group not found."
            return g, r, (r["oath_phrase"] or g["oath_phrase"])
        return None, None, "Invalid scope."

    async def dispatch_action(self, method: str, path: str, body: Dict[str, Any], trusted_local: bool = False) -> Tuple[int, Dict[str, Any]]:
        ts = now_ms()
        dt = datetime.datetime.now()
        settings = self.db.get_settings()
        schedules = self.db.list_schedules()
        strict_locks = self.db.list_strict_locks(active_only=True)
        settings_locked, settings_lock_reason = is_settings_strict_locked(
            strict_locks, schedules, bool(settings.get("strict", {}).get("lock_settings_during_strict", True)), ts, dt
        )

        # ---- Read endpoints ----
        if method == "GET" and path == "/api/state":
            return 200, self.build_public_state()

        if method == "GET" and path == "/api/insights":
            return 200, {
                "insights": self.db.get_insights(days=int(body.get("days", 14))),
                "events": self.db.list_events(limit=int(body.get("limit", 120)), kind=body.get("kind")),
            }

        if method == "GET" and path == "/api/diagnostics":
            return 200, self.run_diagnostics_full()

        if method == "GET" and path == "/api/processes":
            return 200, {"processes": list_user_processes()}

        if method == "GET" and path == "/api/quotes":
            return 200, {"quotes": self.db.list_quotes()}

        if method == "POST" and path == "/api/feedback/rotate":
            return 200, {"feedback": self.get_feedback(force_rotate=True)}

        if method == "GET" and path == "/api/export":
            return 200, self.db.export_config()

        # ---- Heartbeat & Extension telemetry ----
        if method == "POST" and path == "/api/heartbeat":
            client = str(body.get("client", "")).lower()
            if client in ("chrome", "firefox", "tray"):
                self.client_heartbeats[client] = ts
            return 200, {"ok": True, "server_now_ms": ts}

        if method == "POST" and path == "/api/event/blocked":
            rule_id = body.get("rule_id")
            group_id = body.get("group_id")
            label = str(body.get("label") or body.get("url") or "Blocked site")[:160]
            self.db.log_event(
                "blocked_tab",
                group_id=group_id,
                rule_id=rule_id,
                label=label,
                detail={"url": str(body.get("url", ""))[:260], "browser": body.get("browser", "")},
            )
            await self.broadcast("BLOCKED_EVENT", {"label": label, "ts_ms": ts, "group_id": group_id})
            return 200, {"ok": True}

        # ---- Universal Action Oath Challenge ----
        if method == "POST" and path == "/api/oath/challenge":
            action = str(body.get("action", ""))
            target_id = str(body.get("target_id", ""))
            phrase, label, grp_name = self._resolve_action_oath(action, target_id)
            if not phrase:
                return 404, {"error": grp_name}
            if action in ("disable_rule", "delete_rule", "edit_rule"):
                r = self.db.get_rule(target_id)
                g = self.db.get_group(r["group_id"]) if r else None
                if g:
                    is_strict, reason = evaluate_strict_state(g["id"], g["strict_only"], schedules, strict_locks, ts, dt)
                    if is_strict:
                        return 403, {"error": reason}
            elif action in ("disable_group", "delete_group", "edit_group"):
                g = self.db.get_group(target_id)
                if g:
                    is_strict, reason = evaluate_strict_state(g["id"], g["strict_only"], schedules, strict_locks, ts, dt)
                    if is_strict:
                        return 403, {"error": reason}
            challenge = self.oath.create_challenge(action, target_id, phrase)
            insights = self.db.get_insights()
            return 200, {
                **challenge,
                "action": action,
                "label": label,
                "group_id": target_id,
                "group_name": grp_name,
                "max_unlock_secs": 1800,
                "default_unlock_secs": 60,
                "unlock_number_today": insights["unlocks_today"],
                "last_unlock_secs": insights["last_unlock_secs"],
                "next_schedule": None,
                "server_now_ms": ts,
            }

        # ---- Unlock Ceremony ----
        if method == "POST" and path == "/api/unlock/challenge":
            scope = str(body.get("scope", "rule"))
            target_id = str(body.get("target_id", ""))
            g, r, phrase_or_err = self._resolve_target_oath(scope, target_id)
            if not g:
                return 404, {"error": phrase_or_err}
            is_strict, reason = evaluate_strict_state(g["id"], g["strict_only"], schedules, strict_locks, ts, dt)
            if is_strict:
                return 403, {"error": reason}
            if g["cooldown_secs"] > 0:
                last_lock = self.db.get_last_lock_ts_for_group(g["id"])
                if last_lock:
                    rem = int(g["cooldown_secs"] - (ts - last_lock) // 1000)
                    if rem > 0:
                        return 403, {"error": f"Cooldown active. Wait {rem}s before unlocking again."}
            challenge = self.oath.create_challenge(scope, target_id, phrase_or_err)
            insights = self.db.get_insights()
            return 200, {
                **challenge,
                "label": r["label"] if r else g["name"],
                "group_id": g["id"],
                "group_name": g["name"],
                "max_unlock_secs": g["max_unlock_secs"],
                "default_unlock_secs": g["default_unlock_secs"],
                "unlock_number_today": insights["unlocks_today"] + 1,
                "last_unlock_secs": insights["last_unlock_secs"],
                "next_schedule": next_schedule_summary(g["id"], schedules, dt),
                "server_now_ms": ts,
            }

        if method == "POST" and path == "/api/unlock/confirm":
            scope = str(body.get("scope", "rule"))
            target_id = str(body.get("target_id", ""))
            nonce = str(body.get("nonce", ""))
            typed = str(body.get("typed_text", ""))
            try:
                duration_secs = int(body.get("duration_secs", 60))
            except (TypeError, ValueError):
                return 400, {"error": "Invalid duration."}

            g, r, phrase_or_err = self._resolve_target_oath(scope, target_id)
            if not g:
                return 404, {"error": phrase_or_err}
            is_strict, reason = evaluate_strict_state(g["id"], g["strict_only"], schedules, strict_locks, ts, dt)
            if is_strict:
                return 403, {"error": reason}
            if duration_secs < 10 or duration_secs > int(g["max_unlock_secs"]):
                return 400, {"error": f"Duration must be between 10s and {g['max_unlock_secs']}s."}

            bypass_speed = not bool(settings.get("oath", {}).get("enforce_speed_floor", True))
            ok, err, elapsed_ms = self.oath.verify_and_consume(nonce, scope, target_id, typed, bypass_speed_check=bypass_speed)
            if not ok:
                return 403, {"error": err, "elapsed_ms": elapsed_ms}

            label = r["label"] if r else g["name"]
            unlock = self.db.add_unlock(
                scope=scope,
                target_id=target_id,
                group_id=g["id"],
                label=label,
                duration_secs=duration_secs,
                source=str(body.get("source", "ui")),
            )
            self.db.log_event(
                "unlock",
                group_id=g["id"],
                rule_id=r["id"] if r else None,
                label=label,
                duration_secs=duration_secs,
                detail={"oath_elapsed_ms": elapsed_ms, "scope": scope},
            )
            self.apply_enforcement(refresh_ips=True)
            self._wake_scheduler()
            await self.broadcast("UNLOCKED", unlock)
            await self.broadcast_state()
            return 200, {"ok": True, "unlock": unlock}

        # ---- Lock & Panic ----
        if method == "POST" and path == "/api/lock":
            unlock_id = body.get("unlock_id")
            if unlock_id:
                rec = self.db.remove_unlock(str(unlock_id))
                if not rec:
                    return 404, {"error": "Active unlock not found."}
                res = await self._lock_expired_or_selected([rec], event_kind="lock_manual")
                return 200, {"ok": True, **res}
            group_id = body.get("group_id")
            if group_id:
                removed = []
                for u in self.db.list_active_unlocks():
                    if u["group_id"] == group_id:
                        r = self.db.remove_unlock(u["id"])
                        if r:
                            removed.append(r)
                res = await self._lock_expired_or_selected(removed, event_kind="lock_manual")
                return 200, {"ok": True, **res}
            return 400, {"error": "Specify unlock_id or group_id."}

        if method == "POST" and path == "/api/panic":
            return 200, await self.handle_panic_lock()

        # ---- Strict Focus Lock (always allowed to START!) ----
        if method == "POST" and path == "/api/strict-lock":
            try:
                duration_secs = int(body.get("duration_secs", 3600))
            except (TypeError, ValueError):
                return 400, {"error": "Invalid duration."}
            if duration_secs < 60 or duration_secs > 7 * 86400:
                return 400, {"error": "Strict Focus duration must be between 1 minute and 7 days."}
            group_ids = [str(x) for x in (body.get("group_ids") or [])]
            label = str(body.get("label") or "Strict Focus").strip()[:80]
            lock_settings = bool(body.get("lock_settings", True))
            sl = self.db.create_strict_lock(label, group_ids, duration_secs, lock_settings=lock_settings)
            # Immediately cancel any active unlocks covered by this strict lock
            cancelled = []
            for u in self.db.list_active_unlocks():
                if not group_ids or u["group_id"] in group_ids:
                    rem = self.db.remove_unlock(u["id"])
                    if rem:
                        cancelled.append(rem)
            if cancelled:
                await self._lock_expired_or_selected(cancelled, event_kind="panic_lock")
            self.db.log_event("strict_start", label=label, duration_secs=duration_secs, detail={"group_ids": group_ids})
            self._wake_scheduler()
            await self.broadcast_state()
            return 200, {"ok": True, "strict_lock": sl}

        # ---- Mutating Settings/Rules/Groups/Schedules (guarded by Strict Lock!) ----
        if settings_locked and path.startswith(("/api/groups", "/api/rules", "/api/schedules", "/api/settings", "/api/import")):
            return 403, {"error": settings_lock_reason}

        if method == "POST" and path == "/api/groups":
            name = str(body.get("name", "")).strip()
            if not name:
                return 400, {"error": "Group name is required."}
            color = str(body.get("color", "cobalt"))
            if color not in GROUP_COLORS:
                color = "cobalt"
            g = self.db.create_group({**body, "name": name, "color": color})
            await self.broadcast_state()
            return 201, {"group": g}

        if path.startswith("/api/groups/") and method in ("PUT", "PATCH", "DELETE"):
            gid = path.split("/api/groups/", 1)[1].strip("/")
            g = self.db.get_group(gid)
            if not g:
                return 404, {"error": "Group not found."}
            if method == "DELETE":
                is_strict, reason = evaluate_strict_state(gid, g["strict_only"], schedules, strict_locks, ts, dt)
                if is_strict:
                    return 403, {"error": reason}
                ok_oath, err_oath = self._check_action_oath("delete_group", gid, body, settings)
                if not ok_oath:
                    return 403, err_oath  # type: ignore
                self.db.delete_group(gid)
                self.apply_enforcement(force_policy=False)
                await self.broadcast_state()
                return 200, {"ok": True}
            # Disabling a group or weakening strict_only during strict state is blocked
            is_strict, reason = evaluate_strict_state(gid, g["strict_only"], schedules, strict_locks, ts, dt)
            if is_strict and (body.get("enabled") is False or body.get("strict_only") is False):
                return 403, {"error": reason}
            if "name" in body and not str(body.get("name") or "").strip():
                return 400, {"error": "Group name cannot be empty."}
            if "color" in body and str(body["color"]) not in GROUP_COLORS:
                body["color"] = g["color"]
            weakening_group = (
                (body.get("enabled") is False and g["enabled"])
                or (body.get("strict_only") is False and g["strict_only"])
                or ("oath_phrase" in body and str(body["oath_phrase"]).strip() != g["oath_phrase"])
                or ("max_unlock_secs" in body and int(body["max_unlock_secs"]) > g["max_unlock_secs"])
                or ("cooldown_secs" in body and int(body["cooldown_secs"]) < g["cooldown_secs"])
            )
            if weakening_group:
                act = "disable_group" if (body.get("enabled") is False and g["enabled"]) else "edit_group"
                ok_oath, err_oath = self._check_action_oath(act, gid, body, settings)
                if not ok_oath:
                    return 403, err_oath  # type: ignore
            updated = self.db.update_group(gid, body)
            self.apply_enforcement()
            await self.broadcast_state()
            return 200, {"group": updated}

        if method == "POST" and path == "/api/rules":
            gid = str(body.get("group_id", ""))
            if not self.db.get_group(gid):
                return 404, {"error": "Group not found."}
            kind = str(body.get("kind", "domain"))
            ok, norm, err = validate_rule_pattern(kind, str(body.get("pattern", "")))
            if not ok:
                return 400, {"error": err}
            rule = self.db.create_rule({
                "group_id": gid,
                "kind": kind,
                "pattern": norm,
                "label": body.get("label") or norm,
                "include_subdomains": bool(body.get("include_subdomains", kind == "domain")),
                "enabled": bool(body.get("enabled", True)),
                "oath_phrase": body.get("oath_phrase"),
            })
            self.apply_enforcement(
                just_locked_domains=[norm] if (rule["enabled"] and kind == "domain") else None,
                just_locked_apps=[norm] if (rule["enabled"] and kind == "app") else None,
            )
            await self.broadcast_state()
            return 201, {"rule": rule}

        if path.startswith("/api/rules/") and method in ("PUT", "PATCH", "DELETE"):
            rid = path.split("/api/rules/", 1)[1].strip("/")
            existing = self.db.get_rule(rid)
            if not existing:
                return 404, {"error": "Rule not found."}
            parent_g = self.db.get_group(existing["group_id"])
            if parent_g:
                is_strict, reason = evaluate_strict_state(parent_g["id"], parent_g["strict_only"], schedules, strict_locks, ts, dt)
                if is_strict and (method == "DELETE" or body.get("enabled") is False):
                    return 403, {"error": reason}
            if method == "DELETE":
                ok_oath, err_oath = self._check_action_oath("delete_rule", rid, body, settings)
                if not ok_oath:
                    return 403, err_oath  # type: ignore
                self.db.delete_rule(rid)
                self.apply_enforcement()
                await self.broadcast_state()
                return 200, {"ok": True}
            if body.get("enabled") is False and existing["enabled"]:
                ok_oath, err_oath = self._check_action_oath("disable_rule", rid, body, settings)
                if not ok_oath:
                    return 403, err_oath  # type: ignore
            if (
                ("oath_phrase" in body and (body["oath_phrase"] or "").strip() != (existing["oath_phrase"] or "").strip())
                or ("pattern" in body and body["pattern"] is not None and str(body["pattern"]).strip() != existing["pattern"])
            ):
                ok_oath, err_oath = self._check_action_oath("edit_rule", rid, body, settings)
                if not ok_oath:
                    return 403, err_oath  # type: ignore
            if "group_id" in body and body["group_id"] and str(body["group_id"]) != existing["group_id"]:
                if not self.db.get_group(str(body["group_id"])):
                    return 404, {"error": "Target group not found."}
                if parent_g:
                    is_strict, reason = evaluate_strict_state(parent_g["id"], parent_g["strict_only"], schedules, strict_locks, ts, dt)
                    if is_strict:
                        return 403, {"error": reason}
            if "pattern" in body and body["pattern"] is not None:
                ok, norm, err = validate_rule_pattern(existing["kind"], str(body["pattern"]))
                if not ok:
                    return 400, {"error": err}
                body["pattern"] = norm
            updated = self.db.update_rule(rid, body)
            if updated:
                just_dom = [updated["pattern"]] if (updated["enabled"] and not existing["enabled"] and updated["kind"] == "domain") else None
                just_app = [updated["pattern"]] if (updated["enabled"] and not existing["enabled"] and updated["kind"] == "app") else None
                self.apply_enforcement(just_locked_domains=just_dom, just_locked_apps=just_app)
                if updated["enabled"] and not existing["enabled"] and updated["kind"] in ("domain", "url", "keyword"):
                    eff_after = compute_effective_rules(self.db.list_groups(), self.db.list_active_unlocks(), now_ms())
                    await self.broadcast("LOCK_NOW", {
                        "reason": "rule_enabled",
                        "labels": [updated["label"]],
                        "domains": [updated["pattern"]] if updated["kind"] == "domain" else [],
                        "rules": eff_after["browser_rules"],
                        "ts_ms": now_ms(),
                    })
            await self.broadcast_state()
            return 200, {"rule": updated}

        if method == "POST" and path == "/api/schedules":
            name = str(body.get("name", "")).strip()
            if not name:
                return 400, {"error": "Schedule name is required."}
            sched = self.db.create_schedule({**body, "name": name})
            self._wake_scheduler()
            await self.broadcast_state()
            return 201, {"schedule": sched}

        if path.startswith("/api/schedules/") and method in ("PUT", "PATCH", "DELETE"):
            sid = path.split("/api/schedules/", 1)[1].strip("/")
            if method == "DELETE":
                ok_oath, err_oath = self._check_action_oath("delete_schedule", sid, body, settings)
                if not ok_oath:
                    return 403, err_oath  # type: ignore
                self.db.delete_schedule(sid)
            else:
                if body.get("enabled") is False:
                    ok_oath, err_oath = self._check_action_oath("disable_schedule", sid, body, settings)
                    if not ok_oath:
                        return 403, err_oath  # type: ignore
                self.db.update_schedule(sid, body)
            self._wake_scheduler()
            await self.broadcast_state()
            return 200, {"ok": True}

        if method == "POST" and path == "/api/quotes":
            text = str(body.get("text", "")).strip()
            if not text or len(text) > 220:
                return 400, {"error": "Quote must be 1–220 characters."}
            q = self.db.add_quote(text, str(body.get("category", "idle")))
            await self.broadcast_state()
            return 201, {"quote": q}

        if path.startswith("/api/quotes/") and method in ("PUT", "PATCH", "DELETE"):
            qid = path.split("/api/quotes/", 1)[1].strip("/")
            if method == "DELETE":
                self.db.delete_quote(qid)
            else:
                self.db.update_quote(qid, body)
            return 200, {"ok": True}

        if method in ("PUT", "PATCH", "POST") and path == "/api/settings":
            if self._is_settings_weakening(settings, body):
                ok_oath, err_oath = self._check_action_oath("weaken_settings", "settings", body, settings)
                if not ok_oath:
                    return 403, err_oath  # type: ignore
            # Strip temporary oath proof keys before persisting
            clean_patch = {k: v for k, v in body.items() if k not in ("oath_nonce", "oath_text")}
            self.db.update_settings(clean_patch)
            self.apply_enforcement(force_policy=True)
            await self.broadcast_state()
            return 200, {"settings": self.db.get_settings()}

        if method == "POST" and path == "/api/import":
            if not isinstance(body.get("groups"), list):
                return 400, {"error": "Invalid backup format."}
            for g in body["groups"]:
                existing = self.db.get_group(g.get("id", ""))
                if not existing:
                    self.db.create_group(g)
                gid = g.get("id")
                for r in g.get("rules", []):
                    if r.get("id") and self.db.get_rule(r["id"]):
                        continue
                    ok, norm, _ = validate_rule_pattern(r.get("kind", "domain"), r.get("pattern", ""))
                    if ok and gid:
                        self.db.create_rule({**r, "group_id": gid, "pattern": norm})
            self.apply_enforcement(force_policy=True)
            await self.broadcast_state()
            return 200, {"ok": True}

        return 404, {"error": f"Unknown endpoint: {method} {path}"}

    # ---------- Scheduler Loop ----------
    async def scheduler_loop(self) -> None:
        while self._running:
            ts = now_ms()
            dt = datetime.datetime.now()
            settings = self.db.get_settings()
            warn_secs = int(settings.get("audio", {}).get("pre_lock_warning_secs", 10))

            # 1. Prune expired strict focus locks
            expired_strict = self.db.prune_expired_strict_locks()
            if expired_strict:
                for sl in expired_strict:
                    self.db.log_event("strict_end", label=sl["label"])
                await self.broadcast_state()

            # 2. Check strict schedules forcing immediate re-lock of active unlocks
            schedules = self.db.list_schedules()
            active_scheds = get_active_schedules(schedules, dt)
            sched_sig = ",".join(sorted(s["id"] for s in active_scheds))
            if sched_sig != self._last_schedule_sig:
                self._last_schedule_sig = sched_sig
                await self.broadcast_state()

            forced_lock = []
            unlocks = self.db.list_active_unlocks()
            for u in unlocks:
                g = self.db.get_group(u["group_id"])
                if not g:
                    self.db.remove_unlock(u["id"])
                    continue
                is_strict, _ = evaluate_strict_state(g["id"], g["strict_only"], schedules, self.db.list_strict_locks(), ts, dt)
                if is_strict:
                    rec = self.db.remove_unlock(u["id"])
                    if rec:
                        forced_lock.append(rec)
            if forced_lock:
                await self._lock_expired_or_selected(forced_lock, event_kind="lock_auto")

            # 3. Check expired unlocks & pre-lock warnings
            unlocks = self.db.list_active_unlocks()
            expired: List[Dict[str, Any]] = []
            next_wake_ms = ts + 1000
            for u in unlocks:
                exp = int(u["expires_at_ms"])
                if exp <= ts:
                    rec = self.db.remove_unlock(u["id"])
                    if rec:
                        expired.append(rec)
                    continue
                if warn_secs > 0 and not u["warned"]:
                    warn_at = exp - warn_secs * 1000
                    if warn_at <= ts:
                        self.db.mark_unlock_warned(u["id"])
                        await self.broadcast("WARN_LOCK", {
                            "unlock_id": u["id"],
                            "label": u["label"],
                            "remaining_secs": max(1, (exp - ts) // 1000),
                            "expires_at_ms": exp,
                        })
                    else:
                        next_wake_ms = min(next_wake_ms, warn_at)
                next_wake_ms = min(next_wake_ms, exp)

            if expired:
                await self._lock_expired_or_selected(expired, event_kind="lock_auto")

            # 4. Periodically refresh resolved IPs for currently unlocked domains (so ss -K hits live IPs!)
            if unlocks and (ts - self._last_ip_refresh_ms >= 8000):
                self._last_ip_refresh_ms = ts
                if self.manage_os:
                    eff = compute_effective_rules(self.db.list_groups(), unlocks, ts)
                    if eff["unlocked_domains"]:
                        resolved = resolve_domain_ips(expand_domains(eff["unlocked_domains"]))
                        for dom, entries in resolved.items():
                            self.db.save_resolved_ips(dom, entries)

            # 5. Poll blocked desktop apps every 1.5s
            if self.manage_os and settings.get("layers", {}).get("process_killer", True):
                if ts - self._last_proc_check_ms >= 1500:
                    self._last_proc_check_ms = ts
                    eff = compute_effective_rules(self.db.list_groups(), self.db.list_active_unlocks(), ts)
                    if eff["blocked_apps"]:
                        killed = kill_matching_processes(eff["blocked_apps"], immediate_sigkill=True)
                        for kp in killed:
                            self.db.log_event("blocked_app", label=kp["pattern"], detail=kp)
                            await self.broadcast("BLOCKED_EVENT", {"label": kp["pattern"], "ts_ms": ts, "kind": "app"})

            # Sleep until exact next deadline (capped at 1.0s to recover immediately from laptop suspend!)
            wait_s = max(0.01, min(1.0, (next_wake_ms - now_ms()) / 1000.0))
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=wait_s)
            except asyncio.TimeoutError:
                pass

    # ---------- HTTP + WebSocket Server ----------
    def _is_valid_host(self, host: str) -> bool:
        h = (host or "").lower()
        return h in (f"127.0.0.1:{self.http_port}", f"localhost:{self.http_port}")

    def _is_valid_origin(self, origin: str) -> bool:
        if not origin:
            return True
        parsed = urlparse(origin.lower())
        return parsed.hostname in ("127.0.0.1", "localhost") and parsed.port == self.http_port

    def _check_auth(self, headers: Dict[str, str], query: Dict[str, List[str]]) -> bool:
        auth = headers.get("authorization", "")
        if auth.startswith("Bearer "):
            if secrets.compare_digest(auth[7:].strip(), self.token):
                return True
        cookies = parse_cookies(headers.get("cookie", ""))
        if "iw_token" in cookies and secrets.compare_digest(cookies["iw_token"], self.token):
            return True
        qtok = (query.get("token") or [""])[0]
        if qtok and secrets.compare_digest(qtok, self.token):
            return True
        return False

    def _serve_static(self, req_path: str, set_cookie: Optional[str] = None) -> bytes:
        clean = req_path.split("?", 1)[0]
        if clean == "/":
            clean = "/index.html"
        rel = clean.lstrip("/")
        full = os.path.realpath(os.path.join(self.ui_dir, rel))
        ui_root = os.path.realpath(self.ui_dir)
        if not full.startswith(ui_root + os.sep) and full != ui_root:
            return format_http_response(403, "Forbidden", b'{"error":"Forbidden"}')
        if not os.path.isfile(full):
            # SPA fallback
            full = os.path.join(ui_root, "index.html")
            if not os.path.isfile(full):
                return format_http_response(404, "Not Found", b'{"error":"UI bundle not built"}')
        mime, _ = mimetypes.guess_type(full)
        content_type = mime or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"
        with open(full, "rb") as f:
            data = f.read()
        extra = []
        if set_cookie:
            extra.append(("Set-Cookie", f"iw_token={set_cookie}; HttpOnly; SameSite=Strict; Path=/"))
        return format_http_response(200, "OK", data, content_type=content_type, extra_headers=extra)

    async def handle_http_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req = await read_http_request(reader)
            if not req:
                return
            method, target, headers, body = req
            if not self._is_valid_host(headers.get("host", "")):
                writer.write(format_http_response(403, "Forbidden", b'{"error":"Invalid Host"}'))
                await writer.drain()
                return
            if not self._is_valid_origin(headers.get("origin", "")):
                writer.write(format_http_response(403, "Forbidden", b'{"error":"Cross-origin rejected"}'))
                await writer.drain()
                return

            parsed = urlparse(target)
            path = parsed.path
            query = parse_qs(parsed.query)

            # WebSocket upgrade
            if path == "/ws" and headers.get("upgrade", "").lower() == "websocket":
                if not self._check_auth(headers, query):
                    writer.write(format_http_response(401, "Unauthorized", b'{"error":"Unauthorized"}'))
                    await writer.drain()
                    return
                key = headers.get("sec-websocket-key", "")
                accept = make_ws_accept(key)
                resp = (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                ).encode("iso-8859-1")
                writer.write(resp)
                await writer.drain()
                self.ws_clients.add(writer)
                # Push initial state immediately
                init_msg = json.dumps({"type": "STATE", "payload": self.build_public_state()})
                writer.write(encode_ws_frame(init_msg.encode("utf-8")))
                await writer.drain()
                try:
                    while self._running:
                        frame = await read_ws_frame(reader)
                        if frame is None:
                            break
                        opcode, payload = frame
                        if opcode == 0x8:  # Close
                            break
                        if opcode == 0x9:  # Ping
                            writer.write(encode_ws_frame(payload, opcode=0xA))
                            await writer.drain()
                finally:
                    self.ws_clients.discard(writer)
                return

            # API routes require auth
            if path.startswith("/api/"):
                if not self._check_auth(headers, query):
                    writer.write(format_http_response(401, "Unauthorized", b'{"error":"Unauthorized"}'))
                    await writer.drain()
                    return
                payload: Dict[str, Any] = {}
                if body:
                    try:
                        payload = json.loads(body.decode("utf-8"))
                    except Exception:
                        writer.write(format_http_response(400, "Bad Request", b'{"error":"Invalid JSON"}'))
                        await writer.drain()
                        return
                # Merge simple query params on GET
                if method == "GET":
                    for k, vals in query.items():
                        if k != "token" and vals:
                            payload.setdefault(k, vals[0])
                status, data = await self.dispatch_action(method, path, payload, trusted_local=False)
                reasons = {200: "OK", 201: "Created", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found"}
                writer.write(format_http_response(status, reasons.get(status, "OK"), json.dumps(data).encode("utf-8")))
                await writer.drain()
                return

            # Static UI serving (accepts ?token=<tok> once to set HttpOnly cookie and redirect cleanly)
            qtok = (query.get("token") or [""])[0]
            if qtok and secrets.compare_digest(qtok, self.token):
                clean_loc = path or "/"
                writer.write(
                    format_http_response(
                        302,
                        "Found",
                        b"",
                        content_type="text/plain",
                        extra_headers=[
                            ("Location", clean_loc),
                            ("Set-Cookie", f"iw_token={self.token}; HttpOnly; SameSite=Strict; Path=/"),
                        ],
                    )
                )
                await writer.drain()
                return

            writer.write(self._serve_static(path))
            await writer.drain()
        except Exception as exc:
            try:
                err = json.dumps({"error": f"Internal error: {exc}"}).encode("utf-8")
                writer.write(format_http_response(500, "Internal Server Error", err))
                await writer.drain()
            except Exception:
                pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    # ---------- Unix Domain Socket Server (Tray, CLI, Native Messaging) ----------
    async def handle_ipc_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        subscribed = False
        try:
            while self._running:
                raw = await reader.readline()
                if not raw:
                    break
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except Exception:
                    writer.write(b'{"status":400,"data":{"error":"Invalid JSON"}}\n')
                    await writer.drain()
                    continue

                action = msg.get("action")
                if action == "subscribe":
                    client_name = str(msg.get("client", "")).lower()
                    if client_name in ("chrome", "firefox", "tray"):
                        self.client_heartbeats[client_name] = now_ms()
                    subscribed = True
                    self.ipc_subscribers.add(writer)
                    init = json.dumps({"type": "STATE", "payload": self.build_public_state()}) + "\n"
                    writer.write(init.encode("utf-8"))
                    await writer.drain()
                    continue

                method = str(msg.get("method", "GET")).upper()
                path = str(msg.get("path", "/api/state"))
                body = msg.get("body") or {}
                req_id = msg.get("req_id")
                status, data = await self.dispatch_action(method, path, body, trusted_local=True)
                resp: Dict[str, Any] = {"status": status, "data": data}
                if req_id is not None:
                    resp["req_id"] = req_id
                writer.write((json.dumps(resp) + "\n").encode("utf-8"))
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            if subscribed:
                self.ipc_subscribers.discard(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    # ---------- Startup ----------
    async def run(self) -> None:
        # Initial reconciliation on boot/start
        self.apply_enforcement(force_policy=True)

        # HTTP + WS server on loopback
        http_server = await asyncio.start_server(
            self.handle_http_client,
            self.http_host,
            self.http_port,
            reuse_address=True,
        )

        # Unix domain socket for Tray, CLI, Native Host
        sock_dir = os.path.dirname(self.socket_path)
        if sock_dir:
            os.makedirs(sock_dir, exist_ok=True)
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)
        ipc_server = await asyncio.start_unix_server(self.handle_ipc_client, path=self.socket_path)
        os.chmod(self.socket_path, 0o660)
        if self.manage_os:
            try:
                pw = pwd.getpwnam(self.desktop_user)
                os.chown(self.socket_path, 0, pw.pw_gid)
            except (KeyError, PermissionError):
                pass

        sched_task = asyncio.create_task(self.scheduler_loop())
        print(
            f"Ironward daemon v{VERSION} listening on http://{self.http_host}:{self.http_port} "
            f"and {self.socket_path} (manage_os={self.manage_os})",
            flush=True,
        )

        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()

        def _stop() -> None:
            self._running = False
            self._wake_event.set()
            stop_event.set()

        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, _stop)
            except NotImplementedError:
                pass

        await stop_event.wait()
        sched_task.cancel()
        http_server.close()
        ipc_server.close()
        self.db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Ironward Root Daemon")
    parser.add_argument("--db", default=DEFAULT_DB_PATH)
    parser.add_argument("--hosts", default=DEFAULT_HOSTS_PATH)
    parser.add_argument("--ui-dir", default=DEFAULT_UI_DIR)
    parser.add_argument("--port", type=int, default=DEFAULT_HTTP_PORT)
    parser.add_argument("--socket", default=DEFAULT_SOCKET_PATH)
    parser.add_argument("--token-file", default=DEFAULT_TOKEN_PATH)
    parser.add_argument("--no-os", action="store_true", help="Disable /etc/hosts & firewall writes (dev/test)")
    args = parser.parse_args()

    daemon = IronwardDaemon(
        db_path=args.db,
        hosts_path=args.hosts,
        ui_dir=args.ui_dir,
        http_port=args.port,
        socket_path=args.socket,
        token_path=args.token_file,
        manage_os=not args.no_os,
    )
    asyncio.run(daemon.run())


if __name__ == "__main__":
    main()

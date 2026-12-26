"""SQLite WAL state & telemetry store for Ironward (Python 3.8+)."""

import datetime
import json
import os
import secrets
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .legacy_import import (
    DEFAULT_CUSTOM_GROUP_OATH,
    UNIVERSAL_GROUP_OATHS,
    UNIVERSAL_RULE_OATHS,
    build_default_seed,
)
from .quotes import DEFAULT_QUOTES


DEFAULT_SETTINGS: Dict[str, Any] = {
    "layers": {
        "hosts": True,
        "dns_flush": True,
        "socket_kill": True,
        "iptables": False,  # Opt-in since ss -K + hosts + extension already terminate cleanly
        "browser_policies": True,
        "chrome_url_blocklist": False,
        "process_killer": True,
    },
    "audio": {
        "keystroke_audio": True,
        "alert_sound": True,
        "pre_lock_warning_secs": 10,  # 0 = silent instant close, 5/10/30 = subtle alert
    },
    "notifications": {
        "enabled": True,
        "on_lock": True,
        "on_block_caught": False,
        "on_unlock": True,
    },
    "browser": {
        "open_new_tab_when_last_closed": False,
    },
    "feedback": {
        "dynamic_enabled": True,
        "banner_visible": True,
        "recent_quotes": [],
    },
    "strict": {
        "lock_settings_during_strict": True,
        "require_oath_for_group_disable": True,
        "require_oath_for_all": True,
    },
    "oath": {
        "enforce_speed_floor": True,
    },
}


def now_ms() -> int:
    return int(time.time() * 1000)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class IronwardDB:
    def __init__(self, path: str) -> None:
        self.path = path
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()
        self._seed_if_empty()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS groups (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    color TEXT NOT NULL DEFAULT 'cobalt',
                    oath_phrase TEXT NOT NULL,
                    max_unlock_secs INTEGER NOT NULL DEFAULT 1800,
                    default_unlock_secs INTEGER NOT NULL DEFAULT 60,
                    cooldown_secs INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    strict_only INTEGER NOT NULL DEFAULT 0,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at_ms INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS rules (
                    id TEXT PRIMARY KEY,
                    group_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    pattern TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    include_subdomains INTEGER NOT NULL DEFAULT 1,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    oath_phrase TEXT,
                    created_at_ms INTEGER NOT NULL,
                    FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS active_unlocks (
                    id TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    started_at_ms INTEGER NOT NULL,
                    expires_at_ms INTEGER NOT NULL,
                    duration_secs INTEGER NOT NULL,
                    warned INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'ui'
                );

                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    days_mask INTEGER NOT NULL DEFAULT 127,
                    start_min INTEGER NOT NULL,
                    end_min INTEGER NOT NULL,
                    group_ids_json TEXT NOT NULL DEFAULT '[]',
                    strict INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at_ms INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS strict_locks (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL DEFAULT 'Strict Focus',
                    group_ids_json TEXT NOT NULL DEFAULT '[]',
                    lock_settings INTEGER NOT NULL DEFAULT 1,
                    started_at_ms INTEGER NOT NULL,
                    expires_at_ms INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS resolved_ips (
                    domain TEXT NOT NULL,
                    ip TEXT NOT NULL,
                    family INTEGER NOT NULL,
                    updated_at_ms INTEGER NOT NULL,
                    PRIMARY KEY (domain, ip)
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_ms INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    group_id TEXT,
                    rule_id TEXT,
                    label TEXT NOT NULL DEFAULT '',
                    duration_secs INTEGER,
                    drift_ms INTEGER,
                    detail_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts_ms DESC);
                CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind);

                CREATE TABLE IF NOT EXISTS quotes (
                    id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    text TEXT NOT NULL,
                    custom INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );
                """
            )
            self.conn.commit()

    def _seed_if_empty(self) -> None:
        with self._lock:
            count = self.conn.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
            if count == 0:
                seed = build_default_seed()
                ts = now_ms()
                for g in seed["groups"]:
                    self.conn.execute(
                        """
                        INSERT INTO groups
                        (id, name, color, oath_phrase, max_unlock_secs, default_unlock_secs,
                         cooldown_secs, enabled, strict_only, sort_order, created_at_ms)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            g["id"], g["name"], g["color"], g["oath_phrase"],
                            g["max_unlock_secs"], g["default_unlock_secs"],
                            g["cooldown_secs"], 1 if g["enabled"] else 0,
                            1 if g["strict_only"] else 0, g["sort_order"], ts,
                        ),
                    )
                    for r in g["rules"]:
                        self.conn.execute(
                            """
                            INSERT INTO rules
                            (id, group_id, kind, pattern, label, include_subdomains, enabled, oath_phrase, created_at_ms)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                r["id"], g["id"], r["kind"], r["pattern"], r["label"],
                                1 if r["include_subdomains"] else 0, 1 if r["enabled"] else 0,
                                r.get("oath_phrase"), ts,
                            ),
                        )
                self.log_event(
                    "seed",
                    label="Initial import completed",
                    detail={"legacy_found": [x["script"] for x in seed["legacy_found"]]},
                )

            qcount = self.conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0]
            if qcount == 0:
                for i, q in enumerate(DEFAULT_QUOTES):
                    self.conn.execute(
                        "INSERT INTO quotes (id, category, text, custom, enabled) VALUES (?, ?, ?, 0, 1)",
                        (f"q_seed_{i}", q["category"], q["text"]),
                    )

            for k, v in DEFAULT_SETTINGS.items():
                self.conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)",
                    (k, json.dumps(v)),
                )
            self._migrate_universal_arabic_oaths()
            self.conn.commit()

    def _migrate_universal_arabic_oaths(self) -> None:
        """Upgrade legacy English/blank seeded oaths in existing DBs to Arabic oaths once."""
        done = self.conn.execute(
            "SELECT value_json FROM settings WHERE key = 'migration_arabic_oaths_v1'"
        ).fetchone()
        if done:
            return

        # Update seeded groups whose oath was English or missing
        for gid, new_oath in UNIVERSAL_GROUP_OATHS.items():
            row = self.conn.execute("SELECT oath_phrase FROM groups WHERE id = ?", (gid,)).fetchone()
            if row and row["oath_phrase"] != new_oath:
                # Only overwrite old default English/legacy phrases (preserve custom Arabic edits other than TikTok/social)
                old = (row["oath_phrase"] or "").strip()
                if (
                    not old
                    or "I am choosing" in old
                    or "I intentionally" in old
                    or (gid == "social" and old == "والله العظيم انا واعي اني بفتح فيسبوك")
                ):
                    self.conn.execute("UPDATE groups SET oath_phrase = ? WHERE id = ?", (new_oath, gid))

        # Update seeded rules (definitely converts TikTok from English -> Arabic oath, plus fills blanks)
        for rid, new_oath in UNIVERSAL_RULE_OATHS.items():
            row = self.conn.execute("SELECT oath_phrase FROM rules WHERE id = ?", (rid,)).fetchone()
            if row:
                old = (row["oath_phrase"] or "").strip()
                if not old or "I intentionally" in old or "I am choosing" in old:
                    self.conn.execute("UPDATE rules SET oath_phrase = ? WHERE id = ?", (new_oath, rid))

        # Ensure strict.require_oath_for_all & require_oath_for_group_disable default to True on existing DB
        strict_row = self.conn.execute("SELECT value_json FROM settings WHERE key = 'strict'").fetchone()
        strict_val = json.loads(strict_row["value_json"]) if strict_row else {}
        strict_val["require_oath_for_all"] = True
        strict_val["require_oath_for_group_disable"] = True
        self.conn.execute(
            "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('strict', ?)",
            (json.dumps(strict_val),),
        )
        self.conn.execute(
            "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('migration_arabic_oaths_v1', 'true')"
        )

    # ---------- Settings ----------
    def get_settings(self) -> Dict[str, Any]:
        with self._lock:
            rows = self.conn.execute("SELECT key, value_json FROM settings").fetchall()
            out = json.loads(json.dumps(DEFAULT_SETTINGS))
            for row in rows:
                try:
                    val = json.loads(row["value_json"])
                    if isinstance(out.get(row["key"]), dict) and isinstance(val, dict):
                        out[row["key"]].update(val)
                    else:
                        out[row["key"]] = val
                except Exception:
                    pass
            return out

    def update_settings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            current = self.get_settings()
            for k, v in patch.items():
                if isinstance(current.get(k), dict) and isinstance(v, dict):
                    current[k].update(v)
                else:
                    current[k] = v
                self.conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value_json) VALUES (?, ?)",
                    (k, json.dumps(current[k])),
                )
            self.conn.commit()
            return current

    # ---------- Groups & Rules ----------
    def list_groups(self) -> List[Dict[str, Any]]:
        with self._lock:
            g_rows = self.conn.execute("SELECT * FROM groups ORDER BY sort_order ASC, created_at_ms ASC").fetchall()
            r_rows = self.conn.execute("SELECT * FROM rules ORDER BY created_at_ms ASC, id ASC").fetchall()
            rules_by_group: Dict[str, List[Dict[str, Any]]] = {}
            for r in r_rows:
                rules_by_group.setdefault(r["group_id"], []).append({
                    "id": r["id"],
                    "group_id": r["group_id"],
                    "kind": r["kind"],
                    "pattern": r["pattern"],
                    "label": r["label"] or r["pattern"],
                    "include_subdomains": bool(r["include_subdomains"]),
                    "enabled": bool(r["enabled"]),
                    "oath_phrase": r["oath_phrase"],
                    "created_at_ms": r["created_at_ms"],
                })
            return [
                {
                    "id": g["id"],
                    "name": g["name"],
                    "color": g["color"],
                    "oath_phrase": g["oath_phrase"],
                    "max_unlock_secs": g["max_unlock_secs"],
                    "default_unlock_secs": g["default_unlock_secs"],
                    "cooldown_secs": g["cooldown_secs"],
                    "enabled": bool(g["enabled"]),
                    "strict_only": bool(g["strict_only"]),
                    "sort_order": g["sort_order"],
                    "rules": rules_by_group.get(g["id"], []),
                }
                for g in g_rows
            ]

    def get_group(self, group_id: str) -> Optional[Dict[str, Any]]:
        for g in self.list_groups():
            if g["id"] == group_id:
                return g
        return None

    def get_rule(self, rule_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            r = self.conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
            if not r:
                return None
            return {
                "id": r["id"],
                "group_id": r["group_id"],
                "kind": r["kind"],
                "pattern": r["pattern"],
                "label": r["label"] or r["pattern"],
                "include_subdomains": bool(r["include_subdomains"]),
                "enabled": bool(r["enabled"]),
                "oath_phrase": r["oath_phrase"],
                "created_at_ms": r["created_at_ms"],
            }

    def create_group(self, data: Dict[str, Any]) -> Dict[str, Any]:
        gid = data.get("id") or _new_id("grp")
        with self._lock:
            max_order = self.conn.execute("SELECT COALESCE(MAX(sort_order), -1) FROM groups").fetchone()[0]
            self.conn.execute(
                """
                INSERT INTO groups
                (id, name, color, oath_phrase, max_unlock_secs, default_unlock_secs,
                 cooldown_secs, enabled, strict_only, sort_order, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    gid,
                    data["name"].strip(),
                    data.get("color", "cobalt"),
                    data.get("oath_phrase", DEFAULT_CUSTOM_GROUP_OATH).strip() or DEFAULT_CUSTOM_GROUP_OATH,
                    int(data.get("max_unlock_secs", 1800)),
                    int(data.get("default_unlock_secs", 60)),
                    int(data.get("cooldown_secs", 0)),
                    1 if data.get("enabled", True) else 0,
                    1 if data.get("strict_only", False) else 0,
                    int(data.get("sort_order", max_order + 1)),
                    now_ms(),
                ),
            )
            self.conn.commit()
        return self.get_group(gid)  # type: ignore

    def update_group(self, group_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {
            "name": str,
            "color": str,
            "oath_phrase": str,
            "max_unlock_secs": int,
            "default_unlock_secs": int,
            "cooldown_secs": int,
            "enabled": lambda x: 1 if x else 0,
            "strict_only": lambda x: 1 if x else 0,
            "sort_order": int,
        }
        sets = []
        vals = []
        for k, caster in allowed.items():
            if k in patch and patch[k] is not None:
                sets.append(f"{k} = ?")
                v = caster(patch[k])
                vals.append(v.strip() if isinstance(v, str) else v)
        if not sets:
            return self.get_group(group_id)
        vals.append(group_id)
        with self._lock:
            self.conn.execute(f"UPDATE groups SET {', '.join(sets)} WHERE id = ?", vals)
            self.conn.commit()
        return self.get_group(group_id)

    def delete_group(self, group_id: str) -> bool:
        with self._lock:
            self.conn.execute("DELETE FROM active_unlocks WHERE group_id = ?", (group_id,))
            cur = self.conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
            self.conn.commit()
            return cur.rowcount > 0

    def create_rule(self, data: Dict[str, Any]) -> Dict[str, Any]:
        rid = data.get("id") or _new_id("r")
        oath = data.get("oath_phrase")
        if oath is not None:
            oath = oath.strip() or None
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO rules
                (id, group_id, kind, pattern, label, include_subdomains, enabled, oath_phrase, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    data["group_id"],
                    data["kind"],
                    data["pattern"],
                    (data.get("label") or data["pattern"]).strip(),
                    1 if data.get("include_subdomains", True) else 0,
                    1 if data.get("enabled", True) else 0,
                    oath,
                    now_ms(),
                ),
            )
            self.conn.commit()
        return self.get_rule(rid)  # type: ignore

    def update_rule(self, rule_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sets = []
        vals = []
        if "enabled" in patch:
            sets.append("enabled = ?")
            vals.append(1 if patch["enabled"] else 0)
        if "label" in patch and patch["label"] is not None:
            sets.append("label = ?")
            vals.append(str(patch["label"]).strip())
        if "pattern" in patch and patch["pattern"] is not None:
            sets.append("pattern = ?")
            vals.append(str(patch["pattern"]).strip())
        if "include_subdomains" in patch:
            sets.append("include_subdomains = ?")
            vals.append(1 if patch["include_subdomains"] else 0)
        if "oath_phrase" in patch:
            raw = patch["oath_phrase"]
            sets.append("oath_phrase = ?")
            vals.append((str(raw).strip() or None) if raw is not None else None)
        if "group_id" in patch and patch["group_id"]:
            sets.append("group_id = ?")
            vals.append(str(patch["group_id"]))
        if not sets:
            return self.get_rule(rule_id)
        vals.append(rule_id)
        with self._lock:
            self.conn.execute(f"UPDATE rules SET {', '.join(sets)} WHERE id = ?", vals)
            self.conn.commit()
        return self.get_rule(rule_id)

    def delete_rule(self, rule_id: str) -> bool:
        with self._lock:
            self.conn.execute("DELETE FROM active_unlocks WHERE scope = 'rule' AND target_id = ?", (rule_id,))
            cur = self.conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
            self.conn.commit()
            return cur.rowcount > 0

    # ---------- Active Unlocks ----------
    def list_active_unlocks(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM active_unlocks ORDER BY expires_at_ms ASC").fetchall()
            return [dict(r) for r in rows]

    def add_unlock(
        self,
        scope: str,
        target_id: str,
        group_id: str,
        label: str,
        duration_secs: int,
        source: str = "ui",
        started_at_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        ts = started_at_ms if started_at_ms is not None else now_ms()
        expires = ts + int(duration_secs) * 1000
        uid = _new_id("unl")
        with self._lock:
            # Replace existing unlock for the same target cleanly
            self.conn.execute(
                "DELETE FROM active_unlocks WHERE scope = ? AND target_id = ?",
                (scope, target_id),
            )
            self.conn.execute(
                """
                INSERT INTO active_unlocks
                (id, scope, target_id, group_id, label, started_at_ms, expires_at_ms, duration_secs, warned, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (uid, scope, target_id, group_id, label, ts, expires, int(duration_secs), source),
            )
            self.conn.commit()
        return {
            "id": uid,
            "scope": scope,
            "target_id": target_id,
            "group_id": group_id,
            "label": label,
            "started_at_ms": ts,
            "expires_at_ms": expires,
            "duration_secs": int(duration_secs),
            "warned": 0,
            "source": source,
        }

    def mark_unlock_warned(self, unlock_id: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE active_unlocks SET warned = 1 WHERE id = ?", (unlock_id,))
            self.conn.commit()

    def remove_unlock(self, unlock_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.conn.execute("SELECT * FROM active_unlocks WHERE id = ?", (unlock_id,)).fetchone()
            if not row:
                return None
            self.conn.execute("DELETE FROM active_unlocks WHERE id = ?", (unlock_id,))
            self.conn.commit()
            return dict(row)

    def clear_all_unlocks(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [dict(r) for r in self.conn.execute("SELECT * FROM active_unlocks").fetchall()]
            self.conn.execute("DELETE FROM active_unlocks")
            self.conn.commit()
            return rows

    def get_last_lock_ts_for_group(self, group_id: str) -> Optional[int]:
        with self._lock:
            row = self.conn.execute(
                "SELECT ts_ms FROM events WHERE kind IN ('lock_auto', 'lock_manual', 'panic_lock') AND (group_id = ? OR group_id IS NULL) ORDER BY ts_ms DESC LIMIT 1",
                (group_id,),
            ).fetchone()
            return int(row["ts_ms"]) if row else None

    # ---------- Schedules ----------
    def list_schedules(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM schedules ORDER BY start_min ASC, created_at_ms ASC").fetchall()
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "days_mask": r["days_mask"],
                    "start_min": r["start_min"],
                    "end_min": r["end_min"],
                    "group_ids": json.loads(r["group_ids_json"]),
                    "strict": bool(r["strict"]),
                    "enabled": bool(r["enabled"]),
                    "created_at_ms": r["created_at_ms"],
                }
                for r in rows
            ]

    def create_schedule(self, data: Dict[str, Any]) -> Dict[str, Any]:
        sid = data.get("id") or _new_id("sch")
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO schedules
                (id, name, days_mask, start_min, end_min, group_ids_json, strict, enabled, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    data["name"].strip(),
                    int(data.get("days_mask", 127)),
                    int(data["start_min"]),
                    int(data["end_min"]),
                    json.dumps(data.get("group_ids", [])),
                    1 if data.get("strict", False) else 0,
                    1 if data.get("enabled", True) else 0,
                    now_ms(),
                ),
            )
            self.conn.commit()
        return [s for s in self.list_schedules() if s["id"] == sid][0]

    def update_schedule(self, sid: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sets = []
        vals = []
        if "name" in patch:
            sets.append("name = ?")
            vals.append(str(patch["name"]).strip())
        if "days_mask" in patch:
            sets.append("days_mask = ?")
            vals.append(int(patch["days_mask"]))
        if "start_min" in patch:
            sets.append("start_min = ?")
            vals.append(int(patch["start_min"]))
        if "end_min" in patch:
            sets.append("end_min = ?")
            vals.append(int(patch["end_min"]))
        if "group_ids" in patch:
            sets.append("group_ids_json = ?")
            vals.append(json.dumps(patch["group_ids"]))
        if "strict" in patch:
            sets.append("strict = ?")
            vals.append(1 if patch["strict"] else 0)
        if "enabled" in patch:
            sets.append("enabled = ?")
            vals.append(1 if patch["enabled"] else 0)
        if not sets:
            found = [s for s in self.list_schedules() if s["id"] == sid]
            return found[0] if found else None
        vals.append(sid)
        with self._lock:
            self.conn.execute(f"UPDATE schedules SET {', '.join(sets)} WHERE id = ?", vals)
            self.conn.commit()
        found = [s for s in self.list_schedules() if s["id"] == sid]
        return found[0] if found else None

    def delete_schedule(self, sid: str) -> bool:
        with self._lock:
            cur = self.conn.execute("DELETE FROM schedules WHERE id = ?", (sid,))
            self.conn.commit()
            return cur.rowcount > 0

    # ---------- Strict Focus Locks ----------
    def list_strict_locks(self, active_only: bool = True) -> List[Dict[str, Any]]:
        ts = now_ms()
        with self._lock:
            if active_only:
                rows = self.conn.execute(
                    "SELECT * FROM strict_locks WHERE expires_at_ms > ? ORDER BY expires_at_ms ASC",
                    (ts,),
                ).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM strict_locks ORDER BY expires_at_ms DESC").fetchall()
            return [
                {
                    "id": r["id"],
                    "label": r["label"],
                    "group_ids": json.loads(r["group_ids_json"]),
                    "lock_settings": bool(r["lock_settings"]),
                    "started_at_ms": r["started_at_ms"],
                    "expires_at_ms": r["expires_at_ms"],
                }
                for r in rows
            ]

    def create_strict_lock(
        self,
        label: str,
        group_ids: List[str],
        duration_secs: int,
        lock_settings: bool = True,
    ) -> Dict[str, Any]:
        ts = now_ms()
        expires = ts + int(duration_secs) * 1000
        lid = _new_id("str")
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO strict_locks (id, label, group_ids_json, lock_settings, started_at_ms, expires_at_ms)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (lid, label.strip() or "Strict Focus", json.dumps(group_ids), 1 if lock_settings else 0, ts, expires),
            )
            self.conn.commit()
        return {
            "id": lid,
            "label": label.strip() or "Strict Focus",
            "group_ids": group_ids,
            "lock_settings": bool(lock_settings),
            "started_at_ms": ts,
            "expires_at_ms": expires,
        }

    def prune_expired_strict_locks(self) -> List[Dict[str, Any]]:
        ts = now_ms()
        with self._lock:
            rows = self.conn.execute("SELECT * FROM strict_locks WHERE expires_at_ms <= ?", (ts,)).fetchall()
            if rows:
                self.conn.execute("DELETE FROM strict_locks WHERE expires_at_ms <= ?", (ts,))
                self.conn.commit()
            return [dict(r) for r in rows]

    # ---------- Resolved IP Cache ----------
    def save_resolved_ips(self, domain: str, entries: List[Tuple[str, int]]) -> None:
        ts = now_ms()
        with self._lock:
            for ip, fam in entries:
                self.conn.execute(
                    "INSERT OR REPLACE INTO resolved_ips (domain, ip, family, updated_at_ms) VALUES (?, ?, ?, ?)",
                    (domain.lower(), ip, fam, ts),
                )
            self.conn.commit()

    def get_resolved_ips_for_domains(self, domains: List[str]) -> List[Tuple[str, int]]:
        if not domains:
            return []
        placeholders = ",".join("?" for _ in domains)
        with self._lock:
            rows = self.conn.execute(
                f"SELECT DISTINCT ip, family FROM resolved_ips WHERE domain IN ({placeholders})",
                [d.lower() for d in domains],
            ).fetchall()
            return [(r["ip"], int(r["family"])) for r in rows]

    # ---------- Events & Insights ----------
    def log_event(
        self,
        kind: str,
        group_id: Optional[str] = None,
        rule_id: Optional[str] = None,
        label: str = "",
        duration_secs: Optional[int] = None,
        drift_ms: Optional[int] = None,
        detail: Optional[Dict[str, Any]] = None,
        ts_ms: Optional[int] = None,
    ) -> int:
        ts = ts_ms if ts_ms is not None else now_ms()
        with self._lock:
            cur = self.conn.execute(
                """
                INSERT INTO events (ts_ms, kind, group_id, rule_id, label, duration_secs, drift_ms, detail_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, kind, group_id, rule_id, label, duration_secs, drift_ms, json.dumps(detail or {})),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def list_events(self, limit: int = 100, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if kind:
                rows = self.conn.execute(
                    "SELECT * FROM events WHERE kind = ? ORDER BY ts_ms DESC LIMIT ?",
                    (kind, int(limit)),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM events ORDER BY ts_ms DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [
                {
                    "id": r["id"],
                    "ts_ms": r["ts_ms"],
                    "kind": r["kind"],
                    "group_id": r["group_id"],
                    "rule_id": r["rule_id"],
                    "label": r["label"],
                    "duration_secs": r["duration_secs"],
                    "drift_ms": r["drift_ms"],
                    "detail": json.loads(r["detail_json"] or "{}"),
                }
                for r in rows
            ]

    def get_insights(self, days: int = 14) -> Dict[str, Any]:
        ts = now_ms()
        local_now = datetime.datetime.now()
        start_of_today = datetime.datetime(local_now.year, local_now.month, local_now.day)
        today_start_ms = int(start_of_today.timestamp() * 1000)
        window_start_ms = int((start_of_today - datetime.timedelta(days=days - 1)).timestamp() * 1000)

        with self._lock:
            all_unlocks = self.conn.execute(
                "SELECT ts_ms, group_id, duration_secs, label FROM events WHERE kind = 'unlock' ORDER BY ts_ms ASC"
            ).fetchall()
            today_events = self.conn.execute(
                "SELECT * FROM events WHERE ts_ms >= ? ORDER BY ts_ms DESC",
                (today_start_ms,),
            ).fetchall()
            window_events = self.conn.execute(
                "SELECT * FROM events WHERE ts_ms >= ? ORDER BY ts_ms ASC",
                (window_start_ms,),
            ).fetchall()
            last_drift_row = self.conn.execute(
                "SELECT drift_ms, ts_ms FROM events WHERE kind = 'lock_auto' AND drift_ms IS NOT NULL ORDER BY ts_ms DESC LIMIT 1"
            ).fetchone()
            first_event_row = self.conn.execute("SELECT MIN(ts_ms) FROM events").fetchone()

        unlocks_today = [e for e in today_events if e["kind"] == "unlock"]
        blocked_today = [e for e in today_events if e["kind"] in ("blocked_tab", "blocked_app")]
        unlocked_secs_today = sum(int(e["duration_secs"] or 0) for e in today_events if e["kind"] in ("lock_auto", "lock_manual"))
        # Also include active unlocks elapsed today? Keep exact completed + ongoing estimate handled in UI.
        last_unlock_row = next((e for e in today_events if e["kind"] in ("lock_auto", "lock_manual")), None)

        # Streak calculations (time since last unlock, and longest clean gap)
        origin_ms = int(first_event_row[0]) if (first_event_row and first_event_row[0]) else ts
        if all_unlocks:
            last_unlock_ts = int(all_unlocks[-1]["ts_ms"])
            current_streak_secs = max(0, (ts - last_unlock_ts) // 1000)
            gaps = [int(all_unlocks[0]["ts_ms"]) - origin_ms]
            for i in range(1, len(all_unlocks)):
                gaps.append(int(all_unlocks[i]["ts_ms"]) - int(all_unlocks[i - 1]["ts_ms"]))
            gaps.append(ts - last_unlock_ts)
            longest_streak_secs = max(0, max(gaps) // 1000)
        else:
            current_streak_secs = max(0, (ts - origin_ms) // 1000)
            longest_streak_secs = current_streak_secs

        # 14-day series
        daily_map: Dict[str, Dict[str, Any]] = {}
        for i in range(days):
            d = (start_of_today - datetime.timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
            daily_map[d] = {"date": d, "unlock_secs": 0, "unlocks": 0, "blocked": 0}
        hourly_blocked = [0] * 24
        hourly_unlocks = [0] * 24
        group_secs: Dict[str, int] = {}

        for e in window_events:
            dt = datetime.datetime.fromtimestamp(e["ts_ms"] / 1000.0)
            day_key = dt.strftime("%Y-%m-%d")
            if e["kind"] == "unlock":
                if day_key in daily_map:
                    daily_map[day_key]["unlocks"] += 1
                hourly_unlocks[dt.hour] += 1
            elif e["kind"] in ("lock_auto", "lock_manual"):
                dur = int(e["duration_secs"] or 0)
                if day_key in daily_map:
                    daily_map[day_key]["unlock_secs"] += dur
                if e["group_id"]:
                    group_secs[e["group_id"]] = group_secs.get(e["group_id"], 0) + dur
            elif e["kind"] in ("blocked_tab", "blocked_app"):
                if day_key in daily_map:
                    daily_map[day_key]["blocked"] += 1
                hourly_blocked[dt.hour] += 1

        return {
            "current_streak_secs": current_streak_secs,
            "longest_streak_secs": longest_streak_secs,
            "unlocks_today": len(unlocks_today),
            "unlocks_week": sum(x["unlocks"] for x in list(daily_map.values())[-7:]),
            "unlocked_secs_today": unlocked_secs_today,
            "blocked_today": len(blocked_today),
            "blocked_window": sum(x["blocked"] for x in daily_map.values()),
            "last_unlock_secs": int(last_unlock_row["duration_secs"]) if (last_unlock_row and last_unlock_row["duration_secs"] is not None) else None,
            "last_lock_drift_ms": int(last_drift_row["drift_ms"]) if last_drift_row else None,
            "last_lock_drift_ts_ms": int(last_drift_row["ts_ms"]) if last_drift_row else None,
            "daily_series": list(daily_map.values()),
            "hourly_blocked": hourly_blocked,
            "hourly_unlocks": hourly_unlocks,
            "group_unlocked_secs": group_secs,
        }

    # ---------- Quotes ----------
    def list_quotes(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM quotes ORDER BY custom DESC, category ASC, id ASC").fetchall()
            return [
                {
                    "id": r["id"],
                    "category": r["category"],
                    "text": r["text"],
                    "custom": bool(r["custom"]),
                    "enabled": bool(r["enabled"]),
                }
                for r in rows
            ]

    def add_quote(self, text: str, category: str = "idle") -> Dict[str, Any]:
        qid = _new_id("q")
        with self._lock:
            self.conn.execute(
                "INSERT INTO quotes (id, category, text, custom, enabled) VALUES (?, ?, ?, 1, 1)",
                (qid, category, text.strip()),
            )
            self.conn.commit()
        return {"id": qid, "category": category, "text": text.strip(), "custom": True, "enabled": True}

    def update_quote(self, qid: str, patch: Dict[str, Any]) -> bool:
        sets, vals = [], []
        if "enabled" in patch:
            sets.append("enabled = ?")
            vals.append(1 if patch["enabled"] else 0)
        if "text" in patch:
            sets.append("text = ?")
            vals.append(str(patch["text"]).strip())
        if "category" in patch:
            sets.append("category = ?")
            vals.append(str(patch["category"]))
        if not sets:
            return False
        vals.append(qid)
        with self._lock:
            cur = self.conn.execute(f"UPDATE quotes SET {', '.join(sets)} WHERE id = ?", vals)
            self.conn.commit()
            return cur.rowcount > 0

    def delete_quote(self, qid: str) -> bool:
        with self._lock:
            cur = self.conn.execute("DELETE FROM quotes WHERE id = ?", (qid,))
            self.conn.commit()
            return cur.rowcount > 0

    # ---------- Backup / Export / Import ----------
    def export_config(self) -> Dict[str, Any]:
        return {
            "version": 1,
            "exported_at_ms": now_ms(),
            "groups": self.list_groups(),
            "schedules": self.list_schedules(),
            "quotes": [q for q in self.list_quotes() if q["custom"]],
            "settings": self.get_settings(),
        }

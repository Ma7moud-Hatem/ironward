"""Exact schedule evaluation, overnight windows, and strict lock logic."""

import datetime
from typing import Any, Dict, List, Optional, Set, Tuple


def is_schedule_active(schedule: Dict[str, Any], dt: datetime.datetime) -> bool:
    """Evaluate if schedule is active at local datetime dt.

    days_mask uses bit 0 = Monday .. bit 6 = Sunday (matching Python dt.weekday()).
    Supports overnight spans where start_min > end_min (e.g. 23:30 to 06:30).
    """
    if not schedule.get("enabled", True):
        return False
    days_mask = int(schedule.get("days_mask", 127))
    start_min = int(schedule.get("start_min", 0))
    end_min = int(schedule.get("end_min", 0))
    cur_min = dt.hour * 60 + dt.minute
    wd = dt.weekday()

    if start_min == end_min:
        return bool(days_mask & (1 << wd))

    if start_min < end_min:
        return bool(days_mask & (1 << wd)) and (start_min <= cur_min < end_min)

    # Overnight window: started today OR started yesterday and crosses midnight
    if cur_min >= start_min:
        return bool(days_mask & (1 << wd))
    prev_wd = (wd - 1) % 7
    return bool(days_mask & (1 << prev_wd)) and (cur_min < end_min)


def get_active_schedules(
    schedules: List[Dict[str, Any]],
    dt: Optional[datetime.datetime] = None,
) -> List[Dict[str, Any]]:
    now = dt or datetime.datetime.now()
    return [s for s in schedules if is_schedule_active(s, now)]


def evaluate_strict_state(
    group_id: str,
    group_strict_only: bool,
    schedules: List[Dict[str, Any]],
    strict_locks: List[Dict[str, Any]],
    now_epoch_ms: int,
    dt: Optional[datetime.datetime] = None,
) -> Tuple[bool, str]:
    """Return (is_strict_locked, reason) for a group."""
    if group_strict_only:
        return True, "Group is configured as Strict Lock Only."

    for lock in strict_locks:
        if int(lock.get("expires_at_ms", 0)) <= now_epoch_ms:
            continue
        targets = lock.get("group_ids") or []
        if not targets or group_id in targets:
            return True, f"Strict Focus Lock active: {lock.get('label', 'Strict Focus')}."

    for sched in get_active_schedules(schedules, dt):
        if not sched.get("strict"):
            continue
        targets = sched.get("group_ids") or []
        if not targets or group_id in targets:
            return True, f"Strict schedule active: {sched.get('name', 'Schedule')}."

    return False, ""


def is_settings_strict_locked(
    strict_locks: List[Dict[str, Any]],
    schedules: List[Dict[str, Any]],
    lock_settings_enabled: bool,
    now_epoch_ms: int,
    dt: Optional[datetime.datetime] = None,
) -> Tuple[bool, str]:
    if not lock_settings_enabled:
        return False, ""
    for lock in strict_locks:
        if int(lock.get("expires_at_ms", 0)) > now_epoch_ms and lock.get("lock_settings", True):
            return True, f"Settings locked by Strict Focus: {lock.get('label', 'Strict Focus')}."
    for sched in get_active_schedules(schedules, dt):
        if sched.get("strict"):
            return True, f"Settings locked by strict schedule: {sched.get('name', 'Schedule')}."
    return False, ""


def compute_effective_rules(
    groups: List[Dict[str, Any]],
    active_unlocks: List[Dict[str, Any]],
    now_epoch_ms: int,
) -> Dict[str, Any]:
    """Compute currently blocked vs unlocked domains, URL rules, keywords, and desktop apps."""
    unlocked_groups: Set[str] = set()
    unlocked_rules: Set[str] = set()
    for u in active_unlocks:
        if int(u.get("expires_at_ms", 0)) <= now_epoch_ms:
            continue
        if u["scope"] == "group":
            unlocked_groups.add(u["target_id"])
        elif u["scope"] == "rule":
            unlocked_rules.add(u["target_id"])

    blocked_domains: List[str] = []
    sub_map: Dict[str, bool] = {}
    blocked_url_rules: List[str] = []
    blocked_apps: List[str] = []
    browser_rules: List[Dict[str, Any]] = []
    unlocked_domains: List[str] = []

    for g in groups:
        if not g.get("enabled", True):
            continue
        g_unlocked = g["id"] in unlocked_groups
        for r in g.get("rules", []):
            if not r.get("enabled", True):
                continue
            r_unlocked = g_unlocked or (r["id"] in unlocked_rules)
            kind = r["kind"]
            if r_unlocked:
                if kind == "domain":
                    unlocked_domains.append(r["pattern"])
                continue
            if kind == "domain":
                blocked_domains.append(r["pattern"])
                sub_map[r["pattern"]] = bool(r.get("include_subdomains", True))
                browser_rules.append({
                    "id": r["id"],
                    "group_id": g["id"],
                    "group_name": g["name"],
                    "kind": "domain",
                    "pattern": r["pattern"],
                    "label": r.get("label") or r["pattern"],
                    "include_subdomains": bool(r.get("include_subdomains", True)),
                    "enabled": True,
                })
            elif kind == "url":
                blocked_url_rules.append(r["pattern"])
                browser_rules.append({
                    "id": r["id"],
                    "group_id": g["id"],
                    "group_name": g["name"],
                    "kind": "url",
                    "pattern": r["pattern"],
                    "label": r.get("label") or r["pattern"],
                    "enabled": True,
                })
            elif kind == "keyword":
                browser_rules.append({
                    "id": r["id"],
                    "group_id": g["id"],
                    "group_name": g["name"],
                    "kind": "keyword",
                    "pattern": r["pattern"],
                    "label": r.get("label") or r["pattern"],
                    "enabled": True,
                })
            elif kind == "app":
                blocked_apps.append(r["pattern"])

    return {
        "blocked_domains": sorted(set(blocked_domains)),
        "sub_map": sub_map,
        "blocked_url_rules": sorted(set(blocked_url_rules)),
        "blocked_apps": sorted(set(blocked_apps)),
        "browser_rules": browser_rules,
        "unlocked_domains": sorted(set(unlocked_domains)),
    }


def next_schedule_summary(group_id: str, schedules: List[Dict[str, Any]], dt: Optional[datetime.datetime] = None) -> Optional[str]:
    """Return compact label of active or next schedule covering group_id."""
    now = dt or datetime.datetime.now()
    for s in get_active_schedules(schedules, now):
        targets = s.get("group_ids") or []
        if not targets or group_id in targets:
            sh, sm = divmod(int(s["start_min"]), 60)
            eh, em = divmod(int(s["end_min"]), 60)
            return f"{s['name']} {sh:02d}:{sm:02d}–{eh:02d}:{em:02d}"
    for s in schedules:
        if not s.get("enabled", True):
            continue
        targets = s.get("group_ids") or []
        if not targets or group_id in targets:
            sh, sm = divmod(int(s["start_min"]), 60)
            eh, em = divmod(int(s["end_min"]), 60)
            return f"{s['name']} {sh:02d}:{sm:02d}–{eh:02d}:{em:02d}"
    return None

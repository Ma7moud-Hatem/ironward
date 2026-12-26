"""Dignified, non-generic feedback & reflection engine for Ironward."""

import random
from typing import Any, Dict, List, Optional


DEFAULT_QUOTES: List[Dict[str, str]] = [
    # streak
    {"category": "streak", "text": "Discipline compounds quietly. Most of the work is never seen."},
    {"category": "streak", "text": "What you refuse to open keeps the day sharp."},
    {"category": "streak", "text": "Consistency is quieter than willpower, and far stronger."},
    {"category": "streak", "text": "A clean streak is just a series of ordinary decisions done right."},
    {"category": "streak", "text": "Every impulse you let pass leaves your attention intact."},
    {"category": "streak", "text": "Standards hold when the mood changes. Keep the line."},
    # clean_return
    {"category": "clean_return", "text": "Closed on schedule. That is how deliberate access looks."},
    {"category": "clean_return", "text": "In for the answer, out on the bell. Clean work."},
    {"category": "clean_return", "text": "A timer obeyed builds more trust than a lock imposed."},
    {"category": "clean_return", "text": "Short window, clean exit. Return to what matters."},
    {"category": "clean_return", "text": "Notice how quiet the mind stays when a check ends on time."},
    {"category": "clean_return", "text": "You took what you needed and left before the feed took you."},
    # repeated_unlock
    {"category": "repeated_unlock", "text": "Pause before typing. Do you need the site, or just an escape from friction?"},
    {"category": "repeated_unlock", "text": "Boredom is usually the doorway to the work you came to do."},
    {"category": "repeated_unlock", "text": "Notice the trigger right before you reach for the oath."},
    {"category": "repeated_unlock", "text": "Nothing important lives behind another two-minute scroll."},
    {"category": "repeated_unlock", "text": "The oath is not paperwork. Mean it, or close the gate."},
    {"category": "repeated_unlock", "text": "If you are tired, rest directly — don't numb out in a feed."},
    # strict_mode
    {"category": "strict_mode", "text": "Hard boundaries free the mind from negotiating with itself."},
    {"category": "strict_mode", "text": "When the option is gone, energy returns to the task."},
    {"category": "strict_mode", "text": "Guardrails do not weaken autonomy. They protect it."},
    {"category": "strict_mode", "text": "Calm execution happens inside closed doors."},
    {"category": "strict_mode", "text": "Lock the distractions, then let the clock work for you."},
    # idle
    {"category": "idle", "text": "Attention is finite capital. Allocate it on purpose."},
    {"category": "idle", "text": "Build something that still matters when you close the laptop."},
    {"category": "idle", "text": "Urgent feeds rarely carry anything worth remembering next week."},
    {"category": "idle", "text": "Depth takes an uninterrupted runway. Protect yours."},
    {"category": "idle", "text": "A good blocker is quiet until you test it."},
    {"category": "idle", "text": "Clarity follows subtraction."},
    {"category": "idle", "text": "Do the hard hour first. The rest of the day gets lighter."},
    {"category": "idle", "text": "Friction in the right place removes regret later."},
    {"category": "idle", "text": "Small leaks sink long afternoons. Keep the seals tight."},
    {"category": "idle", "text": "Focus is not intensity; it is refusal to split."},
    {"category": "idle", "text": "Protect your first hour and the rest stops drifting."},
    {"category": "idle", "text": "Serious tools leave no ambiguity when the bell rings."},
    {"category": "idle", "text": "Choose the day deliberately, one closed tab at a time."},
]


def _format_duration_short(secs: int) -> str:
    if secs < 60:
        return f"{secs}s"
    mins, rem = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m {rem:02d}s" if rem else f"{mins}m"
    hours, rmins = divmod(mins, 60)
    return f"{hours}h {rmins}m"


def select_feedback_message(
    stats: Dict[str, Any],
    quotes: List[Dict[str, Any]],
    recent_texts: Optional[List[str]] = None,
    dynamic_enabled: bool = True,
    force_rotate: bool = False,
) -> Dict[str, str]:
    """Return a context-aware, non-repetitive feedback reflection."""
    recent = set(recent_texts or [])
    unlocks_today = int(stats.get("unlocks_today", 0))
    streak_hours = int(stats.get("current_streak_secs", 0)) // 3600
    last_unlock_secs = stats.get("last_unlock_secs")
    strict_active = bool(stats.get("strict_active", False))
    blocked_today = int(stats.get("blocked_today", 0))

    # Build grounded dynamic observation candidates when enabled
    dynamic_candidates: List[Dict[str, str]] = []
    if dynamic_enabled:
        if strict_active:
            dynamic_candidates.append({
                "category": "strict_mode",
                "text": "Strict Lock is engaged. Nothing left to negotiate — execute.",
                "source": "live",
            })
        if streak_hours >= 24:
            days = streak_hours // 24
            dynamic_candidates.append({
                "category": "streak",
                "text": f"{days} day{'s' if days != 1 else ''} without breaking lock. Discipline compounds quietly.",
                "source": "live",
            })
        if last_unlock_secs is not None and 0 < int(last_unlock_secs) <= 120:
            dynamic_candidates.append({
                "category": "clean_return",
                "text": f"Last check closed on time at {_format_duration_short(int(last_unlock_secs))}. Keep that standard.",
                "source": "live",
            })
        if unlocks_today >= 3:
            dynamic_candidates.append({
                "category": "repeated_unlock",
                "text": f"Unlock #{unlocks_today + 1} would be next today. Pause and name what you actually need.",
                "source": "live",
            })
        if blocked_today >= 5:
            dynamic_candidates.append({
                "category": "streak",
                "text": f"{blocked_today} reflexive checks stopped at the gate today. That attention stayed yours.",
                "source": "live",
            })

    if dynamic_candidates and not force_rotate:
        fresh_dyn = [c for c in dynamic_candidates if c["text"] not in recent]
        if fresh_dyn:
            return fresh_dyn[0]

    # Pick category matching current behavior
    if strict_active:
        target_cat = "strict_mode"
    elif unlocks_today >= 3:
        target_cat = "repeated_unlock"
    elif last_unlock_secs is not None and 0 < int(last_unlock_secs) <= 120:
        target_cat = "clean_return"
    elif streak_hours >= 24:
        target_cat = "streak"
    else:
        target_cat = "idle"

    enabled_quotes = [q for q in quotes if q.get("enabled", True)]
    if not enabled_quotes:
        enabled_quotes = [{"text": q["text"], "category": q["category"], "custom": False} for q in DEFAULT_QUOTES]

    cat_pool = [q for q in enabled_quotes if q.get("category") == target_cat and q["text"] not in recent]
    if not cat_pool:
        cat_pool = [q for q in enabled_quotes if q["text"] not in recent]
    if not cat_pool:
        cat_pool = enabled_quotes

    # Give custom user-authored quotes slight priority when rotating
    custom_fresh = [q for q in cat_pool if q.get("custom")]
    pool = custom_fresh if (custom_fresh and random.random() < 0.45) else cat_pool
    chosen = random.choice(pool)
    return {
        "category": chosen.get("category", target_cat),
        "text": chosen["text"],
        "source": "custom" if chosen.get("custom") else "curated",
    }

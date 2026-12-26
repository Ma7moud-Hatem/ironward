"""Read-only importer for existing /usr/local/bin/{block,unblock}-* scripts.

Never modifies, moves, or deletes the legacy scripts.
"""

import os
import re
from typing import Dict, List, Optional


LEGACY_SPECS = [
    {
        "script": "/usr/local/bin/unblock-fb",
        "domain": "facebook.com",
        "group_key": "social",
        "label": "Facebook",
        "default_oath": "والله العظيم انا واعي اني بفتح فيسبوك",
        "default_unlock_secs": 60,
    },
    {
        "script": "/usr/local/bin/unblock-tiktok",
        "domain": "tiktok.com",
        "group_key": "social",
        "label": "TikTok",
        "default_oath": "والله العظيم انا واعي اني بفتح تيكتوك",
        "default_unlock_secs": 60,
    },
    {
        "script": "/usr/local/bin/unblock-youtube",
        "domain": "youtube.com",
        "group_key": "video",
        "label": "YouTube",
        "default_oath": "والله العظيم انا واعي وعارف اني بفتح يوتيوب",
        "default_unlock_secs": 60,
    },
]

# Universal Arabic oath templates (used both for seeding and live DB migration)
UNIVERSAL_RULE_OATHS = {
    "r_facebook": "والله العظيم انا واعي اني بفتح فيسبوك",
    "r_tiktok": "والله العظيم انا واعي اني بفتح تيكتوك",
    "r_whatsapp_web": "والله العظيم انا واعي اني بفتح واتساب",
    "r_messenger": "والله العظيم انا واعي اني بفتح ماسنجر",
    "r_instagram": "والله العظيم انا واعي اني بفتح انستجرام",
    "r_x": "والله العظيم انا واعي اني بفتح اكس",
    "r_reddit": "والله العظيم انا واعي اني بفتح ريديت",
    "r_youtube": "والله العظيم انا واعي وعارف اني بفتح يوتيوب",
    "r_yt_shorts": "والله العظيم انا واعي اني بفتح يوتيوب شورتس",
    "r_discord": "والله العظيم انا واعي اني بفتح ديسكورد",
    "r_steam": "والله العظيم انا واعي اني بفتح ستيم",
    "r_telegram": "والله العظيم انا واعي اني بفتح تيليجرام",
}

UNIVERSAL_GROUP_OATHS = {
    "social": "والله العظيم انا واعي اني بفتح مواقع السوشيال",
    "video": "والله العظيم انا واعي وعارف اني بفتح يوتيوب",
    "apps": "والله العظيم انا واعي اني بفتح ابلكيشن مشتت",
}

SETTINGS_WEAKEN_OATH = "والله العظيم انا واعي اني بخفف الحماية"
SCHEDULE_WEAKEN_OATH = "والله العظيم انا واعي اني بعطل الجدول ده"
DEFAULT_CUSTOM_GROUP_OATH = "والله العظيم انا واعي اني بفتح المجموعة دي"


def _extract_oath_from_script(path: str) -> Optional[str]:
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
    except OSError:
        return None

    m = re.search(r'target\s*=\s*"([^"]+)"', content)
    if m:
        return m.group(1).strip()

    m = re.search(r'\[\s*"\$confirmation"\s*!=\s*"([^"]+)"\s*\]', content)
    if m:
        return m.group(1).strip()
    return None


def inspect_legacy_scripts() -> List[Dict]:
    """Read-only scan returning discovered scripts and extracted oath phrases."""
    results: List[Dict] = []
    for spec in LEGACY_SPECS:
        found = os.path.isfile(spec["script"])
        oath = _extract_oath_from_script(spec["script"]) if found else None
        results.append({
            "script": spec["script"],
            "found": found,
            "domain": spec["domain"],
            "label": spec["label"],
            "group_key": spec["group_key"],
            "oath_phrase": oath or spec["default_oath"],
            "default_unlock_secs": spec["default_unlock_secs"],
        })
    return results


def build_default_seed() -> Dict:
    """Return initial groups + flexible rules seeded with Arabic oaths (legacy scripts read-only)."""
    legacy = {item["domain"]: item for item in inspect_legacy_scripts()}
    fb_oath = legacy["facebook.com"]["oath_phrase"]
    tt_oath = UNIVERSAL_RULE_OATHS["r_tiktok"]
    yt_oath = legacy["youtube.com"]["oath_phrase"]

    groups = [
        {
            "id": "social",
            "name": "Social",
            "color": "cobalt",
            "oath_phrase": UNIVERSAL_GROUP_OATHS["social"],
            "max_unlock_secs": 1800,
            "default_unlock_secs": 60,
            "cooldown_secs": 0,
            "enabled": True,
            "strict_only": False,
            "sort_order": 0,
            "rules": [
                {
                    "id": "r_facebook",
                    "kind": "domain",
                    "pattern": "facebook.com",
                    "label": "Facebook",
                    "include_subdomains": True,
                    "enabled": True,
                    "oath_phrase": fb_oath,
                },
                {
                    "id": "r_tiktok",
                    "kind": "domain",
                    "pattern": "tiktok.com",
                    "label": "TikTok",
                    "include_subdomains": True,
                    "enabled": True,
                    "oath_phrase": tt_oath,
                },
                {
                    "id": "r_whatsapp_web",
                    "kind": "domain",
                    "pattern": "web.whatsapp.com",
                    "label": "WhatsApp Web",
                    "include_subdomains": True,
                    "enabled": False,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_whatsapp_web"],
                },
                {
                    "id": "r_messenger",
                    "kind": "domain",
                    "pattern": "messenger.com",
                    "label": "Messenger",
                    "include_subdomains": True,
                    "enabled": False,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_messenger"],
                },
                {
                    "id": "r_instagram",
                    "kind": "domain",
                    "pattern": "instagram.com",
                    "label": "Instagram",
                    "include_subdomains": True,
                    "enabled": False,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_instagram"],
                },
                {
                    "id": "r_x",
                    "kind": "domain",
                    "pattern": "x.com",
                    "label": "X / Twitter",
                    "include_subdomains": True,
                    "enabled": False,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_x"],
                },
                {
                    "id": "r_reddit",
                    "kind": "domain",
                    "pattern": "reddit.com",
                    "label": "Reddit",
                    "include_subdomains": True,
                    "enabled": False,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_reddit"],
                },
            ],
        },
        {
            "id": "video",
            "name": "Video",
            "color": "copper",
            "oath_phrase": UNIVERSAL_GROUP_OATHS["video"],
            "max_unlock_secs": 1800,
            "default_unlock_secs": 60,
            "cooldown_secs": 0,
            "enabled": True,
            "strict_only": False,
            "sort_order": 1,
            "rules": [
                {
                    "id": "r_youtube",
                    "kind": "domain",
                    "pattern": "youtube.com",
                    "label": "YouTube",
                    "include_subdomains": True,
                    "enabled": True,
                    "oath_phrase": yt_oath,
                },
                {
                    "id": "r_yt_shorts",
                    "kind": "url",
                    "pattern": "youtube.com/shorts",
                    "label": "YouTube Shorts",
                    "include_subdomains": True,
                    "enabled": True,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_yt_shorts"],
                },
            ],
        },
        {
            "id": "apps",
            "name": "Desktop Apps",
            "color": "teal",
            "oath_phrase": UNIVERSAL_GROUP_OATHS["apps"],
            "max_unlock_secs": 1800,
            "default_unlock_secs": 300,
            "cooldown_secs": 0,
            "enabled": True,
            "strict_only": False,
            "sort_order": 2,
            "rules": [
                {
                    "id": "r_discord",
                    "kind": "app",
                    "pattern": "discord",
                    "label": "Discord",
                    "include_subdomains": False,
                    "enabled": False,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_discord"],
                },
                {
                    "id": "r_steam",
                    "kind": "app",
                    "pattern": "steam",
                    "label": "Steam",
                    "include_subdomains": False,
                    "enabled": False,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_steam"],
                },
                {
                    "id": "r_telegram",
                    "kind": "app",
                    "pattern": "telegram-desktop",
                    "label": "Telegram",
                    "include_subdomains": False,
                    "enabled": False,
                    "oath_phrase": UNIVERSAL_RULE_OATHS["r_telegram"],
                },
            ],
        },
    ]

    return {
        "groups": groups,
        "legacy_found": [item for item in legacy.values() if item["found"]],
    }

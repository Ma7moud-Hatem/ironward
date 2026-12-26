"""Shared URL, domain, keyword, and process matching helpers (Python 3.8+).

Mirrors extension/shared/matcher.js so system and browser layers make identical
blocking decisions.
"""

import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse


IGNORED_SCHEMES = ("chrome://", "chrome-extension://", "about:", "moz-extension://", "edge://", "file://")
IRONWARD_LOCAL_HOSTS = ("127.0.0.1:47821", "localhost:47821")


def normalize_domain(raw: str) -> str:
    value = (raw or "").strip().lower()
    if "://" in value:
        parsed = urlparse(value)
        value = parsed.hostname or ""
    else:
        value = value.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        if ":" in value and not value.startswith("["):
            value = value.split(":", 1)[0]
    value = value.strip(".")
    if value.startswith("www.") and len(value) > 4:
        # Keep exact host if user explicitly wants www-only? No, apex covers www when include_subdomains=True.
        pass
    return value


def normalize_url_pattern(raw: str) -> str:
    value = (raw or "").strip().lower()
    if "://" in value:
        parsed = urlparse(value)
        host = (parsed.hostname or "").strip(".")
        path = parsed.path or ""
        query = ("?" + parsed.query) if parsed.query else ""
        value = host + path + query
    if value.startswith("www."):
        value = value[4:]
    return value.rstrip("/")


def is_safe_internal_url(url: str) -> bool:
    if not url:
        return True
    low = url.strip().lower()
    if any(low.startswith(s) for s in IGNORED_SCHEMES):
        return True
    try:
        parsed = urlparse(low)
        netloc = (parsed.netloc or "").lower()
        if any(netloc == h for h in IRONWARD_LOCAL_HOSTS):
            return True
    except Exception:
        return False
    return False


def match_domain(hostname: str, pattern: str, include_subdomains: bool = True) -> bool:
    host = (hostname or "").strip().lower().strip(".")
    pat = normalize_domain(pattern)
    if not host or not pat:
        return False
    if host == pat:
        return True
    if include_subdomains and host.endswith("." + pat):
        return True
    return False


def match_url_pattern(url: str, pattern: str) -> bool:
    pat = normalize_url_pattern(pattern)
    if not pat:
        return False
    try:
        parsed = urlparse((url or "").strip().lower())
    except Exception:
        return False
    host = (parsed.hostname or "").strip(".")
    if host.startswith("www."):
        host = host[4:]
    target = (host + (parsed.path or "") + (("?" + parsed.query) if parsed.query else "")).rstrip("/")
    if target == pat:
        return True
    if "/" in pat:
        pat_host, pat_path = pat.split("/", 1)
        pat_path = "/" + pat_path
        host_ok = host == pat_host or host.endswith("." + pat_host)
        full_path = (parsed.path or "") + (("?" + parsed.query) if parsed.query else "")
        path_ok = full_path == pat_path or full_path.startswith(pat_path + "/") or full_path.startswith(pat_path + "?")
        return host_ok and path_ok
    return host == pat or host.endswith("." + pat)


def match_keyword(url: str, title: str, keyword: str) -> bool:
    kw = (keyword or "").strip().lower()
    if not kw:
        return False
    haystack = ((url or "") + " " + (title or "")).lower()
    return kw in haystack


def find_matching_rule(
    rules: List[Dict],
    url: str,
    title: str = "",
) -> Optional[Dict]:
    if is_safe_internal_url(url):
        return None
    try:
        parsed = urlparse(url.strip())
        hostname = (parsed.hostname or "").lower()
    except Exception:
        return None
    if not hostname:
        return None

    for rule in rules:
        if not rule.get("enabled", True):
            continue
        kind = rule.get("kind")
        pattern = rule.get("pattern", "")
        if kind == "domain":
            if match_domain(hostname, pattern, bool(rule.get("include_subdomains", True))):
                return rule
        elif kind == "url":
            if match_url_pattern(url, pattern):
                return rule
        elif kind == "keyword":
            if match_keyword(url, title, pattern):
                return rule
    return None


def match_process(comm: str, cmdline: str, exe_name: str, pattern: str) -> bool:
    """Match a desktop app process safely using normalized binary/comm token."""
    pat = (pattern or "").strip().lower()
    if not pat:
        return False
    comm_l = (comm or "").strip().lower()
    exe_l = (exe_name or "").strip().lower()
    if comm_l == pat or exe_l == pat:
        return True
    # Strip trailing version/bin wrappers cautiously: allow exact word match in cmdline basename
    pat_re = re.compile(r"(?:^|/|\s)" + re.escape(pat) + r"(?:$|\s|\.appimage|\.bin|\.sh)", re.IGNORECASE)
    if cmdline and pat_re.search(cmdline):
        # Never accidentally match python/bash editing a file or ironward itself
        low_cmd = cmdline.lower()
        if "ironward" in low_cmd:
            return False
        first_token = low_cmd.strip().split(" ", 1)[0]
        if first_token.endswith("/" + pat) or first_token == pat:
            return True
    return False


def validate_rule_pattern(kind: str, raw_pattern: str) -> Tuple[bool, str, str]:
    """Validate and normalize a rule pattern. Returns (ok, normalized, error)."""
    if kind not in ("domain", "url", "keyword", "app"):
        return False, "", "Invalid rule type."
    text = (raw_pattern or "").strip()
    if not text:
        return False, "", "Pattern cannot be empty."
    if len(text) > 256:
        return False, "", "Pattern is too long."

    if kind == "domain":
        norm = normalize_domain(text)
        if not norm or "." not in norm or not re.match(r"^[a-z0-9.-]+$", norm):
            return False, "", "Enter a valid domain such as facebook.com or web.whatsapp.com."
        if norm in ("localhost", "127.0.0.1", "0.0.0.0"):
            return False, "", "Cannot block loopback addresses."
        return True, norm, ""

    if kind == "url":
        norm = normalize_url_pattern(text)
        if not norm or "/" not in norm:
            return False, "", "URL rule should include a host and path, e.g. youtube.com/shorts."
        host_part = norm.split("/", 1)[0]
        if "." not in host_part:
            return False, "", "URL rule needs a valid domain before the path."
        return True, norm, ""

    if kind == "keyword":
        norm = text.lower()
        if len(norm) < 2:
            return False, "", "Keyword must be at least 2 characters."
        return True, norm, ""

    # app
    norm = text.strip().lower()
    if norm.startswith("ironward"):
        return False, "", "Ironward cannot block itself."
    if not re.match(r"^[a-z0-9._+-]+$", norm):
        return False, "", "Use a process/binary name like discord, steam, or telegram-desktop."
    return True, norm, ""

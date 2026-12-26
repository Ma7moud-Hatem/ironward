"""Managed Chrome & Firefox enterprise policy writer and health checker."""

import json
import os
import tempfile
from typing import Any, Dict, List, Tuple

from . import CHROME_POLICY_PATH, FIREFOX_POLICY_PATH


def _write_json_atomic(path: str, payload: Dict[str, Any]) -> None:
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".ironward-pol-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def build_chrome_policy(
    blocked_domains: List[str],
    url_rules: List[str],
    enable_url_blocklist: bool = False,
) -> Dict[str, Any]:
    policy: Dict[str, Any] = {
        "DnsOverHttpsMode": "off",
        "BuiltInDnsClientEnabled": False,
        "QuicAllowed": False,
    }
    if enable_url_blocklist:
        blocklist: List[str] = []
        for d in blocked_domains:
            blocklist.append(d)
            blocklist.append(f"*.{d}")
        for u in url_rules:
            blocklist.append(u)
        policy["URLBlocklist"] = sorted(set(blocklist))
    return policy


def build_firefox_policy(
    blocked_domains: List[str],
    url_rules: List[str],
    existing: Dict[str, Any],
    enable_filter: bool = False,
) -> Dict[str, Any]:
    merged = json.loads(json.dumps(existing or {}))
    policies = merged.setdefault("policies", {})
    policies["DNSOverHTTPS"] = {
        "Enabled": False,
        "Locked": True,
    }
    if enable_filter:
        patterns: List[str] = []
        for d in blocked_domains:
            patterns.append(f"*://{d}/*")
            patterns.append(f"*://*.{d}/*")
        for u in url_rules:
            patterns.append(f"*://{u}*")
            patterns.append(f"*://www.{u}*")
        policies["WebsiteFilter"] = {
            "Block": sorted(set(patterns)),
        }
    else:
        policies.pop("WebsiteFilter", None)
    return merged


def sync_browser_policies(
    enabled: bool,
    blocked_domains: List[str],
    url_rules: List[str],
    chrome_url_blocklist: bool = False,
) -> Dict[str, Tuple[bool, str]]:
    results: Dict[str, Tuple[bool, str]] = {}

    # Chrome managed policy (isolated file ironward.json)
    if enabled:
        try:
            pol = build_chrome_policy(blocked_domains, url_rules, enable_url_blocklist=chrome_url_blocklist)
            _write_json_atomic(CHROME_POLICY_PATH, pol)
            results["chrome"] = (True, CHROME_POLICY_PATH)
        except OSError as exc:
            results["chrome"] = (False, str(exc))
    else:
        if os.path.exists(CHROME_POLICY_PATH):
            try:
                os.unlink(CHROME_POLICY_PATH)
            except OSError as exc:
                results["chrome"] = (False, str(exc))
        results.setdefault("chrome", (True, "disabled"))

    # Firefox policies.json (preserve unrelated keys)
    existing_ff: Dict[str, Any] = {}
    if os.path.isfile(FIREFOX_POLICY_PATH):
        try:
            with open(FIREFOX_POLICY_PATH, "r", encoding="utf-8") as f:
                existing_ff = json.load(f)
        except Exception:
            existing_ff = {}

    if enabled:
        try:
            merged = build_firefox_policy(
                blocked_domains, url_rules, existing_ff, enable_filter=chrome_url_blocklist
            )
            _write_json_atomic(FIREFOX_POLICY_PATH, merged)
            results["firefox"] = (True, FIREFOX_POLICY_PATH)
        except OSError as exc:
            results["firefox"] = (False, str(exc))
    else:
        if os.path.isfile(FIREFOX_POLICY_PATH) and "policies" in existing_ff:
            existing_ff["policies"].pop("DNSOverHTTPS", None)
            existing_ff["policies"].pop("WebsiteFilter", None)
            try:
                if existing_ff["policies"]:
                    _write_json_atomic(FIREFOX_POLICY_PATH, existing_ff)
                else:
                    os.unlink(FIREFOX_POLICY_PATH)
            except OSError:
                pass
        results["firefox"] = (True, "disabled")

    return results


def verify_browser_policies() -> Dict[str, Dict[str, Any]]:
    status: Dict[str, Dict[str, Any]] = {
        "chrome": {"ok": False, "path": CHROME_POLICY_PATH, "detail": "Not installed"},
        "firefox": {"ok": False, "path": FIREFOX_POLICY_PATH, "detail": "Not installed"},
    }
    if os.path.isfile(CHROME_POLICY_PATH):
        try:
            with open(CHROME_POLICY_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            doh_off = data.get("DnsOverHttpsMode") == "off"
            dns_os = data.get("BuiltInDnsClientEnabled") is False
            status["chrome"] = {
                "ok": doh_off and dns_os,
                "path": CHROME_POLICY_PATH,
                "detail": "DoH off · OS DNS enforced" if (doh_off and dns_os) else "Incomplete policy keys",
            }
        except Exception as exc:
            status["chrome"]["detail"] = f"Parse error: {exc}"

    if os.path.isfile(FIREFOX_POLICY_PATH):
        try:
            with open(FIREFOX_POLICY_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            doh = data.get("policies", {}).get("DNSOverHTTPS", {})
            ok = doh.get("Enabled") is False and doh.get("Locked") is True
            status["firefox"] = {
                "ok": ok,
                "path": FIREFOX_POLICY_PATH,
                "detail": "DoH off & locked" if ok else "DoH policy incomplete",
            }
        except Exception as exc:
            status["firefox"]["detail"] = f"Parse error: {exc}"

    return status

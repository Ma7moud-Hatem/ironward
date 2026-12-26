"""Automated unit tests for Ironward enforcement, oath, scheduler, and API."""

import asyncio
import datetime
import json
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from daemon import HOSTS_BEGIN, HOSTS_END
from daemon.db import IronwardDB
from daemon.enforcement import expand_domains, read_hosts_block, render_hosts_content, write_hosts_atomic
from daemon.ironward_daemon import IronwardDaemon
from daemon.matcher import find_matching_rule, match_domain, match_process, match_url_pattern, validate_rule_pattern
from daemon.oath import OathChallengeManager, normalize_oath_text
from daemon.policies import build_chrome_policy, build_firefox_policy
from daemon.quotes import DEFAULT_QUOTES, select_feedback_message
from daemon.scheduler import compute_effective_rules, evaluate_strict_state, is_schedule_active


class TestEnforcement(unittest.TestCase):
    def test_hosts_fencing_preserves_unrelated_and_ipv6(self) -> None:
        base = "127.0.0.1 localhost\n127.0.1.1 devbox\n# custom note\n127.0.0.1 tiktok.com\n"
        out = render_hosts_content(base, ["facebook.com", "www.facebook.com"])
        self.assertIn("127.0.0.1 localhost", out)
        self.assertIn("127.0.0.1 tiktok.com", out)
        self.assertIn(HOSTS_BEGIN, out)
        self.assertIn("0.0.0.0 facebook.com", out)
        self.assertIn("::1 facebook.com", out)
        self.assertIn("::1 www.facebook.com", out)
        self.assertIn(HOSTS_END, out)

        # Idempotent clear removes only Ironward block
        cleared = render_hosts_content(out, [])
        self.assertNotIn(HOSTS_BEGIN, cleared)
        self.assertIn("127.0.0.1 tiktok.com", cleared)

    def test_write_hosts_atomic_tempfile(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hp = os.path.join(td, "hosts")
            with open(hp, "w", encoding="utf-8") as f:
                f.write("127.0.0.1 localhost\n")
            changed = write_hosts_atomic(["youtube.com", "youtu.be"], hp)
            self.assertTrue(changed)
            changed_again = write_hosts_atomic(["youtube.com", "youtu.be"], hp)
            self.assertFalse(changed_again)
            self.assertEqual(read_hosts_block(hp), ["youtu.be", "youtube.com"])

    def test_expand_domains(self) -> None:
        exp = expand_domains(["facebook.com", "youtube.com"])
        self.assertIn("m.facebook.com", exp)
        self.assertIn("web.facebook.com", exp)
        self.assertIn("fb.com", exp)
        self.assertIn("youtu.be", exp)
        self.assertIn("music.youtube.com", exp)

    def test_policy_generators(self) -> None:
        cp = build_chrome_policy(["facebook.com"], ["youtube.com/shorts"], enable_url_blocklist=True)
        self.assertEqual(cp["DnsOverHttpsMode"], "off")
        self.assertFalse(cp["BuiltInDnsClientEnabled"])
        self.assertIn("*.facebook.com", cp["URLBlocklist"])
        ff = build_firefox_policy(["facebook.com"], ["youtube.com/shorts"], {"policies": {"DisableTelemetry": True}}, True)
        self.assertTrue(ff["policies"]["DisableTelemetry"])
        self.assertFalse(ff["policies"]["DNSOverHTTPS"]["Enabled"])
        self.assertTrue(ff["policies"]["DNSOverHTTPS"]["Locked"])


class TestMatcher(unittest.TestCase):
    def test_domain_and_url_matching(self) -> None:
        self.assertTrue(match_domain("m.facebook.com", "facebook.com", True))
        self.assertFalse(match_domain("notfacebook.com", "facebook.com", True))
        self.assertTrue(match_url_pattern("https://www.youtube.com/shorts/abc123", "youtube.com/shorts"))
        self.assertFalse(match_url_pattern("https://www.youtube.com/watch?v=abc", "youtube.com/shorts"))
        rules = [
            {"id": "r1", "kind": "domain", "pattern": "facebook.com", "enabled": True, "include_subdomains": True},
            {"id": "r2", "kind": "keyword", "pattern": "reels", "enabled": True},
        ]
        self.assertEqual(find_matching_rule(rules, "https://web.facebook.com/")["id"], "r1")
        self.assertEqual(find_matching_rule(rules, "https://example.com/feed", "Watch Reels")["id"], "r2")
        self.assertIsNone(find_matching_rule(rules, "http://127.0.0.1:47821/", "Ironward"))

    def test_process_matcher_safe(self) -> None:
        self.assertTrue(match_process("Discord", "/usr/share/discord/Discord", "Discord", "discord"))
        self.assertFalse(match_process("python3", "python3 /opt/ironward/daemon/ironward_daemon.py discord", "python3", "discord"))

    def test_validate_rule_pattern(self) -> None:
        ok, norm, _ = validate_rule_pattern("domain", "https://Web.WhatsApp.com/foo")
        self.assertTrue(ok)
        self.assertEqual(norm, "web.whatsapp.com")
        ok2, _, _ = validate_rule_pattern("domain", "localhost")
        self.assertFalse(ok2)


class TestOath(unittest.TestCase):
    def test_arabic_oath_and_anti_paste_speed_floor(self) -> None:
        mgr = OathChallengeManager()
        phrase = "والله العظيم انا واعي اني بفتح فيسبوك"
        ch = mgr.create_challenge("rule", "r_facebook", phrase)

        # Too fast (simulated paste) -> rejected and nonce burned
        ok, msg, _ = mgr.verify_and_consume(ch["nonce"], "rule", "r_facebook", phrase)
        self.assertFalse(ok)
        self.assertIn("quickly", msg)

        # Mismatch rejected
        ch2 = mgr.create_challenge("rule", "r_facebook", phrase)
        ok, _, _ = mgr.verify_and_consume(ch2["nonce"], "rule", "r_facebook", "wrong", bypass_speed_check=True)
        self.assertFalse(ok)

        # Exact match accepted & single-use nonce consumed
        ok, _, _ = mgr.verify_and_consume(ch2["nonce"], "rule", "r_facebook", phrase, bypass_speed_check=True)
        self.assertTrue(ok)
        ok_reuse, _, _ = mgr.verify_and_consume(ch2["nonce"], "rule", "r_facebook", phrase, bypass_speed_check=True)
        self.assertFalse(ok_reuse)

        self.assertEqual(normalize_oath_text("\u200f  " + phrase + "  "), phrase)


class TestSchedulerAndQuotes(unittest.TestCase):
    def test_overnight_schedule(self) -> None:
        # Mon (bit 0) 23:30 to Tue 06:30
        sched = {"enabled": True, "days_mask": 1 << 0, "start_min": 23 * 60 + 30, "end_min": 6 * 60 + 30}
        self.assertTrue(is_schedule_active(sched, datetime.datetime(2026, 12, 28, 23, 45)))  # Mon 23:45
        self.assertTrue(is_schedule_active(sched, datetime.datetime(2026, 12, 29, 2, 15)))   # Tue 02:15
        self.assertFalse(is_schedule_active(sched, datetime.datetime(2026, 12, 29, 9, 0)))   # Tue 09:00
        self.assertFalse(is_schedule_active(sched, datetime.datetime(2026, 12, 28, 12, 0)))  # Mon 12:00

    def test_feedback_no_repeat(self) -> None:
        q = select_feedback_message(
            {"current_streak_secs": 4 * 86400, "unlocks_today": 0},
            [{"category": x["category"], "text": x["text"], "custom": False, "enabled": True} for x in DEFAULT_QUOTES],
            recent_texts=[],
        )
        self.assertIn("4 days", q["text"])


class TestDaemonIntegration(unittest.TestCase):
    def test_strict_lock_unlock_and_rule_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = IronwardDaemon(
                db_path=os.path.join(td, "iw.db"),
                hosts_path=os.path.join(td, "hosts"),
                ui_dir=td,
                socket_path=os.path.join(td, "iw.sock"),
                token_path=os.path.join(td, "tok"),
                manage_os=False,
            )
            loop = asyncio.new_event_loop()
            try:
                # WhatsApp starts disabled, Facebook & YouTube enabled
                state = d.build_public_state()
                self.assertIn("facebook.com", state["effective_blocked_domains"])
                self.assertIn("youtube.com", state["effective_blocked_domains"])
                self.assertNotIn("web.whatsapp.com", state["effective_blocked_domains"])

                # Toggle WhatsApp ON
                status, _ = loop.run_until_complete(
                    d.dispatch_action("PATCH", "/api/rules/r_whatsapp_web", {"enabled": True})
                )
                self.assertEqual(status, 200)
                self.assertIn("web.whatsapp.com", d.build_public_state()["effective_blocked_domains"])

                # Engage Strict Focus Lock -> unlock & settings edits must be denied
                status, _ = loop.run_until_complete(
                    d.dispatch_action("POST", "/api/strict-lock", {"label": "Test", "duration_secs": 120, "group_ids": [], "lock_settings": True})
                )
                self.assertEqual(status, 200)

                s_ch, _ = loop.run_until_complete(
                    d.dispatch_action("POST", "/api/unlock/challenge", {"scope": "rule", "target_id": "r_facebook"})
                )
                self.assertEqual(s_ch, 403)

                s_edit, _ = loop.run_until_complete(
                    d.dispatch_action("PATCH", "/api/rules/r_facebook", {"enabled": False})
                )
                self.assertEqual(s_edit, 403)

                # Host/Origin protection rejects external origin
                self.assertFalse(d._is_valid_origin("https://evil.example.com"))
                self.assertTrue(d._is_valid_origin(f"http://127.0.0.1:{d.http_port}"))
            finally:
                d.db.close()
                loop.close()

    def test_universal_arabic_oath_and_tiktok(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = IronwardDaemon(
                db_path=os.path.join(td, "iw.db"),
                hosts_path=os.path.join(td, "hosts"),
                ui_dir=td,
                socket_path=os.path.join(td, "iw.sock"),
                token_path=os.path.join(td, "tok"),
                manage_os=False,
            )
            loop = asyncio.new_event_loop()
            try:
                # TikTok and every seeded group/rule must have an Arabic oath
                tt = d.db.get_rule("r_tiktok")
                self.assertIsNotNone(tt)
                self.assertEqual(tt["oath_phrase"], "والله العظيم انا واعي اني بفتح تيكتوك")
                for g in d.db.list_groups():
                    self.assertIn("والله العظيم", g["oath_phrase"])
                    for r in g["rules"]:
                        eff_oath = r["oath_phrase"] or g["oath_phrase"]
                        self.assertIn("والله العظيم", eff_oath)

                # Enabling WhatsApp (strengthening block) requires NO oath
                s_on, _ = loop.run_until_complete(
                    d.dispatch_action("PATCH", "/api/rules/r_whatsapp_web", {"enabled": True})
                )
                self.assertEqual(s_on, 200)

                # Disabling WhatsApp (weakening block) WITHOUT oath -> 403 oath_required
                s_off, data_off = loop.run_until_complete(
                    d.dispatch_action("PATCH", "/api/rules/r_whatsapp_web", {"enabled": False})
                )
                self.assertEqual(s_off, 403)
                self.assertTrue(data_off.get("oath_required"))
                self.assertEqual(data_off.get("action"), "disable_rule")

                # Disable speed floor first (just for unit test instant submission) requires oath too!
                s_wk, data_wk = loop.run_until_complete(
                    d.dispatch_action("PATCH", "/api/settings", {"layers": {"hosts": False}})
                )
                self.assertEqual(s_wk, 403)
                self.assertTrue(data_wk.get("oath_required"))
                self.assertEqual(data_wk.get("action"), "weaken_settings")

                # Verify valid oath challenge succeeds for disable_rule
                ch_status, ch_data = loop.run_until_complete(
                    d.dispatch_action("POST", "/api/oath/challenge", {"action": "disable_rule", "target_id": "r_whatsapp_web"})
                )
                self.assertEqual(ch_status, 200)
                # Force monotonic elapsed time past floor cleanly
                d.oath._challenges[ch_data["nonce"]]["created_mono"] -= 60.0
                s_ok, _ = loop.run_until_complete(
                    d.dispatch_action(
                        "PATCH",
                        "/api/rules/r_whatsapp_web",
                        {"enabled": False, "oath_nonce": ch_data["nonce"], "oath_text": ch_data["phrase"]},
                    )
                )
                self.assertEqual(s_ok, 200)
                self.assertFalse(d.db.get_rule("r_whatsapp_web")["enabled"])

                # Group rename & recolor require NO oath; delete group requires oath
                s_ren, _ = loop.run_until_complete(
                    d.dispatch_action("PATCH", "/api/groups/apps", {"name": "Distracting Apps", "color": "rose"})
                )
                self.assertEqual(s_ren, 200)
                self.assertEqual(d.db.get_group("apps")["name"], "Distracting Apps")
                self.assertEqual(d.db.get_group("apps")["color"], "rose")

                s_del_no, d_del = loop.run_until_complete(
                    d.dispatch_action("DELETE", "/api/groups/apps", {})
                )
                self.assertEqual(s_del_no, 403)
                self.assertTrue(d_del.get("oath_required"))
                self.assertEqual(d_del.get("action"), "delete_group")

                # Delete with valid oath succeeds
                _, ch_del = loop.run_until_complete(
                    d.dispatch_action("POST", "/api/oath/challenge", {"action": "delete_group", "target_id": "apps"})
                )
                d.oath._challenges[ch_del["nonce"]]["created_mono"] -= 60.0
                s_del_ok, _ = loop.run_until_complete(
                    d.dispatch_action("DELETE", "/api/groups/apps", {"oath_nonce": ch_del["nonce"], "oath_text": ch_del["phrase"]})
                )
                self.assertEqual(s_del_ok, 200)
                self.assertIsNone(d.db.get_group("apps"))
            finally:
                d.db.close()
                loop.close()


if __name__ == "__main__":
    unittest.main()

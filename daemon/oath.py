"""Server-side oath challenge & anti-paste cadence verifier."""

import secrets
import time
import unicodedata
from typing import Dict, Optional, Tuple


CHALLENGE_TTL_SECS = 300
MIN_CHAR_INTERVAL_MS = 55  # Realistic floor: blocks curl/paste dumps without penalizing fast typists
MIN_TOTAL_FLOOR_MS = 1500
MAX_CHALLENGE_COUNT = 64


def normalize_oath_text(text: str) -> str:
    """Normalize Unicode NFC and collapse surrounding whitespace without erasing Arabic letters."""
    normalized = unicodedata.normalize("NFC", text or "")
    # Strip zero-width joiners/marks people sometimes pick up accidentally while preserving spelling
    normalized = normalized.replace("\u200f", "").replace("\u200e", "").replace("\ufeff", "")
    return " ".join(normalized.strip().split())


def compute_min_typing_ms(phrase: str) -> int:
    norm = normalize_oath_text(phrase)
    return max(MIN_TOTAL_FLOOR_MS, len(norm) * MIN_CHAR_INTERVAL_MS)


class OathChallengeManager:
    """Issues single-use nonces bound to a target and enforces human typing duration."""

    def __init__(self, ttl_secs: int = CHALLENGE_TTL_SECS) -> None:
        self.ttl_secs = ttl_secs
        self._challenges: Dict[str, Dict] = {}

    def _prune(self, now_mono: float) -> None:
        expired = [k for k, v in self._challenges.items() if now_mono - v["created_mono"] > self.ttl_secs]
        for key in expired:
            self._challenges.pop(key, None)
        if len(self._challenges) > MAX_CHALLENGE_COUNT:
            oldest = sorted(self._challenges.items(), key=lambda kv: kv[1]["created_mono"])
            for key, _ in oldest[: len(self._challenges) - MAX_CHALLENGE_COUNT]:
                self._challenges.pop(key, None)

    def create_challenge(self, scope: str, target_id: str, phrase: str) -> Dict:
        now_mono = time.monotonic()
        self._prune(now_mono)
        nonce = secrets.token_urlsafe(24)
        min_ms = compute_min_typing_ms(phrase)
        record = {
            "scope": scope,
            "target_id": target_id,
            "phrase_norm": normalize_oath_text(phrase),
            "created_mono": now_mono,
            "min_ms": min_ms,
        }
        self._challenges[nonce] = record
        return {
            "nonce": nonce,
            "phrase": phrase,
            "min_typing_ms": min_ms,
            "expires_in_secs": self.ttl_secs,
        }

    def verify_and_consume(
        self,
        nonce: str,
        scope: str,
        target_id: str,
        typed_text: str,
        bypass_speed_check: bool = False,
    ) -> Tuple[bool, str, Optional[int]]:
        """Validate oath text, target binding, single-use nonce, and typing-speed floor.

        Returns (ok, error_message, elapsed_ms).
        """
        now_mono = time.monotonic()
        self._prune(now_mono)
        record = self._challenges.get(nonce or "")
        if not record:
            return False, "Challenge expired or invalid. Open the oath gate again.", None
        if record["scope"] != scope or record["target_id"] != target_id:
            return False, "Challenge does not match the selected target.", None

        elapsed_ms = int((now_mono - record["created_mono"]) * 1000)
        typed_norm = normalize_oath_text(typed_text)
        expected_norm = record["phrase_norm"]

        if typed_norm != expected_norm:
            return False, "Oath does not match exactly. Remain locked.", elapsed_ms

        if not bypass_speed_check and elapsed_ms < record["min_ms"]:
            # Do not consume on mistake? Actually consume to force honest restart on suspected paste/script.
            self._challenges.pop(nonce, None)
            return (
                False,
                f"Submitted too quickly ({elapsed_ms}ms < {record['min_ms']}ms). Type the oath manually.",
                elapsed_ms,
            )

        self._challenges.pop(nonce, None)
        return True, "", elapsed_ms

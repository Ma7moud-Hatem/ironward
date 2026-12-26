export function formatMMSS(secs: number): string {
  const s = Math.max(0, Math.floor(secs));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (h > 0) {
    return `${h}:${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }
  return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

export function formatStreak(secs: number): string {
  const s = Math.max(0, Math.floor(secs));
  const days = Math.floor(s / 86400);
  const hours = Math.floor((s % 86400) / 3600);
  const mins = Math.floor((s % 3600) / 60);
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${mins}m`;
  return `${mins}m`;
}

export function formatClockTime(epochMs: number): string {
  const d = new Date(epochMs);
  return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function formatMinAsTime(totalMin: number): string {
  const m = ((totalMin % 1440) + 1440) % 1440;
  const hh = Math.floor(m / 60);
  const mm = m % 60;
  return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
}

export function parseMMSS(raw: string): number | null {
  const txt = raw.trim();
  const match = /^(\d{1,2}):(\d{2})$/.exec(txt);
  if (match) {
    const mins = parseInt(match[1], 10);
    const secs = parseInt(match[2], 10);
    if (secs >= 60) return null;
    return mins * 60 + secs;
  }
  if (/^\d+$/.test(txt)) {
    return parseInt(txt, 10);
  }
  return null;
}

export function isArabicText(text: string): boolean {
  return /[\u0600-\u06FF]/.test(text);
}

/**
 * Arabic letters that connect to the following letter (dual-joining).
 * Used to keep cursive Arabic joining seamless when illuminating progress in amber.
 */
const ARABIC_RIGHT_JOINERS = new Set([
  "ب", "ت", "ث", "ج", "ح", "خ", "س", "ش", "ص", "ض", "ط", "ظ", "ع", "غ",
  "ف", "ق", "ك", "ل", "م", "ن", "ه", "ي", "ئ", "ى", "ـ",
]);
const ARABIC_LETTERS = /[\u0621-\u064A\u066E-\u06D3]/;

export function splitArabicSafe(phrase: string, typedLen: number): { head: string; tail: string } {
  const n = Math.max(0, Math.min(phrase.length, typedLen));
  if (n === 0 || n === phrase.length) {
    return { head: phrase.slice(0, n), tail: phrase.slice(n) };
  }
  const prevChar = phrase[n - 1];
  const nextChar = phrase[n];
  if (ARABIC_RIGHT_JOINERS.has(prevChar) && ARABIC_LETTERS.test(nextChar)) {
    return {
      head: phrase.slice(0, n) + "\u200d",
      tail: "\u200d" + phrase.slice(n),
    };
  }
  return { head: phrase.slice(0, n), tail: phrase.slice(n) };
}

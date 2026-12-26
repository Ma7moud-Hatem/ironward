import React, { useEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "../lib/api";
import { formatClockTime, formatMMSS, isArabicText, parseMMSS, splitArabicSafe } from "../lib/format";
import { soundEngine } from "../lib/sound";
import { Challenge, OathRequest } from "../lib/types";
import { IconMute, IconShield, IconSound, LogoMark } from "./Icons";

const QUICK_PRESETS = [
  { label: "30s", secs: 30 },
  { label: "1m", secs: 60 },
  { label: "3m", secs: 180 },
  { label: "5m", secs: 300 },
  { label: "10m", secs: 600 },
  { label: "15m", secs: 900 },
  { label: "30m", secs: 1800 },
];

interface OathModalProps {
  request: OathRequest;
  initialAudioEnabled: boolean;
  onClose: () => void;
  onSuccess: (message: string) => void;
}

export const OathModal: React.FC<OathModalProps> = ({
  request,
  initialAudioEnabled,
  onClose,
  onSuccess,
}) => {
  const canTogglePermanent = request.mode === "unlock" && Boolean(request.allowDisable) && request.scope === "rule";
  const [permanentDisable, setPermanentDisable] = useState(false);
  const isUnlock = request.mode === "unlock" && !permanentDisable;
  const [challenge, setChallenge] = useState<Challenge | null>(null);
  const [loadError, setLoadError] = useState("");
  const [durationSecs, setDurationSecs] = useState(60);
  const [customMMSS, setCustomMMSS] = useState("01:00");
  const [typed, setTyped] = useState("");
  const [audioOn, setAudioOn] = useState(initialAudioEnabled);
  const [notice, setNotice] = useState("");
  const [errorFlash, setErrorFlash] = useState(false);
  const [shake, setShake] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [nowTick, setNowTick] = useState(Date.now());
  const readySoundPlayed = useRef(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setPermanentDisable(false);
  }, [request]);

  const fetchChallenge = (usePermanent = permanentDisable) => {
    if (request.mode === "unlock" && !usePermanent) {
      return apiFetch<Challenge>("/api/unlock/challenge", {
        method: "POST",
        body: JSON.stringify({ scope: request.scope, target_id: request.targetId }),
      });
    }
    if (request.mode === "unlock" && usePermanent) {
      return apiFetch<Challenge>("/api/oath/challenge", {
        method: "POST",
        body: JSON.stringify({ action: "disable_rule", target_id: request.targetId }),
      });
    }
    const actReq = request as Extract<OathRequest, { mode: "action" }>;
    return apiFetch<Challenge>("/api/oath/challenge", {
      method: "POST",
      body: JSON.stringify({ action: actReq.action, target_id: actReq.targetId }),
    });
  };

  useEffect(() => {
    let active = true;
    setTyped("");
    setNotice("");
    fetchChallenge(permanentDisable)
      .then((ch) => {
        if (!active) return;
        setChallenge(ch);
        const def = Math.min(ch.max_unlock_secs, ch.default_unlock_secs || 60);
        setDurationSecs(def);
        setCustomMMSS(formatMMSS(def));
        setTimeout(() => inputRef.current?.focus(), 60);
      })
      .catch((err: Error) => {
        if (!active) return;
        setLoadError(err.message);
      });
    return () => {
      active = false;
    };
  }, [request, permanentDisable]);

  useEffect(() => {
    const id = setInterval(() => setNowTick(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const phrase = challenge?.phrase || "";
  const isArabic = useMemo(() => isArabicText(phrase), [phrase]);
  const isComplete = Boolean(phrase && typed === phrase);
  const progressPct = phrase ? Math.round((typed.length / phrase.length) * 100) : 0;

  useEffect(() => {
    if (isComplete && !readySoundPlayed.current) {
      readySoundPlayed.current = true;
      soundEngine.oathReady(audioOn);
    } else if (!isComplete) {
      readySoundPlayed.current = false;
    }
  }, [isComplete, audioOn]);

  const triggerReject = (message: string) => {
    soundEngine.reject(audioOn);
    setNotice(message);
    setErrorFlash(true);
    setShake(true);
    setTimeout(() => setErrorFlash(false), 320);
    setTimeout(() => setShake(false), 280);
  };

  const handleDurationPick = (secs: number) => {
    const max = challenge?.max_unlock_secs || 1800;
    const clamped = Math.max(10, Math.min(max, secs));
    setDurationSecs(clamped);
    setCustomMMSS(formatMMSS(clamped));
  };

  const handleCustomChange = (val: string) => {
    setCustomMMSS(val);
    const parsed = parseMMSS(val);
    if (parsed !== null && parsed >= 10) {
      const max = challenge?.max_unlock_secs || 1800;
      setDurationSecs(Math.min(max, parsed));
    }
  };

  const handleTypedChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (!phrase) return;
    const incoming = e.target.value;

    // Backspace / deletion allowed cleanly
    if (incoming.length < typed.length) {
      setTyped(incoming);
      setNotice("");
      return;
    }

    // Reject sudden multi-character insertion (middle-click X11, JS injection, autocomplete dump)
    const delta = incoming.length - typed.length;
    if (delta > 2) {
      setTyped("");
      triggerReject("Multi-character paste detected. Field cleared — type manually.");
      return;
    }

    // Verify exact prefix match character-by-character
    if (!phrase.startsWith(incoming)) {
      triggerReject("Character mismatch. Read the phrase carefully.");
      return;
    }

    setTyped(incoming);
    setNotice("");
    const prog = incoming.length / phrase.length;
    if (incoming.length < phrase.length) {
      soundEngine.keystroke(prog, audioOn);
    }
  };

  const handleBlockedPasteEvent = (e: React.ClipboardEvent | React.DragEvent | React.MouseEvent) => {
    e.preventDefault();
    triggerReject("Paste disabled. Every letter must be typed knowingly.");
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    const lower = e.key.toLowerCase();
    if ((e.ctrlKey || e.metaKey) && (lower === "v" || lower === "a")) {
      e.preventDefault();
      if (lower === "v") triggerReject("Paste disabled. Type the oath manually.");
      return;
    }
    if (e.shiftKey && e.key === "Insert") {
      e.preventDefault();
      triggerReject("Paste disabled. Type the oath manually.");
      return;
    }
    if (e.key === "Enter" && isComplete && !submitting) {
      e.preventDefault();
      handleConfirm();
    }
  };

  const handleConfirm = async () => {
    if (!challenge || !isComplete || submitting) return;
    setSubmitting(true);
    setNotice("");
    try {
      if (request.mode === "unlock" && !permanentDisable) {
        await apiFetch("/api/unlock/confirm", {
          method: "POST",
          body: JSON.stringify({
            scope: request.scope,
            target_id: request.targetId,
            nonce: challenge.nonce,
            typed_text: typed,
            duration_secs: durationSecs,
            source: "ui",
          }),
        });
        onSuccess(`${challenge.label} open for ${formatMMSS(durationSecs)}. Hard lock at T=0.`);
      } else if (request.mode === "unlock" && permanentDisable) {
        await apiFetch(`/api/rules/${request.targetId}`, {
          method: "PATCH",
          body: JSON.stringify({
            enabled: false,
            oath_nonce: challenge.nonce,
            oath_text: typed,
          }),
        });
        onSuccess(`${challenge.label} turned off.`);
      } else if (request.mode === "action") {
        await apiFetch(request.retryPath, {
          method: request.retryMethod,
          body: JSON.stringify({
            ...request.retryBody,
            oath_nonce: challenge.nonce,
            oath_text: typed,
          }),
        });
        onSuccess(request.successMessage);
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Action denied.";
      triggerReject(msg);
      if (msg.toLowerCase().includes("expired") || msg.toLowerCase().includes("quickly")) {
        try {
          const fresh = await fetchChallenge();
          setChallenge(fresh);
          setTyped("");
        } catch (_) {}
      }
    } finally {
      setSubmitting(false);
    }
  };

  const { head, tail } = useMemo(() => splitArabicSafe(phrase, typed.length), [phrase, typed.length]);
  const relockTime = formatClockTime(nowTick + durationSecs * 1000);
  const maxSecs = challenge?.max_unlock_secs || 1800;

  return (
    <div className={`oath-backdrop ${errorFlash ? "error-flash" : ""}`} role="dialog" aria-modal="true">
      {/* Minimal Top Bar — Logo + Audio Toggle Only */}
      <div className="oath-topbar">
        <div style={{ display: "flex", alignItems: "center", gap: 11 }}>
          <LogoMark size={24} />
          <span className="iw-brand-title" style={{ fontSize: 14 }}>IRONWARD</span>
        </div>
        <button
          type="button"
          className="iw-btn iw-btn-sm"
          style={{
            borderColor: audioOn ? "rgba(240, 168, 58, 0.45)" : "var(--border-strong)",
            color: audioOn ? "var(--amber-text)" : "var(--text-muted)",
            background: audioOn ? "var(--amber-dim)" : "var(--bg-surface)",
          }}
          onClick={() => {
            const next = !audioOn;
            setAudioOn(next);
            if (next) soundEngine.keystroke(0.4, true);
          }}
          aria-label="Toggle keystroke audio"
        >
          {audioOn ? <IconSound size={15} /> : <IconMute size={15} />}
          <span className="label-mono">{audioOn ? "SOUND ON" : "MUTED"}</span>
        </button>
      </div>

      {/* Main Content */}
      <div className="oath-body">
        {loadError ? (
          <div className="oath-box" style={{ margin: "auto", maxWidth: 520, textAlign: "center", padding: 32 }}>
            <div className="iw-badge red" style={{ marginBottom: 14 }}>INTERLOCK REFUSED</div>
            <h2 style={{ margin: "0 0 8px", fontFamily: "var(--font-display)" }}>Cannot Open Gate</h2>
            <p style={{ color: "var(--text-secondary)", margin: "0 0 22px" }}>{loadError}</p>
            <button className="iw-btn" onClick={onClose}>Return to Command</button>
          </div>
        ) : !challenge ? (
          <div style={{ margin: "auto", color: "var(--text-muted)" }} className="label-mono">
            ISSUING INTERLOCK CHALLENGE…
          </div>
        ) : (
          <>
            {/* Compact Target + Duration (zero filler text) */}
            <div className="oath-meta-row" style={isUnlock || canTogglePermanent ? undefined : { gridTemplateColumns: "1fr" }}>
              <div className="oath-box" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16 }}>
                <div style={{ fontFamily: "var(--font-display)", fontSize: 28, fontWeight: 600, letterSpacing: "-0.02em", lineHeight: 1.1 }}>
                  {challenge.label}
                </div>
                <span className="iw-badge neutral" style={{ color: "var(--text-primary)", padding: "5px 10px" }}>
                  <span className="iw-group-swatch" style={{ background: isUnlock ? "var(--grp-cobalt)" : "var(--red)" }} />
                  {request.mode === "unlock"
                    ? permanentDisable
                      ? "Turn Off"
                      : challenge.group_name
                    : request.actionLabel}
                </span>
              </div>

              {(isUnlock || canTogglePermanent) && (
                <div className="oath-box" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
                  {canTogglePermanent && (
                    <div style={{ display: "flex", gap: 4, width: "100%", marginBottom: 4 }}>
                      <button
                        type="button"
                        className={`oath-dur-pill ${!permanentDisable ? "selected" : ""}`}
                        onClick={() => setPermanentDisable(false)}
                      >
                        Timed
                      </button>
                      <button
                        type="button"
                        className={`oath-dur-pill ${permanentDisable ? "selected" : ""}`}
                        style={permanentDisable ? { background: "var(--red-dim)", borderColor: "var(--red)", color: "var(--red-text)" } : undefined}
                        onClick={() => setPermanentDisable(true)}
                      >
                        Off permanently
                      </button>
                    </div>
                  )}
                  {isUnlock && (
                    <>
                      <div className="oath-dur-pills">
                        {QUICK_PRESETS.filter((p) => p.secs <= maxSecs).map((p) => (
                          <button
                            key={p.secs}
                            type="button"
                            className={`oath-dur-pill ${durationSecs === p.secs ? "selected" : ""}`}
                            onClick={() => handleDurationPick(p.secs)}
                          >
                            {p.label}
                          </button>
                        ))}
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <input
                          type="text"
                          value={customMMSS}
                          onChange={(e) => handleCustomChange(e.target.value)}
                          className="iw-input mono"
                          style={{ width: 72, textAlign: "center", fontWeight: 600 }}
                          aria-label="Custom duration MM:SS"
                        />
                        <span className="mono" style={{ fontSize: 11.5, color: "var(--amber-text)", whiteSpace: "nowrap" }}>
                          → {relockTime}
                        </span>
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>

            {/* Central Oath Plate — Zero Clutter */}
            <div className={`oath-plate ${isComplete ? "complete" : ""} ${shake ? "oath-shake" : ""}`}>
              <div className="oath-chamber" onClick={() => inputRef.current?.focus()}>
                <div
                  className={`oath-phrase-display ${isArabic ? "" : "ltr"}`}
                  dir={isArabic ? "rtl" : "ltr"}
                >
                  <span className="oath-typed-span">{head}</span>
                  {!isComplete && <span className="oath-caret" />}
                  <span>{tail}</span>
                </div>
                <input
                  ref={inputRef}
                  type="text"
                  className="oath-hidden-input"
                  dir={isArabic ? "rtl" : "ltr"}
                  value={typed}
                  onChange={handleTypedChange}
                  onPaste={handleBlockedPasteEvent}
                  onDrop={handleBlockedPasteEvent}
                  onContextMenu={handleBlockedPasteEvent}
                  onKeyDown={handleKeyDown}
                  autoComplete="off"
                  autoCorrect="off"
                  autoCapitalize="off"
                  spellCheck={false}
                  aria-label="Type confirmation oath"
                />
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                <div className="iw-progress-track" style={{ height: 4, marginTop: 0, flex: 1 }}>
                  <div className="iw-progress-fill" style={{ width: `${progressPct}%` }} />
                </div>
                <span className="mono" style={{ fontSize: 12, color: isComplete ? "var(--amber-text)" : "var(--text-secondary)", minWidth: 40, textAlign: "right" }}>
                  {progressPct}%
                </span>
              </div>

              {notice && (
                <div style={{ textAlign: "center", fontSize: 12.5, color: "var(--red-text)", fontWeight: 500 }}>
                  {notice}
                </div>
              )}
            </div>

            {/* Bottom Action Bar — Dominant Safe Abort CTA */}
            <div className="oath-actions">
              <button
                type="button"
                className="oath-abort-btn"
                onClick={onClose}
              >
                <div>
                  <div className="oath-abort-title">
                    <IconShield size={22} />
                    <span>Abort — Keep It Locked</span>
                  </div>
                  <div className="oath-abort-sub">
                    Stay locked. Keep your streak.
                  </div>
                </div>
                <span className="oath-abort-kbd">ESC</span>
              </button>

              <button
                type="button"
                disabled={!isComplete || submitting}
                className={`oath-engage-btn ${isComplete ? "ready" : ""}`}
                onClick={handleConfirm}
              >
                {submitting
                  ? "…"
                  : isUnlock
                  ? `Unlock ${formatMMSS(durationSecs)}`
                  : "Confirm"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

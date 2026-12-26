import React from "react";
import { formatClockTime, formatMMSS, formatStreak } from "../lib/format";
import { AppState, Group, Rule } from "../lib/types";
import { IconLock, IconUnlock } from "../components/Icons";

interface CommandViewProps {
  state: AppState;
  clockNowMs: number;
  onUnlockTarget: (scope: "group" | "rule", targetId: string) => void;
  onLockUnlockId: (unlockId: string) => void;
  onLockGroup: (groupId: string) => void;
  onToggleRule: (rule: Rule) => void;
}

export const CommandView: React.FC<CommandViewProps> = ({
  state,
  clockNowMs,
  onUnlockTarget,
  onLockUnlockId,
  onLockGroup,
  onToggleRule,
}) => {
  const { groups, active_unlocks, summary, strict_locks } = state;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16, flex: 1 }}>
      {/* Active Strict Focus Lock strip */}
      {strict_locks.map((sl) => {
        const rem = Math.max(0, (sl.expires_at_ms - clockNowMs) / 1000);
        return (
          <div key={sl.id} className="iw-active-banner urgent">
            <div className="iw-active-icon"><IconLock size={19} /></div>
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <span className="label-mono" style={{ color: "var(--red-text)" }}>STRICT LOCK ACTIVE</span>
                <span style={{ fontWeight: 600, fontSize: 15 }}>{sl.label}</span>
              </div>
              <div className="mono" style={{ fontSize: 11.5, color: "var(--text-secondary)", marginTop: 4 }}>
                No oath unlocks or edits permitted until {formatClockTime(sl.expires_at_ms)}
              </div>
            </div>
            <div className="iw-countdown-well">
              <div className="label-mono" style={{ color: "var(--text-muted)", fontSize: 10 }}>REMAINING</div>
              <div className="iw-countdown-num">{formatMMSS(rem)}</div>
            </div>
            <span className="iw-badge red">SEALED</span>
          </div>
        );
      })}

      {/* Active Temporary Unlocks */}
      {active_unlocks.map((u) => {
        const remSecs = Math.max(0, (u.expires_at_ms - clockNowMs) / 1000);
        const totalMs = Math.max(1000, u.expires_at_ms - u.started_at_ms);
        const pct = Math.max(0, Math.min(100, ((u.expires_at_ms - clockNowMs) / totalMs) * 100));
        const urgent = remSecs <= 15;
        const parentGroup = groups.find((g) => g.id === u.group_id);
        return (
          <div key={u.id} className={`iw-active-banner ${urgent ? "urgent" : ""}`}>
            <div className="iw-active-icon">
              <IconUnlock size={19} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 12 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span className="label-mono" style={{ color: urgent ? "var(--red-text)" : "var(--amber-text)" }}>
                    ACTIVE UNLOCK · {parentGroup?.name || u.group_id}
                  </span>
                </div>
                <span className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                  Auto-lock at {formatClockTime(u.expires_at_ms)}
                </span>
              </div>
              <div style={{ fontFamily: "var(--font-display)", fontSize: 17, fontWeight: 600, marginTop: 2 }}>
                {u.label}
              </div>
              <div className="iw-progress-track">
                <div className="iw-progress-fill" style={{ width: `${pct}%` }} />
              </div>
            </div>
            <div className="iw-countdown-well">
              <div className="label-mono" style={{ color: "var(--text-muted)", fontSize: 10 }}>REMAINING</div>
              <div className="iw-countdown-num">{formatMMSS(remSecs)}</div>
            </div>
            <button className="iw-btn" onClick={() => onLockUnlockId(u.id)}>
              <IconLock size={14} />
              Lock Now
            </button>
          </div>
        );
      })}

      {/* Block Group Cards — elevated, larger, higher up with minimal noise */}
      <div className="iw-groups-grid">
        {groups.map((g: Group) => {
          const badgeClass = g.is_strict ? "red" : g.is_unlocked ? "amber" : "mint";
          const badgeText = g.is_strict
            ? "STRICT"
            : g.is_unlocked
            ? `${g.unlocked_count} UNLOCKED`
            : "GUARDED";
          const SOCIAL_PRIORITY = ["r_facebook", "r_tiktok", "r_whatsapp_web", "r_messenger", "r_instagram", "r_x", "r_reddit"];
          const orderedRules = [...g.rules].sort((a, b) => {
            if (a.enabled !== b.enabled) return a.enabled ? -1 : 1;
            const ia = SOCIAL_PRIORITY.indexOf(a.id);
            const ib = SOCIAL_PRIORITY.indexOf(b.id);
            if (ia !== -1 || ib !== -1) {
              return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
            }
            return a.label.localeCompare(b.label);
          });
          const previewRules = orderedRules.slice(0, 4);

          return (
            <div key={g.id} className="iw-group-card">
              <div className="iw-group-head">
                <div style={{ minWidth: 0 }}>
                  <h3 className="iw-group-title">{g.name}</h3>
                  <div className="iw-group-meta">
                    <span className="iw-group-swatch" style={{ background: g.color_hex }} />
                    <span>
                      {g.enabled_count}/{g.total_count} active
                      {g.schedule_summary ? ` · ${g.schedule_summary}` : ""}
                    </span>
                  </div>
                </div>
                <span className={`iw-badge ${badgeClass}`}>
                  <span className={`iw-dot ${badgeClass}`} />
                  {badgeText}
                </span>
              </div>

              <div className="iw-rule-rows">
                {previewRules.map((r) => {
                  const activeUnl = active_unlocks.find(
                    (u) => (u.scope === "rule" && u.target_id === r.id) || (u.scope === "group" && u.group_id === g.id)
                  );
                  const isUnl = Boolean(activeUnl);
                  const rem = activeUnl ? Math.max(0, (activeUnl.expires_at_ms - clockNowMs) / 1000) : 0;

                  return (
                    <div
                      key={r.id}
                      className={`iw-rule-row ${isUnl ? "unlocked" : ""} ${!r.enabled ? "disabled" : ""}`}
                    >
                      <div style={{ minWidth: 0, cursor: r.enabled && !isUnl && !g.is_strict && r.kind !== "app" ? "pointer" : "default" }}
                        onClick={() => {
                          if (r.enabled && !isUnl && !g.is_strict) onUnlockTarget("rule", r.id);
                        }}
                      >
                        <div className="iw-rule-name">{r.label}</div>
                        <div className="iw-rule-pat">{r.pattern}</div>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        {isUnl ? (
                          <span className="mono" style={{ fontSize: 12, color: "var(--amber-text)", fontWeight: 600 }}>
                            {formatMMSS(rem)}
                          </span>
                        ) : r.enabled ? (
                          <button
                            type="button"
                            className="label-mono"
                            disabled={g.is_strict}
                            style={{
                              background: "none",
                              border: "none",
                              color: g.is_strict ? "var(--red-text)" : "var(--mint-text)",
                              padding: "2px 4px",
                              cursor: g.is_strict ? "not-allowed" : "pointer",
                            }}
                            title={g.is_strict ? g.strict_reason : "Click to open Oath Unlock"}
                            onClick={() => onUnlockTarget("rule", r.id)}
                          >
                            {g.is_strict ? "SEALED" : "LOCKED"}
                          </button>
                        ) : null}
                        <button
                          type="button"
                          className={`iw-toggle ${r.enabled ? "on" : ""}`}
                          disabled={state.settings_locked || (g.is_strict && r.enabled)}
                          onClick={() => onToggleRule(r)}
                          title={r.enabled ? "Disable rule" : "Enable rule immediately"}
                          aria-label={`Toggle ${r.label}`}
                        />
                      </div>
                    </div>
                  );
                })}
                {g.rules.length > 4 && (
                  <div className="mono" style={{ fontSize: 11, color: "var(--text-muted)", padding: "2px 6px" }}>
                    +{g.rules.length - 4} more in Rules
                  </div>
                )}
              </div>

              <div className="iw-group-foot" style={{ justifyContent: "flex-end" }}>
                {g.is_unlocked ? (
                  <button className="iw-btn iw-btn-sm" onClick={() => onLockGroup(g.id)}>
                    Lock Group
                  </button>
                ) : (
                  <button
                    className="iw-btn iw-btn-sm"
                    disabled={g.is_strict || g.enabled_count === 0}
                    onClick={() => onUnlockTarget("group", g.id)}
                  >
                    Unlock Group
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Quiet Bottom Telemetry Strip */}
      <div className="iw-telemetry-strip">
        <div className="iw-telemetry-cell">
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>CLEAN STREAK</span>
          <span className="iw-telemetry-val" style={{ color: "var(--mint-text)" }}>
            {formatStreak(summary.current_streak_secs)}
          </span>
        </div>
        <div className="iw-telemetry-cell">
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>BLOCKED TODAY</span>
          <span className="iw-telemetry-val">{summary.blocked_today}</span>
        </div>
        <div className="iw-telemetry-cell">
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>UNLOCKED TODAY</span>
          <span className="iw-telemetry-val">{formatMMSS(summary.unlocked_secs_today)}</span>
        </div>
        <div className="iw-telemetry-cell">
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>LAST LOCK DRIFT</span>
          <span className="iw-telemetry-val" style={{ color: summary.last_lock_drift_ms !== null && summary.last_lock_drift_ms < 300 ? "var(--mint-text)" : "var(--text-primary)" }}>
            {summary.last_lock_drift_ms !== null ? `${summary.last_lock_drift_ms >= 0 ? "+" : ""}${summary.last_lock_drift_ms}ms` : "—"}
          </span>
        </div>
      </div>
    </div>
  );
};

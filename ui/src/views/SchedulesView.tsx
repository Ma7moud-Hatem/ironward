import React, { useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { formatClockTime, formatMinAsTime, formatMMSS } from "../lib/format";
import { AppState, OathRequest, Schedule } from "../lib/types";
import { IconLock, IconPlus, IconTrash } from "../components/Icons";

const DAY_LABELS = ["M", "T", "W", "T", "F", "S", "S"];

interface SchedulesViewProps {
  state: AppState;
  clockNowMs: number;
  onRefresh: () => Promise<void>;
  onToast: (msg: string, type?: "ok" | "error") => void;
  onRequestOath: (req: OathRequest) => void;
}

export const SchedulesView: React.FC<SchedulesViewProps> = ({ state, clockNowMs, onRefresh, onToast, onRequestOath }) => {
  const [name, setName] = useState("Deep Work");
  const [startStr, setStartStr] = useState("09:00");
  const [endStr, setEndStr] = useState("17:00");
  const [daysMask, setDaysMask] = useState(31); // Mon-Fri
  const [selectedGroups, setSelectedGroups] = useState<string[]>([]);
  const [strict, setStrict] = useState(true);

  const [strictLabel, setStrictLabel] = useState("Deep Focus Block");
  const [strictMins, setStrictMins] = useState(60);

  const toMin = (hhmm: string): number => {
    const [h, m] = hhmm.split(":").map((x) => parseInt(x || "0", 10));
    return Math.min(1439, Math.max(0, h * 60 + m));
  };

  const toggleDay = (idx: number) => {
    setDaysMask((prev) => prev ^ (1 << idx));
  };

  const addSchedule = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/schedules", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim() || "Lock Window",
          days_mask: daysMask || 127,
          start_min: toMin(startStr),
          end_min: toMin(endStr),
          group_ids: selectedGroups,
          strict,
          enabled: true,
        }),
      });
      onToast("Schedule added", "ok");
      await onRefresh();
    } catch (err: unknown) {
      onToast(err instanceof Error ? err.message : "Failed to create schedule", "error");
    }
  };

  const toggleSchedule = async (s: Schedule) => {
    const body = { enabled: !s.enabled };
    const path = `/api/schedules/${s.id}`;
    try {
      await apiFetch(path, { method: "PATCH", body: JSON.stringify(body) });
      await onRefresh();
    } catch (err: unknown) {
      if (err instanceof ApiError && err.data.oath_required && typeof err.data.action === "string") {
        onRequestOath({
          mode: "action",
          action: err.data.action as Extract<OathRequest, { mode: "action" }>["action"],
          targetId: String(err.data.target_id || ""),
          actionLabel: `Disable ${s.name}`,
          retryMethod: "PATCH",
          retryPath: path,
          retryBody: body,
          successMessage: `Schedule ${s.name} disabled.`,
        });
        return;
      }
      onToast(err instanceof Error ? err.message : "Failed to update", "error");
    }
  };

  const deleteSchedule = async (sid: string) => {
    const path = `/api/schedules/${sid}`;
    try {
      await apiFetch(path, { method: "DELETE" });
      onToast("Schedule removed", "ok");
      await onRefresh();
    } catch (err: unknown) {
      if (err instanceof ApiError && err.data.oath_required && typeof err.data.action === "string") {
        onRequestOath({
          mode: "action",
          action: err.data.action as Extract<OathRequest, { mode: "action" }>["action"],
          targetId: String(err.data.target_id || ""),
          actionLabel: "Delete Schedule",
          retryMethod: "DELETE",
          retryPath: path,
          retryBody: {},
          successMessage: "Schedule removed.",
        });
        return;
      }
      onToast(err instanceof Error ? err.message : "Failed to delete", "error");
    }
  };

  const startStrictFocus = async () => {
    try {
      await apiFetch("/api/strict-lock", {
        method: "POST",
        body: JSON.stringify({
          label: strictLabel.trim() || "Strict Focus",
          group_ids: selectedGroups,
          duration_secs: Math.max(60, strictMins * 60),
          lock_settings: true,
        }),
      });
      onToast(`Strict Focus engaged for ${strictMins}m`, "ok");
      await onRefresh();
    } catch (err: unknown) {
      onToast(err instanceof Error ? err.message : "Failed to start Strict Lock", "error");
    }
  };

  const locked = state.settings_locked;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {/* One-off Strict Focus Lock */}
      <div className="iw-panel" style={{ padding: 18, borderColor: "rgba(226, 85, 74, 0.35)" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, marginBottom: 12 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span className="iw-badge red">STRICT FOCUS</span>
              <h2 style={{ margin: 0, fontFamily: "var(--font-display)", fontSize: 18, fontWeight: 600 }}>
                Seal Everything Now
              </h2>
            </div>
            <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "var(--text-secondary)" }}>
              Blocks oath unlocks, edits, and rule disables until the timer expires. Overnight or immediate.
            </p>
          </div>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1.4fr 110px auto", gap: 10, alignItems: "center" }}>
          <input
            className="iw-input"
            value={strictLabel}
            onChange={(e) => setStrictLabel(e.target.value)}
            placeholder="Session label"
          />
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input
              type="number"
              min={1}
              max={10080}
              className="iw-input mono"
              style={{ width: 76 }}
              value={strictMins}
              onChange={(e) => setStrictMins(Math.max(1, parseInt(e.target.value || "60", 10)))}
            />
            <span className="label-mono" style={{ color: "var(--text-muted)" }}>MIN</span>
          </div>
          <button className="iw-btn iw-btn-panic" onClick={startStrictFocus}>
            <IconLock size={14} /> Engage Strict Lock
          </button>
        </div>
        {state.strict_locks.length > 0 && (
          <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 6 }}>
            {state.strict_locks.map((sl) => (
              <div key={sl.id} className="iw-rule-row" style={{ borderColor: "rgba(226, 85, 74, 0.4)" }}>
                <span>
                  <strong>{sl.label}</strong>{" "}
                  <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    ends {formatClockTime(sl.expires_at_ms)}
                  </span>
                </span>
                <span className="mono" style={{ color: "var(--red-text)", fontWeight: 600 }}>
                  {formatMMSS(Math.max(0, (sl.expires_at_ms - clockNowMs) / 1000))}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Add Daily Schedule */}
      <div className="iw-panel" style={{ padding: 18 }}>
        <h3 style={{ margin: "0 0 12px", fontFamily: "var(--font-display)", fontSize: 16 }}>
          Daily Lock Schedule
        </h3>
        <form onSubmit={addSchedule} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "grid", gridTemplateColumns: "1.4fr 110px 110px auto", gap: 10, alignItems: "center" }}>
            <input className="iw-input" disabled={locked} value={name} onChange={(e) => setName(e.target.value)} placeholder="Window name (e.g. Sleep Guard)" />
            <input type="time" className="iw-input mono" disabled={locked} value={startStr} onChange={(e) => setStartStr(e.target.value)} />
            <input type="time" className="iw-input mono" disabled={locked} value={endStr} onChange={(e) => setEndStr(e.target.value)} />
            <button type="submit" className="iw-btn iw-btn-amber" disabled={locked}>
              <IconPlus size={14} /> Add Window
            </button>
          </div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
            <div style={{ display: "flex", gap: 5 }}>
              {DAY_LABELS.map((d, idx) => {
                const on = Boolean(daysMask & (1 << idx));
                return (
                  <button
                    key={idx}
                    type="button"
                    disabled={locked}
                    onClick={() => toggleDay(idx)}
                    className={`oath-dur-pill ${on ? "selected" : ""}`}
                    style={{ width: 32, padding: "5px 0" }}
                  >
                    {d}
                  </button>
                );
              })}
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <span className="label-mono" style={{ color: "var(--text-muted)" }}>SCOPE:</span>
                {state.groups.map((g) => {
                  const sel = selectedGroups.includes(g.id);
                  return (
                    <button
                      key={g.id}
                      type="button"
                      className="iw-btn iw-btn-sm iw-btn-ghost"
                      style={sel ? { borderColor: g.color_hex, color: "var(--text-primary)" } : undefined}
                      onClick={() =>
                        setSelectedGroups((prev) =>
                          sel ? prev.filter((x) => x !== g.id) : [...prev, g.id]
                        )
                      }
                    >
                      {g.name}
                    </button>
                  );
                })}
                {selectedGroups.length === 0 && (
                  <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>All groups</span>
                )}
              </div>
              <label style={{ display: "flex", alignItems: "center", gap: 7, cursor: "pointer" }}>
                <button
                  type="button"
                  disabled={locked}
                  className={`iw-toggle ${strict ? "on" : ""}`}
                  onClick={() => setStrict((s) => !s)}
                />
                <span className="label-mono" style={{ color: strict ? "var(--red-text)" : "var(--text-muted)" }}>
                  STRICT (NO OATH)
                </span>
              </label>
            </div>
          </div>
        </form>
      </div>

      {/* Existing Schedules with 24h Timeline Bars */}
      <div className="iw-panel" style={{ padding: 18 }}>
        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 12 }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>ACTIVE WINDOWS (24H TIMELINE)</span>
          <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>00:00 ··· 06:00 ··· 12:00 ··· 18:00 ··· 24:00</span>
        </div>
        {state.schedules.length === 0 ? (
          <div style={{ color: "var(--text-muted)", padding: "20px 0", textAlign: "center", fontSize: 13 }}>
            No daily lock windows configured yet. All active rules remain guarded 24/7.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {state.schedules.map((s) => {
              const startPct = (s.start_min / 1440) * 100;
              const endPct = (s.end_min / 1440) * 100;
              const overnight = s.start_min > s.end_min;
              return (
                <div key={s.id} style={{ padding: 12, background: "var(--bg-lowest)", border: "1px solid var(--border-subtle)", borderRadius: "var(--radius-md)" }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, marginBottom: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <strong>{s.name}</strong>
                      <span className="mono" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                        {formatMinAsTime(s.start_min)} – {formatMinAsTime(s.end_min)}
                        {overnight ? " (overnight)" : ""}
                      </span>
                      {s.strict && <span className="iw-badge red">STRICT</span>}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <button
                        className={`iw-toggle ${s.enabled ? "on" : ""}`}
                        disabled={locked}
                        onClick={() => toggleSchedule(s)}
                      />
                      <button
                        className="iw-btn iw-btn-sm iw-btn-ghost"
                        disabled={locked}
                        onClick={() => deleteSchedule(s.id)}
                      >
                        <IconTrash size={13} />
                      </button>
                    </div>
                  </div>
                  <div style={{ position: "relative", height: 10, background: "var(--bg-high)", borderRadius: 2, overflow: "hidden" }}>
                    {overnight ? (
                      <>
                        <div style={{ position: "absolute", left: `${startPct}%`, right: 0, top: 0, bottom: 0, background: s.strict ? "var(--red)" : "var(--mint)" }} />
                        <div style={{ position: "absolute", left: 0, width: `${endPct}%`, top: 0, bottom: 0, background: s.strict ? "var(--red)" : "var(--mint)" }} />
                      </>
                    ) : (
                      <div style={{ position: "absolute", left: `${startPct}%`, width: `${Math.max(1, endPct - startPct)}%`, top: 0, bottom: 0, background: s.strict ? "var(--red)" : "var(--mint)" }} />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};

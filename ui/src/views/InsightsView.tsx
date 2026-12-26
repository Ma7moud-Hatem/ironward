import React, { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import { formatClockTime, formatMMSS, formatStreak } from "../lib/format";
import { EventRow, InsightsData } from "../lib/types";
import { DailyUnlockedChart, HourlyHeatmap } from "../components/Charts";

const KIND_LABELS: Record<string, { text: string; cls: string }> = {
  unlock: { text: "UNLOCK", cls: "amber" },
  lock_auto: { text: "AUTO-LOCK", cls: "mint" },
  lock_manual: { text: "LOCKED", cls: "mint" },
  panic_lock: { text: "PANIC LOCK", cls: "red" },
  blocked_tab: { text: "TAB CLOSED", cls: "neutral" },
  blocked_app: { text: "APP KILLED", cls: "red" },
  strict_start: { text: "STRICT ON", cls: "red" },
  strict_end: { text: "STRICT OFF", cls: "neutral" },
};

export const InsightsView: React.FC = () => {
  const [insights, setInsights] = useState<InsightsData | null>(null);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [filterKind, setFilterKind] = useState("");

  const load = async (kind = filterKind) => {
    const q = kind ? `?limit=120&kind=${encodeURIComponent(kind)}` : "?limit=120";
    const res = await apiFetch<{ insights: InsightsData; events: EventRow[] }>(`/api/insights${q}`);
    setInsights(res.insights);
    setEvents(res.events);
  };

  useEffect(() => {
    load(filterKind).catch(() => {});
  }, [filterKind]);

  const exportCsv = () => {
    const rows = [
      ["timestamp", "kind", "label", "duration_secs", "drift_ms"].join(","),
      ...events.map((e) =>
        [
          new Date(e.ts_ms).toISOString(),
          e.kind,
          JSON.stringify(e.label),
          e.duration_secs ?? "",
          e.drift_ms ?? "",
        ].join(",")
      ),
    ];
    const blob = new Blob([rows.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "ironward-events.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!insights) {
    return <div className="label-mono" style={{ color: "var(--text-muted)" }}>LOADING TELEMETRY…</div>;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {/* KPI Strip */}
      <div className="iw-telemetry-strip" style={{ gridTemplateColumns: "repeat(5, minmax(0, 1fr))", marginTop: 0 }}>
        <div className="iw-telemetry-cell" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>CURRENT STREAK</span>
          <span className="iw-telemetry-val" style={{ fontSize: 20, color: "var(--mint-text)" }}>
            {formatStreak(insights.current_streak_secs)}
          </span>
        </div>
        <div className="iw-telemetry-cell" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>LONGEST STREAK</span>
          <span className="iw-telemetry-val" style={{ fontSize: 20 }}>{formatStreak(insights.longest_streak_secs)}</span>
        </div>
        <div className="iw-telemetry-cell" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>UNLOCKS TODAY</span>
          <span className="iw-telemetry-val" style={{ fontSize: 20, color: "var(--amber-text)" }}>{insights.unlocks_today}</span>
        </div>
        <div className="iw-telemetry-cell" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>TIME UNLOCKED</span>
          <span className="iw-telemetry-val" style={{ fontSize: 20 }}>{formatMMSS(insights.unlocked_secs_today)}</span>
        </div>
        <div className="iw-telemetry-cell" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>LAST DRIFT</span>
          <span className="iw-telemetry-val" style={{ fontSize: 20, color: "var(--mint-text)" }}>
            {insights.last_lock_drift_ms !== null ? `${insights.last_lock_drift_ms >= 0 ? "+" : ""}${insights.last_lock_drift_ms}ms` : "—"}
          </span>
        </div>
      </div>

      {/* Charts */}
      <div style={{ display: "grid", gridTemplateColumns: "1.2fr 1fr", gap: 16 }}>
        <div className="iw-panel" style={{ padding: 16 }}>
          <div className="label-mono" style={{ color: "var(--text-muted)", marginBottom: 12 }}>
            14-DAY UNLOCKED TIME
          </div>
          <DailyUnlockedChart data={insights.daily_series} />
        </div>
        <div className="iw-panel" style={{ padding: 16, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
          <div>
            <div className="label-mono" style={{ color: "var(--text-muted)", marginBottom: 12 }}>
              24H WEAK-HOUR HEATMAP
            </div>
            <HourlyHeatmap
              hourlyBlocked={insights.hourly_blocked}
              hourlyUnlocks={insights.hourly_unlocks}
            />
          </div>
          <div className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 12 }}>
            {insights.blocked_window} instant closures · {insights.unlocks_week} unlocks in last 7 days
          </div>
        </div>
      </div>

      {/* Event Log */}
      <div className="iw-panel" style={{ padding: 16 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12, gap: 10 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span className="label-mono" style={{ color: "var(--text-muted)" }}>EVENT LOG</span>
            <select className="iw-select" value={filterKind} onChange={(e) => setFilterKind(e.target.value)}>
              <option value="">All events</option>
              <option value="unlock">Unlocks</option>
              <option value="lock_auto">Auto-locks (with drift)</option>
              <option value="blocked_tab">Tabs closed</option>
              <option value="blocked_app">Apps killed</option>
              <option value="panic_lock">Panic locks</option>
            </select>
          </div>
          <button className="iw-btn iw-btn-sm" onClick={exportCsv}>Export CSV</button>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
          {events.length === 0 ? (
            <div style={{ color: "var(--text-muted)", padding: 20, textAlign: "center" }}>No events recorded yet.</div>
          ) : (
            events.map((ev) => {
              const meta = KIND_LABELS[ev.kind] || { text: ev.kind.toUpperCase(), cls: "neutral" };
              return (
                <div
                  key={ev.id}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "92px 105px 1fr 90px 90px",
                    gap: 10,
                    alignItems: "center",
                    padding: "8px 10px",
                    background: "var(--bg-lowest)",
                    border: "1px solid var(--border-subtle)",
                    borderRadius: "var(--radius-sm)",
                    fontSize: 12.5,
                  }}
                >
                  <span className="mono" style={{ color: "var(--text-muted)", fontSize: 11.5 }}>
                    {formatClockTime(ev.ts_ms)}
                  </span>
                  <span className={`iw-badge ${meta.cls}`}>{meta.text}</span>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {ev.label}
                  </span>
                  <span className="mono" style={{ textAlign: "right", color: "var(--text-secondary)" }}>
                    {ev.duration_secs !== null ? formatMMSS(ev.duration_secs) : ""}
                  </span>
                  <span className="mono" style={{ textAlign: "right", color: ev.drift_ms !== null ? "var(--mint-text)" : "var(--text-muted)" }}>
                    {ev.drift_ms !== null ? `${ev.drift_ms >= 0 ? "+" : ""}${ev.drift_ms}ms` : ""}
                  </span>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
};

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "./lib/api";
import { formatClockTime } from "./lib/format";
import { soundEngine } from "./lib/sound";
import { AppState, OathRequest, Rule } from "./lib/types";
import {
  IconChart,
  IconClock,
  IconGrid,
  IconLock,
  IconRefresh,
  IconRules,
  IconSettings,
  LogoMark,
} from "./components/Icons";
import { OathModal } from "./components/OathModal";
import { CommandView } from "./views/CommandView";
import { InsightsView } from "./views/InsightsView";
import { RulesView } from "./views/RulesView";
import { SchedulesView } from "./views/SchedulesView";
import { SettingsView } from "./views/SettingsView";

type TabId = "command" | "rules" | "schedules" | "insights" | "settings";

const NAV_ITEMS: Array<{ id: TabId; label: string; icon: React.FC<{ size?: number }> }> = [
  { id: "command", label: "Command", icon: IconGrid },
  { id: "rules", label: "Rules", icon: IconRules },
  { id: "schedules", label: "Schedules", icon: IconClock },
  { id: "insights", label: "Insights", icon: IconChart },
  { id: "settings", label: "Settings", icon: IconSettings },
];

export const App: React.FC = () => {
  const [state, setState] = useState<AppState | null>(null);
  const [tab, setTab] = useState<TabId>("command");
  const [clockOffsetMs, setClockOffsetMs] = useState(0);
  const [clockNowMs, setClockNowMs] = useState(Date.now());
  const [oathRequest, setOathRequest] = useState<OathRequest | null>(null);
  const [toast, setToast] = useState<{ msg: string; type: "ok" | "error" } | null>(null);
  const [connError, setConnError] = useState(false);
  const toastTimer = useRef<number | null>(null);

  const showToast = useCallback((msg: string, type: "ok" | "error" = "ok") => {
    setToast({ msg, type });
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 3200);
  }, []);

  const applyServerState = useCallback((incoming: AppState) => {
    setState(incoming);
    setConnError(false);
    if (incoming.server_now_ms) {
      setClockOffsetMs(incoming.server_now_ms - Date.now());
    }
  }, []);

  const refreshState = useCallback(async () => {
    try {
      const data = await apiFetch<AppState>("/api/state");
      applyServerState(data);
    } catch (_) {
      setConnError(true);
    }
  }, [applyServerState]);

  useEffect(() => {
    refreshState();

    // Live WebSocket stream for instant T=0 lock updates
    let ws: WebSocket | null = null;
    let closed = false;
    let retryTimer: number | null = null;

    const connect = () => {
      if (closed) return;
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${window.location.host}/ws`);
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "STATE" && msg.payload) {
            applyServerState(msg.payload);
          } else if (msg.type === "LOCK_NOW") {
            soundEngine.lockSeal(true);
            refreshState();
          } else if (msg.type === "BLOCKED_EVENT" && msg.payload) {
            showToast(`Blocked ${msg.payload.label}`, "ok");
          }
        } catch (_) {}
      };
      ws.onclose = () => {
        if (!closed) {
          retryTimer = window.setTimeout(connect, 2000);
        }
      };
    };

    connect();
    return () => {
      closed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      ws?.close();
    };
  }, [applyServerState, refreshState, showToast]);

  // Smooth sub-second UI clock synchronized to daemon wall clock
  useEffect(() => {
    const id = window.setInterval(() => setClockNowMs(Date.now() + clockOffsetMs), 250);
    return () => window.clearInterval(id);
  }, [clockOffsetMs]);

  const handlePanicLock = async () => {
    try {
      await apiFetch("/api/panic", { method: "POST" });
      soundEngine.lockSeal(state?.settings.audio.alert_sound ?? true);
      showToast("Panic Lock engaged — all targets sealed.", "ok");
      await refreshState();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "Panic lock failed", "error");
    }
  };

  const handleLockUnlockId = async (unlockId: string) => {
    try {
      await apiFetch("/api/lock", { method: "POST", body: JSON.stringify({ unlock_id: unlockId }) });
      soundEngine.lockSeal(state?.settings.audio.alert_sound ?? true);
      showToast("Re-locked and sealed.", "ok");
      await refreshState();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "Lock failed", "error");
    }
  };

  const handleLockGroup = async (groupId: string) => {
    try {
      await apiFetch("/api/lock", { method: "POST", body: JSON.stringify({ group_id: groupId }) });
      soundEngine.lockSeal(state?.settings.audio.alert_sound ?? true);
      await refreshState();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "Lock failed", "error");
    }
  };

  const handleGuardedApiError = useCallback(
    (
      err: unknown,
      retryMethod: "PATCH" | "PUT" | "POST" | "DELETE",
      retryPath: string,
      retryBody: Record<string, unknown>,
      actionLabel: string,
      successMessage: string
    ) => {
      if (err instanceof ApiError && err.data.oath_required && typeof err.data.action === "string") {
        setOathRequest({
          mode: "action",
          action: err.data.action as Extract<OathRequest, { mode: "action" }>["action"],
          targetId: String(err.data.target_id || ""),
          actionLabel,
          retryMethod,
          retryPath,
          retryBody,
          successMessage,
        });
        return;
      }
      showToast(err instanceof Error ? err.message : "Action denied", "error");
    },
    [showToast]
  );

  const handleToggleRule = async (rule: Rule) => {
    if (rule.enabled) {
      // Turning an active app/site off offers Timed Unblock (default) OR permanent disable
      setOathRequest({
        mode: "unlock",
        scope: "rule",
        targetId: rule.id,
        allowDisable: true,
      });
      return;
    }
    const body = { enabled: true };
    const path = `/api/rules/${rule.id}`;
    try {
      await apiFetch(path, { method: "PATCH", body: JSON.stringify(body) });
      showToast(`${rule.label} blocked`, "ok");
      await refreshState();
    } catch (err: unknown) {
      handleGuardedApiError(err, "PATCH", path, body, `Enable ${rule.label}`, `${rule.label} blocked.`);
    }
  };

  const handleRotateFeedback = async () => {
    try {
      const res = await apiFetch<{ feedback: AppState["feedback"] }>("/api/feedback/rotate", { method: "POST" });
      setState((prev) => (prev ? { ...prev, feedback: res.feedback } : prev));
    } catch (_) {}
  };

  if (!state) {
    return (
      <div style={{ display: "grid", placeItems: "center", height: "100vh", background: "var(--bg-base)", color: "var(--text-muted)" }}>
        <div style={{ textAlign: "center" }}>
          <LogoMark size={34} />
          <div className="label-mono" style={{ marginTop: 14 }}>
            {connError ? "IRONWARD DAEMON UNREACHABLE · CHECK SYSTEMCTL" : "CONNECTING TO IRONWARD DAEMON…"}
          </div>
        </div>
      </div>
    );
  }

  const unlockedCount = state.active_unlocks.length;
  const guardedGroups = state.groups.filter((g) => !g.is_unlocked).length;
  const strictCount = state.strict_locks.length;
  const layersOk = state.summary.layers_live === state.summary.layers_total;

  return (
    <div className="iw-shell">
      {/* Left Navigation Rail */}
      <aside className="iw-rail">
        <div className="iw-brand">
          <LogoMark size={26} />
          <div>
            <div className="iw-brand-title">IRONWARD</div>
            <div className="iw-brand-sub">iw-daemon · v{state.version}</div>
          </div>
        </div>

        <nav className="iw-nav">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={`iw-nav-item ${tab === id ? "active" : ""}`}
              onClick={() => setTab(id)}
            >
              <Icon size={16} />
              <span>{label}</span>
            </button>
          ))}
        </nav>

        <div className="iw-rail-footer">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 11 }} className="mono">
            <span style={{ color: "var(--text-muted)" }}>CHROME EXT</span>
            <span style={{ color: state.connections.chrome ? "var(--mint-text)" : "var(--text-muted)" }}>
              {state.connections.chrome ? "LIVE" : "OFF"}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 11 }} className="mono">
            <span style={{ color: "var(--text-muted)" }}>FIREFOX EXT</span>
            <span style={{ color: state.connections.firefox ? "var(--mint-text)" : "var(--text-muted)" }}>
              {state.connections.firefox ? "LIVE" : "OFF"}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 11 }} className="mono">
            <span style={{ color: "var(--text-muted)" }}>TRAY</span>
            <span style={{ color: state.connections.tray ? "var(--mint-text)" : "var(--text-muted)" }}>
              {state.connections.tray ? "LIVE" : "OFF"}
            </span>
          </div>
        </div>
      </aside>

      {/* Main Operational Deck */}
      <div className="iw-main">
        <header className="iw-topbar">
          <div className="iw-topbar-left">
            <div className="iw-status-line">
              <span className={`iw-dot ${strictCount > 0 ? "red" : unlockedCount > 0 ? "amber" : "mint"}`} />
              <span>
                {strictCount > 0
                  ? `STRICT LOCK · ${guardedGroups} GROUPS SEALED`
                  : unlockedCount > 0
                  ? `${unlockedCount} UNLOCKED · ${guardedGroups} GROUPS GUARDED`
                  : `ALL GUARDED · ${guardedGroups} GROUPS SEALED`}
              </span>
            </div>
            <span style={{ color: "var(--border-strong)" }}>|</span>
            <div className={`iw-layer-pill ${layersOk ? "" : "warn"}`} onClick={() => setTab("settings")} style={{ cursor: "pointer" }}>
              <span className={`iw-dot ${layersOk ? "mint" : "amber"}`} />
              {state.summary.layers_live}/{state.summary.layers_total} LIVE
            </div>
          </div>

          <button className="iw-btn iw-btn-panic" onClick={handlePanicLock}>
            <IconLock size={14} />
            Panic Lock
          </button>
        </header>

        {state.settings.feedback.banner_visible && (
          <div className="iw-feedback-strip">
            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {state.feedback.text}
            </span>
            <div style={{ display: "flex", alignItems: "center", gap: 14, flexShrink: 0 }}>
              <button
                type="button"
                onClick={handleRotateFeedback}
                title="Next reflection"
                style={{ background: "none", border: "none", color: "var(--text-muted)", padding: 2, display: "flex" }}
              >
                <IconRefresh size={13} />
              </button>
              <span className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                {formatClockTime(clockNowMs)}
              </span>
            </div>
          </div>
        )}

        <main className="iw-content">
          {tab === "command" && (
            <CommandView
              state={state}
              clockNowMs={clockNowMs}
              onUnlockTarget={(scope, targetId) => setOathRequest({ mode: "unlock", scope, targetId })}
              onLockUnlockId={handleLockUnlockId}
              onLockGroup={handleLockGroup}
              onToggleRule={handleToggleRule}
            />
          )}
          {tab === "rules" && (
            <RulesView
              state={state}
              onRefresh={refreshState}
              onToast={showToast}
              onUnlockTarget={(scope, targetId) => setOathRequest({ mode: "unlock", scope, targetId })}
              onRequestOath={(req) => setOathRequest(req)}
            />
          )}
          {tab === "schedules" && (
            <SchedulesView
              state={state}
              clockNowMs={clockNowMs}
              onRefresh={refreshState}
              onToast={showToast}
              onRequestOath={(req) => setOathRequest(req)}
            />
          )}
          {tab === "insights" && <InsightsView />}
          {tab === "settings" && (
            <SettingsView
              state={state}
              onRefresh={refreshState}
              onToast={showToast}
              onRequestOath={(req) => setOathRequest(req)}
            />
          )}
        </main>
      </div>

      {/* Full-viewport Oath Unlock / Protected Action Ceremony */}
      {oathRequest && (
        <OathModal
          request={oathRequest}
          initialAudioEnabled={state.settings.audio.keystroke_audio}
          onClose={() => setOathRequest(null)}
          onSuccess={(message) => {
            setOathRequest(null);
            showToast(message, "ok");
            refreshState();
          }}
        />
      )}

      {toast && <div className={`iw-toast ${toast.type}`}>{toast.msg}</div>}
    </div>
  );
};

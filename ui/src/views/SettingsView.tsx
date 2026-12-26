import React, { useEffect, useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { AppState, OathRequest, Settings } from "../lib/types";
import { IconPlus, IconRefresh, IconTrash } from "../components/Icons";

interface DiagResult {
  layers: Array<{ id: string; name: string; enabled: boolean; ok: boolean; detail: string }>;
  native_hosts: { chrome: boolean; firefox: boolean };
  tray_connected: boolean;
  dns_probe?: { tested: string | null; resolved_ips: string[]; blocked_verified: boolean };
  legacy_scripts?: Array<{ script: string; found: boolean; domain: string }>;
}

interface QuoteItem {
  id: string;
  category: string;
  text: string;
  custom: boolean;
  enabled: boolean;
}

interface SettingsViewProps {
  state: AppState;
  onRefresh: () => Promise<void>;
  onToast: (msg: string, type?: "ok" | "error") => void;
  onRequestOath: (req: OathRequest) => void;
}

export const SettingsView: React.FC<SettingsViewProps> = ({ state, onRefresh, onToast, onRequestOath }) => {
  const [diag, setDiag] = useState<DiagResult | null>(null);
  const [quotes, setQuotes] = useState<QuoteItem[]>([]);
  const [newQuote, setNewQuote] = useState("");
  const [newQuoteCat, setNewQuoteCat] = useState("idle");

  const runDiag = async () => {
    try {
      const res = await apiFetch<DiagResult>("/api/diagnostics");
      setDiag(res);
    } catch (err: unknown) {
      onToast(err instanceof Error ? err.message : "Diagnostics failed", "error");
    }
  };

  const loadQuotes = async () => {
    try {
      const res = await apiFetch<{ quotes: QuoteItem[] }>("/api/quotes");
      setQuotes(res.quotes);
    } catch (_) {}
  };

  useEffect(() => {
    runDiag();
    loadQuotes();
  }, []);

  const patchSettings = async (patch: Partial<Settings>) => {
    try {
      await apiFetch("/api/settings", { method: "PATCH", body: JSON.stringify(patch) });
      onToast("Settings applied", "ok");
      await onRefresh();
      runDiag();
    } catch (err: unknown) {
      if (err instanceof ApiError && err.data.oath_required && typeof err.data.action === "string") {
        onRequestOath({
          mode: "action",
          action: err.data.action as Extract<OathRequest, { mode: "action" }>["action"],
          targetId: String(err.data.target_id || "settings"),
          actionLabel: "Weaken Protection Settings",
          retryMethod: "PATCH",
          retryPath: "/api/settings",
          retryBody: patch as Record<string, unknown>,
          successMessage: "Settings updated.",
        });
        return;
      }
      onToast(err instanceof Error ? err.message : "Update failed", "error");
    }
  };

  const addQuote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newQuote.trim()) return;
    try {
      await apiFetch("/api/quotes", {
        method: "POST",
        body: JSON.stringify({ text: newQuote.trim(), category: newQuoteCat }),
      });
      setNewQuote("");
      await loadQuotes();
      onToast("Added your reflection line", "ok");
    } catch (err: unknown) {
      onToast(err instanceof Error ? err.message : "Failed", "error");
    }
  };

  const deleteQuote = async (id: string) => {
    await apiFetch(`/api/quotes/${id}`, { method: "DELETE" });
    await loadQuotes();
  };

  const exportConfig = async () => {
    const data = await apiFetch("/api/export");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "ironward-backup.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  const s = state.settings;
  const locked = state.settings_locked;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {locked && (
        <div className="iw-badge red" style={{ padding: "8px 12px" }}>
          {state.settings_locked_reason}
        </div>
      )}

      {/* Diagnostics */}
      <div className="iw-panel" style={{ padding: 18 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
          <div>
            <h3 style={{ margin: 0, fontFamily: "var(--font-display)", fontSize: 16 }}>Layer Integrity Diagnostics</h3>
            <div className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 2 }}>
              Verifies hosts block, DNS resolution, socket kill, browser policies, and extension heartbeats.
            </div>
          </div>
          <button className="iw-btn iw-btn-sm" onClick={runDiag}>
            <IconRefresh size={13} /> Run Integrity Test
          </button>
        </div>

        {diag && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 8 }}>
            {diag.layers.map((l) => (
              <div key={l.id} className="iw-rule-row">
                <div>
                  <div style={{ fontWeight: 500, fontSize: 13 }}>{l.name}</div>
                  <div className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>{l.detail}</div>
                </div>
                <span className={`iw-badge ${l.ok ? "mint" : "amber"}`}>{l.ok ? "LIVE" : "CHECK"}</span>
              </div>
            ))}
            {diag.dns_probe?.tested && (
              <div className="iw-rule-row" style={{ gridColumn: "1 / -1" }}>
                <div>
                  <div style={{ fontWeight: 500, fontSize: 13 }}>Live DNS Probe: {diag.dns_probe.tested}</div>
                  <div className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    Resolves to: {diag.dns_probe.resolved_ips.join(", ") || "none"}
                  </div>
                </div>
                <span className={`iw-badge ${diag.dns_probe.blocked_verified ? "mint" : "red"}`}>
                  {diag.dns_probe.blocked_verified ? "SEALED" : "EXPOSED"}
                </span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Enforcement Layers & Audio */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <div className="iw-panel" style={{ padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>PROTECTION LAYERS</span>
          {(
            [
              ["hosts", "/etc/hosts Guard (IPv4 + IPv6 + subdomains)"],
              ["dns_flush", "Flush systemd-resolved cache on lock"],
              ["socket_kill", "Destroy open TCP/UDP sockets (ss -K)"],
              ["iptables", "Extra iptables IP reject chain (opt-in)"],
              ["browser_policies", "Chrome & Firefox DoH-off managed policies"],
              ["chrome_url_blocklist", "Sync Chrome URLBlocklist / Firefox WebsiteFilter"],
              ["process_killer", "Desktop app process killer (SIGTERM → SIGKILL)"],
            ] as const
          ).map(([key, label]) => (
            <div key={key} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
              <span style={{ fontSize: 13 }}>{label}</span>
              <button
                className={`iw-toggle ${s.layers[key] ? "on" : ""}`}
                disabled={locked}
                onClick={() => patchSettings({ layers: { ...s.layers, [key]: !s.layers[key] } })}
              />
            </div>
          ))}
        </div>

        <div className="iw-panel" style={{ padding: 18, display: "flex", flexDirection: "column", gap: 12 }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>TIMING, AUDIO &amp; NOTIFICATIONS</span>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13 }}>Keystroke sound effects in Oath Ceremony</span>
            <button
              className={`iw-toggle ${s.audio.keystroke_audio ? "on" : ""}`}
              onClick={() => patchSettings({ audio: { ...s.audio, keystroke_audio: !s.audio.keystroke_audio } })}
            />
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13 }}>System chime on lock / warning</span>
            <button
              className={`iw-toggle ${s.audio.alert_sound ? "on" : ""}`}
              onClick={() => patchSettings({ audio: { ...s.audio, alert_sound: !s.audio.alert_sound } })}
            />
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13 }}>Pre-lock warning lead time</span>
            <select
              className="iw-select mono"
              value={s.audio.pre_lock_warning_secs}
              onChange={(e) => patchSettings({ audio: { ...s.audio, pre_lock_warning_secs: parseInt(e.target.value, 10) } })}
            >
              <option value={0}>Silent instant close</option>
              <option value={5}>5 seconds before</option>
              <option value={10}>10 seconds before</option>
              <option value={30}>30 seconds before</option>
            </select>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13 }}>Enforce server typing-speed floor (anti-paste)</span>
            <button
              className={`iw-toggle ${s.oath.enforce_speed_floor ? "on" : ""}`}
              disabled={locked}
              onClick={() => patchSettings({ oath: { enforce_speed_floor: !s.oath.enforce_speed_floor } })}
            />
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13 }}>Require Arabic oath for all weakening actions</span>
            <button
              className={`iw-toggle ${s.strict.require_oath_for_all ? "on" : ""}`}
              disabled={locked}
              onClick={() => patchSettings({ strict: { ...s.strict, require_oath_for_all: !s.strict.require_oath_for_all } })}
            />
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13 }}>Lock settings during Strict Focus</span>
            <button
              className={`iw-toggle ${s.strict.lock_settings_during_strict ? "on" : ""}`}
              disabled={locked}
              onClick={() => patchSettings({ strict: { ...s.strict, lock_settings_during_strict: !s.strict.lock_settings_during_strict } })}
            />
          </div>
          <div style={{ marginTop: "auto", paddingTop: 10, borderTop: "1px solid var(--border-subtle)", display: "flex", justifyContent: "space-between" }}>
            <span className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
              Legacy /usr/local/bin/* scripts kept untouched.
            </span>
            <button className="iw-btn iw-btn-sm" onClick={exportConfig}>Export JSON</button>
          </div>
        </div>
      </div>

      {/* Custom Feedback Voice Deck */}
      <div className="iw-panel" style={{ padding: 18 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
          <div>
            <h3 style={{ margin: 0, fontFamily: "var(--font-display)", fontSize: 16 }}>Feedback Voice</h3>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
              Add lines in your own voice so reminders never feel generic or repetitive.
            </div>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span className="label-mono" style={{ color: "var(--text-muted)" }}>SHOW STRIP</span>
            <button
              className={`iw-toggle ${s.feedback.banner_visible ? "on" : ""}`}
              onClick={() => patchSettings({ feedback: { ...s.feedback, banner_visible: !s.feedback.banner_visible } })}
            />
          </label>
        </div>

        <form onSubmit={addQuote} style={{ display: "grid", gridTemplateColumns: "1fr 150px auto", gap: 8, marginBottom: 12 }}>
          <input
            className="iw-input"
            placeholder="Write a sharp, grounded reminder line…"
            value={newQuote}
            onChange={(e) => setNewQuote(e.target.value)}
          />
          <select className="iw-select" value={newQuoteCat} onChange={(e) => setNewQuoteCat(e.target.value)}>
            <option value="idle">General</option>
            <option value="streak">Streak</option>
            <option value="clean_return">Clean Return</option>
            <option value="repeated_unlock">Repeated Unlock</option>
            <option value="strict_mode">Strict Mode</option>
          </select>
          <button type="submit" className="iw-btn iw-btn-amber"><IconPlus size={14} /> Add Line</button>
        </form>

        <div style={{ display: "flex", flexDirection: "column", gap: 5, maxHeight: 210, overflowY: "auto" }}>
          {quotes.filter((q) => q.custom).length === 0 && (
            <div className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", padding: "4px 0" }}>
              Showing {quotes.length} curated built-in reflections. Add your own above to prioritize them.
            </div>
          )}
          {quotes.filter((q) => q.custom).map((q) => (
            <div key={q.id} className="iw-rule-row">
              <span>{q.text} <span className="iw-badge neutral">{q.category}</span></span>
              <button className="iw-btn iw-btn-sm iw-btn-ghost" onClick={() => deleteQuote(q.id)}>
                <IconTrash size={13} />
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

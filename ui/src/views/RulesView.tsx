import React, { useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { AppState, Group, OathRequest, Rule } from "../lib/types";
import { IconEdit, IconPlus, IconTrash } from "../components/Icons";

const COLOR_OPTIONS = ["cobalt", "copper", "teal", "rose", "ochre", "slate"];
const COLOR_HEX: Record<string, string> = {
  cobalt: "#3B82F6",
  copper: "#D97706",
  teal: "#14B8A6",
  rose: "#C04A7A",
  ochre: "#CA9A04",
  slate: "#6376D6",
};

const QUICK_CHIPS = [
  { label: "WhatsApp Web", kind: "domain" as const, pattern: "web.whatsapp.com", group: "social" },
  { label: "Messenger", kind: "domain" as const, pattern: "messenger.com", group: "social" },
  { label: "Instagram", kind: "domain" as const, pattern: "instagram.com", group: "social" },
  { label: "X / Twitter", kind: "domain" as const, pattern: "x.com", group: "social" },
  { label: "Reddit", kind: "domain" as const, pattern: "reddit.com", group: "social" },
  { label: "YT Shorts", kind: "url" as const, pattern: "youtube.com/shorts", group: "video" },
  { label: "Discord", kind: "app" as const, pattern: "discord", group: "apps" },
  { label: "Steam", kind: "app" as const, pattern: "steam", group: "apps" },
];

interface RulesViewProps {
  state: AppState;
  onRefresh: () => Promise<void>;
  onToast: (msg: string, type?: "ok" | "error") => void;
  onUnlockTarget: (scope: "group" | "rule", targetId: string) => void;
  onRequestOath: (req: OathRequest) => void;
}

export const RulesView: React.FC<RulesViewProps> = ({ state, onRefresh, onToast, onUnlockTarget, onRequestOath }) => {
  const [selectedGroupId, setSelectedGroupId] = useState(state.groups[0]?.id || "");
  const [newRuleKind, setNewRuleKind] = useState<Rule["kind"]>("domain");
  const [newRulePattern, setNewRulePattern] = useState("");
  const [newRuleLabel, setNewRuleLabel] = useState("");
  const [newRuleOath, setNewRuleOath] = useState("");
  const [showNewGroup, setShowNewGroup] = useState(false);
  const [gName, setGName] = useState("");
  const [gColor, setGColor] = useState("cobalt");
  const [gOath, setGOath] = useState("والله العظيم انا واعي اني بفتح المجموعة دي");
  const [editingGroup, setEditingGroup] = useState<{ id: string; name: string; color: string } | null>(null);
  const [editingRule, setEditingRule] = useState<{
    id: string;
    label: string;
    pattern: string;
    oath_phrase: string;
    group_id: string;
    include_subdomains: boolean;
    kind: Rule["kind"];
  } | null>(null);
  const [procPicker, setProcPicker] = useState<Array<{ pattern: string; comm: string }>>([]);
  const [showProcs, setShowProcs] = useState(false);

  const selectedGroup: Group | undefined =
    state.groups.find((g) => g.id === selectedGroupId) || state.groups[0];

  const addRule = async (kind: Rule["kind"], pattern: string, label: string, oath?: string) => {
    if (!selectedGroup) return;
    try {
      await apiFetch("/api/rules", {
        method: "POST",
        body: JSON.stringify({
          group_id: selectedGroup.id,
          kind,
          pattern,
          label: label || pattern,
          include_subdomains: kind === "domain",
          enabled: true,
          oath_phrase: oath?.trim() || null,
        }),
      });
      setNewRulePattern("");
      setNewRuleLabel("");
      setNewRuleOath("");
      onToast(`Added ${label || pattern} to ${selectedGroup.name}`, "ok");
      await onRefresh();
    } catch (err: unknown) {
      onToast(err instanceof Error ? err.message : "Failed to add rule", "error");
    }
  };

  const catchOathOrToast = (
    err: unknown,
    retryMethod: "PATCH" | "DELETE",
    retryPath: string,
    retryBody: Record<string, unknown>,
    actionLabel: string,
    successMessage: string
  ) => {
    if (err instanceof ApiError && err.data.oath_required && typeof err.data.action === "string") {
      onRequestOath({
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
    onToast(err instanceof Error ? err.message : "Update failed", "error");
  };

  const toggleRule = async (r: Rule) => {
    if (r.enabled) {
      onRequestOath({
        mode: "unlock",
        scope: "rule",
        targetId: r.id,
        allowDisable: true,
      });
      return;
    }
    const body = { enabled: true };
    const path = `/api/rules/${r.id}`;
    try {
      await apiFetch(path, { method: "PATCH", body: JSON.stringify(body) });
      onToast(`${r.label} blocked`, "ok");
      await onRefresh();
    } catch (err: unknown) {
      catchOathOrToast(err, "PATCH", path, body, `Enable ${r.label}`, `${r.label} blocked.`);
    }
  };

  const deleteRule = async (r: Rule) => {
    const path = `/api/rules/${r.id}`;
    try {
      await apiFetch(path, { method: "DELETE" });
      onToast(`Removed ${r.label}`, "ok");
      await onRefresh();
    } catch (err: unknown) {
      catchOathOrToast(err, "DELETE", path, {}, `Delete ${r.label}`, `Removed ${r.label}.`);
    }
  };

  const updateGroup = async (gid: string, patch: Partial<Group>) => {
    const path = `/api/groups/${gid}`;
    try {
      await apiFetch(path, { method: "PATCH", body: JSON.stringify(patch) });
      onToast("Group updated", "ok");
      await onRefresh();
    } catch (err: unknown) {
      catchOathOrToast(err, "PATCH", path, patch as Record<string, unknown>, "Edit Group Policy", "Group updated.");
    }
  };

  const deleteGroup = async (g: Group) => {
    const path = `/api/groups/${g.id}`;
    try {
      await apiFetch(path, { method: "DELETE" });
      onToast(`Deleted group ${g.name}`, "ok");
      setSelectedGroupId("");
      await onRefresh();
    } catch (err: unknown) {
      catchOathOrToast(err, "DELETE", path, {}, `Delete ${g.name}`, `Deleted group ${g.name}.`);
    }
  };

  const saveEditedRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingRule) return;
    const patch = {
      label: editingRule.label.trim() || editingRule.pattern.trim(),
      pattern: editingRule.pattern.trim(),
      oath_phrase: editingRule.oath_phrase.trim() || null,
      group_id: editingRule.group_id,
      include_subdomains: editingRule.include_subdomains,
    };
    const path = `/api/rules/${editingRule.id}`;
    try {
      await apiFetch(path, { method: "PATCH", body: JSON.stringify(patch) });
      setEditingRule(null);
      onToast("Rule updated", "ok");
      await onRefresh();
    } catch (err: unknown) {
      setEditingRule(null);
      catchOathOrToast(err, "PATCH", path, patch, `Edit ${patch.label}`, "Rule updated.");
    }
  };

  const createGroup = async () => {
    if (!gName.trim()) return;
    try {
      const res = await apiFetch<{ group: Group }>("/api/groups", {
        method: "POST",
        body: JSON.stringify({ name: gName.trim(), color: gColor, oath_phrase: gOath }),
      });
      setShowNewGroup(false);
      setGName("");
      setSelectedGroupId(res.group.id);
      onToast(`Created group ${res.group.name}`, "ok");
      await onRefresh();
    } catch (err: unknown) {
      onToast(err instanceof Error ? err.message : "Failed to create group", "error");
    }
  };

  const loadRunningProcs = async () => {
    try {
      const res = await apiFetch<{ processes: Array<{ pattern: string; comm: string }> }>("/api/processes");
      setProcPicker(res.processes);
      setShowProcs(true);
    } catch (err: unknown) {
      onToast(err instanceof Error ? err.message : "Cannot list processes", "error");
    }
  };

  const locked = state.settings_locked;

  return (
    <div style={{ display: "grid", gridTemplateColumns: "260px 1fr", gap: 18, minHeight: 0, flex: 1 }}>
      {/* Groups List */}
      <div className="iw-panel" style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <span className="label-mono" style={{ color: "var(--text-muted)" }}>GROUPS</span>
          <button
            className="iw-btn iw-btn-sm"
            disabled={locked}
            onClick={() => setShowNewGroup(true)}
          >
            <IconPlus size={13} /> New
          </button>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {state.groups.map((g) => {
            const active = selectedGroup?.id === g.id;
            return (
              <button
                key={g.id}
                onClick={() => setSelectedGroupId(g.id)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "10px 12px",
                  borderRadius: "var(--radius-md)",
                  border: `1px solid ${active ? "var(--border-strong)" : "transparent"}`,
                  background: active ? "var(--bg-surface)" : "transparent",
                  textAlign: "left",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
                  <span className="iw-group-swatch" style={{ background: g.color_hex }} />
                  <div>
                    <div style={{ fontWeight: 600, fontSize: 13.5 }}>{g.name}</div>
                    <div className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                      {g.enabled_count}/{g.total_count} active
                    </div>
                  </div>
                </div>
                {g.is_strict && <span className="iw-badge red">STRICT</span>}
              </button>
            );
          })}
        </div>

        <div style={{ marginTop: "auto", paddingTop: 12, borderTop: "1px solid var(--border-subtle)" }}>
          <div className="label-mono" style={{ color: "var(--text-muted)", marginBottom: 8 }}>
            QUICK ADD PRESETS
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
            {QUICK_CHIPS.map((chip) => {
              const exists = selectedGroup?.rules.some((r) => r.pattern === chip.pattern);
              return (
                <button
                  key={chip.pattern}
                  disabled={locked || exists}
                  className="iw-btn iw-btn-sm iw-btn-ghost"
                  onClick={() => addRule(chip.kind, chip.pattern, chip.label)}
                >
                  + {chip.label}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Selected Group Details & Entries */}
      {!selectedGroup ? (
        <div className="iw-panel" style={{ padding: 32, display: "grid", placeItems: "center", color: "var(--text-muted)" }}>
          <div style={{ textAlign: "center" }}>
            <div style={{ marginBottom: 12 }}>No groups yet.</div>
            <button className="iw-btn iw-btn-amber" disabled={locked} onClick={() => setShowNewGroup(true)}>
              <IconPlus size={14} /> Create First Group
            </button>
          </div>
        </div>
      ) : (
        <div className="iw-panel" style={{ padding: 18, display: "flex", flexDirection: "column", gap: 16, overflowY: "auto" }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
              <span className="iw-group-swatch" style={{ width: 10, height: 10, background: selectedGroup.color_hex }} />
              <div style={{ minWidth: 0 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <h2 style={{ margin: 0, fontFamily: "var(--font-display)", fontSize: 20, fontWeight: 600 }}>
                    {selectedGroup.name}
                  </h2>
                  <button
                    type="button"
                    className="iw-btn iw-btn-sm iw-btn-ghost"
                    disabled={locked}
                    title="Rename or recolor group"
                    onClick={() =>
                      setEditingGroup({
                        id: selectedGroup.id,
                        name: selectedGroup.name,
                        color: selectedGroup.color,
                      })
                    }
                  >
                    <IconEdit size={13} />
                  </button>
                </div>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 3 }}>
                  <span dir="auto">{selectedGroup.oath_phrase}</span>
                </div>
              </div>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <button
                type="button"
                className={`iw-toggle ${selectedGroup.enabled ? "on" : ""}`}
                disabled={locked || (selectedGroup.is_strict && selectedGroup.enabled)}
                title={selectedGroup.enabled ? "Disable entire group (oath required)" : "Enable group"}
                onClick={() => updateGroup(selectedGroup.id, { enabled: !selectedGroup.enabled })}
              />
              <button
                className="iw-btn iw-btn-sm"
                disabled={selectedGroup.is_strict}
                onClick={() => onUnlockTarget("group", selectedGroup.id)}
              >
                Unlock Group
              </button>
              <button
                type="button"
                className="iw-btn iw-btn-sm iw-btn-ghost"
                disabled={locked || selectedGroup.is_strict}
                title="Delete group (oath required)"
                onClick={() => deleteGroup(selectedGroup)}
              >
                <IconTrash size={14} />
              </button>
            </div>
          </div>

          {/* Group Settings Row */}
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "1.6fr 0.7fr 0.7fr 0.6fr",
              gap: 10,
              padding: 12,
              background: "var(--bg-lowest)",
              border: "1px solid var(--border-subtle)",
              borderRadius: "var(--radius-md)",
            }}
          >
            <div>
              <div className="label-mono" style={{ color: "var(--text-muted)", marginBottom: 4 }}>GROUP OATH</div>
              <input
                className="iw-input"
                style={{ width: "100%" }}
                dir="auto"
                disabled={locked}
                defaultValue={selectedGroup.oath_phrase}
                key={`oath-${selectedGroup.id}-${selectedGroup.oath_phrase}`}
                onBlur={(e) => {
                  if (e.target.value.trim() && e.target.value.trim() !== selectedGroup.oath_phrase) {
                    updateGroup(selectedGroup.id, { oath_phrase: e.target.value.trim() });
                  }
                }}
              />
            </div>
            <div>
              <div className="label-mono" style={{ color: "var(--text-muted)", marginBottom: 4 }}>MAX UNLOCK (MIN)</div>
              <input
                type="number"
                className="iw-input mono"
                style={{ width: "100%" }}
                min={1}
                max={240}
                disabled={locked}
                defaultValue={Math.round(selectedGroup.max_unlock_secs / 60)}
                key={`max-${selectedGroup.id}-${selectedGroup.max_unlock_secs}`}
                onBlur={(e) => {
                  const mins = Math.max(1, parseInt(e.target.value || "30", 10));
                  if (mins * 60 !== selectedGroup.max_unlock_secs) {
                    updateGroup(selectedGroup.id, { max_unlock_secs: mins * 60 });
                  }
                }}
              />
            </div>
            <div>
              <div className="label-mono" style={{ color: "var(--text-muted)", marginBottom: 4 }}>COOLDOWN (SEC)</div>
              <input
                type="number"
                className="iw-input mono"
                style={{ width: "100%" }}
                min={0}
                max={86400}
                disabled={locked}
                defaultValue={selectedGroup.cooldown_secs}
                key={`cd-${selectedGroup.id}-${selectedGroup.cooldown_secs}`}
                onBlur={(e) => {
                  const s = Math.max(0, parseInt(e.target.value || "0", 10));
                  if (s !== selectedGroup.cooldown_secs) {
                    updateGroup(selectedGroup.id, { cooldown_secs: s });
                  }
                }}
              />
            </div>
            <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "flex-end", gap: 6 }}>
              <span className="label-mono" style={{ color: "var(--text-muted)" }}>STRICT ONLY</span>
              <button
                className={`iw-toggle ${selectedGroup.strict_only ? "on" : ""}`}
                disabled={locked || selectedGroup.is_strict}
                onClick={() => updateGroup(selectedGroup.id, { strict_only: !selectedGroup.strict_only })}
              />
            </div>
          </div>

          {/* Add Entry Form */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              addRule(newRuleKind, newRulePattern, newRuleLabel, newRuleOath);
            }}
            style={{
              display: "grid",
              gridTemplateColumns: "110px 1.2fr 1fr auto",
              gap: 8,
              alignItems: "center",
            }}
          >
            <select
              className="iw-select"
              value={newRuleKind}
              disabled={locked}
              onChange={(e) => setNewRuleKind(e.target.value as Rule["kind"])}
            >
              <option value="domain">Domain</option>
              <option value="url">URL Path</option>
              <option value="keyword">Keyword</option>
              <option value="app">Desktop App</option>
            </select>
            <input
              className="iw-input mono"
              disabled={locked}
              placeholder={
                newRuleKind === "domain"
                  ? "web.whatsapp.com"
                  : newRuleKind === "url"
                  ? "youtube.com/shorts"
                  : newRuleKind === "keyword"
                  ? "reels"
                  : "discord"
              }
              value={newRulePattern}
              onChange={(e) => setNewRulePattern(e.target.value)}
            />
            <input
              className="iw-input"
              disabled={locked}
              placeholder="Label (optional)"
              value={newRuleLabel}
              onChange={(e) => setNewRuleLabel(e.target.value)}
            />
            <div style={{ display: "flex", gap: 6 }}>
              {newRuleKind === "app" && (
                <button type="button" className="iw-btn" onClick={loadRunningProcs}>
                  Pick App
                </button>
              )}
              <button type="submit" className="iw-btn iw-btn-amber" disabled={locked || !newRulePattern.trim()}>
                <IconPlus size={14} /> Add
              </button>
            </div>
          </form>

          {/* Entries List */}
          <div style={{ display: "flex", flexDirection: "column", gap: 7 }}>
            {selectedGroup.rules.map((r) => (
              <div
                key={r.id}
                className="iw-rule-row"
                style={{ padding: "11px 14px", opacity: r.enabled ? 1 : 0.6 }}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span style={{ fontWeight: 600 }}>{r.label}</span>
                    <span className="iw-badge neutral">{r.kind}</span>
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 2 }}>
                    {r.pattern} · <span dir="auto">{r.oath_phrase || selectedGroup.oath_phrase}</span>
                  </div>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  {r.enabled && (
                    <button
                      className="iw-btn iw-btn-sm iw-btn-ghost"
                      disabled={selectedGroup.is_strict}
                      onClick={() => onUnlockTarget("rule", r.id)}
                    >
                      Unlock
                    </button>
                  )}
                  <button
                    className={`iw-toggle ${r.enabled ? "on" : ""}`}
                    disabled={locked || (selectedGroup.is_strict && r.enabled)}
                    onClick={() => toggleRule(r)}
                  />
                  <button
                    className="iw-btn iw-btn-sm iw-btn-ghost"
                    disabled={locked || selectedGroup.is_strict}
                    onClick={() =>
                      setEditingRule({
                        id: r.id,
                        label: r.label,
                        pattern: r.pattern,
                        oath_phrase: r.oath_phrase || "",
                        group_id: r.group_id,
                        include_subdomains: r.include_subdomains,
                        kind: r.kind,
                      })
                    }
                    title="Edit rule"
                  >
                    <IconEdit size={13} />
                  </button>
                  <button
                    className="iw-btn iw-btn-sm iw-btn-ghost"
                    disabled={locked || selectedGroup.is_strict}
                    onClick={() => deleteRule(r)}
                    title="Delete rule"
                  >
                    <IconTrash size={13} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Edit Group Modal (Rename / Recolor) */}
      {editingGroup && (
        <div className="iw-modal-bg" onClick={() => setEditingGroup(null)}>
          <form
            className="iw-modal"
            onClick={(e) => e.stopPropagation()}
            onSubmit={async (e) => {
              e.preventDefault();
              if (!editingGroup.name.trim()) return;
              await updateGroup(editingGroup.id, {
                name: editingGroup.name.trim(),
                color: editingGroup.color,
              });
              setEditingGroup(null);
            }}
          >
            <h3 style={{ margin: 0, fontFamily: "var(--font-display)" }}>Edit Group</h3>
            <input
              className="iw-input"
              placeholder="Group name"
              value={editingGroup.name}
              onChange={(e) => setEditingGroup({ ...editingGroup, name: e.target.value })}
            />
            <div style={{ display: "flex", gap: 8 }}>
              {COLOR_OPTIONS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setEditingGroup({ ...editingGroup, color: c })}
                  style={{
                    width: 26,
                    height: 26,
                    borderRadius: 4,
                    background: COLOR_HEX[c],
                    border: editingGroup.color === c ? "2px solid #fff" : "1px solid transparent",
                  }}
                />
              ))}
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="iw-btn" onClick={() => setEditingGroup(null)}>Cancel</button>
              <button type="submit" className="iw-btn iw-btn-amber" disabled={!editingGroup.name.trim()}>Save</button>
            </div>
          </form>
        </div>
      )}

      {/* Edit Rule Modal */}
      {editingRule && (
        <div className="iw-modal-bg" onClick={() => setEditingRule(null)}>
          <form className="iw-modal" onClick={(e) => e.stopPropagation()} onSubmit={saveEditedRule}>
            <h3 style={{ margin: 0, fontFamily: "var(--font-display)" }}>Edit Rule</h3>
            <input
              className="iw-input"
              placeholder="Label"
              value={editingRule.label}
              onChange={(e) => setEditingRule({ ...editingRule, label: e.target.value })}
            />
            <input
              className="iw-input mono"
              placeholder="Pattern"
              value={editingRule.pattern}
              onChange={(e) => setEditingRule({ ...editingRule, pattern: e.target.value })}
            />
            <select
              className="iw-select"
              value={editingRule.group_id}
              onChange={(e) => setEditingRule({ ...editingRule, group_id: e.target.value })}
            >
              {state.groups.map((g) => (
                <option key={g.id} value={g.id}>{g.name}</option>
              ))}
            </select>
            <input
              className="iw-input"
              dir="auto"
              placeholder="Custom oath (blank = use group oath)"
              value={editingRule.oath_phrase}
              onChange={(e) => setEditingRule({ ...editingRule, oath_phrase: e.target.value })}
            />
            {editingRule.kind === "domain" && (
              <label style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13 }}>
                <button
                  type="button"
                  className={`iw-toggle ${editingRule.include_subdomains ? "on" : ""}`}
                  onClick={() =>
                    setEditingRule({ ...editingRule, include_subdomains: !editingRule.include_subdomains })
                  }
                />
                <span>Include subdomains</span>
              </label>
            )}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="iw-btn" onClick={() => setEditingRule(null)}>Cancel</button>
              <button type="submit" className="iw-btn iw-btn-amber" disabled={!editingRule.pattern.trim()}>Save</button>
            </div>
          </form>
        </div>
      )}

      {/* New Group Modal */}
      {showNewGroup && (
        <div className="iw-modal-bg" onClick={() => setShowNewGroup(false)}>
          <div className="iw-modal" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ margin: 0, fontFamily: "var(--font-display)" }}>Create Block Group</h3>
            <input className="iw-input" placeholder="Group name (e.g. News, Games)" value={gName} onChange={(e) => setGName(e.target.value)} />
            <div style={{ display: "flex", gap: 8 }}>
              {COLOR_OPTIONS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setGColor(c)}
                  style={{
                    width: 26,
                    height: 26,
                    borderRadius: 4,
                    background: COLOR_HEX[c],
                    border: gColor === c ? "2px solid #fff" : "1px solid transparent",
                  }}
                />
              ))}
            </div>
            <input className="iw-input" dir="auto" placeholder="Confirmation oath phrase" value={gOath} onChange={(e) => setGOath(e.target.value)} />
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button className="iw-btn" onClick={() => setShowNewGroup(false)}>Cancel</button>
              <button className="iw-btn iw-btn-amber" onClick={createGroup}>Create</button>
            </div>
          </div>
        </div>
      )}

      {/* Running Desktop App Picker */}
      {showProcs && (
        <div className="iw-modal-bg" onClick={() => setShowProcs(false)}>
          <div className="iw-modal" style={{ maxHeight: "75vh", overflowY: "auto" }} onClick={(e) => e.stopPropagation()}>
            <h3 style={{ margin: 0, fontFamily: "var(--font-display)" }}>Select Running Desktop App</h3>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {procPicker.map((p) => (
                <button
                  key={p.pattern}
                  className="iw-rule-row"
                  style={{ width: "100%", textAlign: "left" }}
                  onClick={() => {
                    setNewRuleKind("app");
                    setNewRulePattern(p.pattern);
                    setNewRuleLabel(p.comm);
                    setShowProcs(false);
                  }}
                >
                  <span style={{ fontWeight: 500 }}>{p.comm}</span>
                  <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>{p.pattern}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

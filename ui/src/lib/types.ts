export interface Rule {
  id: string;
  group_id: string;
  kind: "domain" | "url" | "keyword" | "app";
  pattern: string;
  label: string;
  include_subdomains: boolean;
  enabled: boolean;
  oath_phrase: string | null;
}

export interface Group {
  id: string;
  name: string;
  color: string;
  color_hex: string;
  oath_phrase: string;
  max_unlock_secs: number;
  default_unlock_secs: number;
  cooldown_secs: number;
  enabled: boolean;
  strict_only: boolean;
  sort_order: number;
  rules: Rule[];
  enabled_count: number;
  total_count: number;
  is_unlocked: boolean;
  unlocked_count: number;
  is_strict: boolean;
  strict_reason: string;
  cooldown_remaining_secs: number;
  schedule_summary: string | null;
}

export interface ActiveUnlock {
  id: string;
  scope: "group" | "rule";
  target_id: string;
  group_id: string;
  label: string;
  started_at_ms: number;
  expires_at_ms: number;
  duration_secs: number;
  warned: number;
  source: string;
}

export interface Schedule {
  id: string;
  name: string;
  days_mask: number;
  start_min: number;
  end_min: number;
  group_ids: string[];
  strict: boolean;
  enabled: boolean;
}

export interface StrictLock {
  id: string;
  label: string;
  group_ids: string[];
  lock_settings: boolean;
  started_at_ms: number;
  expires_at_ms: number;
}

export interface FeedbackQuote {
  category: string;
  text: string;
  source: string;
}

export interface Settings {
  layers: {
    hosts: boolean;
    dns_flush: boolean;
    socket_kill: boolean;
    iptables: boolean;
    browser_policies: boolean;
    chrome_url_blocklist: boolean;
    process_killer: boolean;
  };
  audio: {
    keystroke_audio: boolean;
    alert_sound: boolean;
    pre_lock_warning_secs: number;
  };
  notifications: {
    enabled: boolean;
    on_lock: boolean;
    on_block_caught: boolean;
    on_unlock: boolean;
  };
  browser: {
    open_new_tab_when_last_closed: boolean;
  };
  feedback: {
    dynamic_enabled: boolean;
    banner_visible: boolean;
    recent_quotes: string[];
  };
  strict: {
    lock_settings_during_strict: boolean;
    require_oath_for_group_disable: boolean;
    require_oath_for_all: boolean;
  };
  oath: {
    enforce_speed_floor: boolean;
  };
}

export interface AppState {
  version: string;
  server_now_ms: number;
  groups: Group[];
  active_unlocks: ActiveUnlock[];
  schedules: Schedule[];
  strict_locks: StrictLock[];
  settings_locked: boolean;
  settings_locked_reason: string;
  settings: Settings;
  feedback: FeedbackQuote;
  summary: {
    current_streak_secs: number;
    longest_streak_secs: number;
    blocked_today: number;
    unlocks_today: number;
    unlocked_secs_today: number;
    last_unlock_secs: number | null;
    last_lock_drift_ms: number | null;
    layers_live: number;
    layers_total: number;
  };
  connections: {
    chrome: boolean;
    firefox: boolean;
    tray: boolean;
  };
}

export interface Challenge {
  nonce: string;
  phrase: string;
  min_typing_ms: number;
  expires_in_secs: number;
  action?: string;
  label: string;
  group_id: string;
  group_name: string;
  max_unlock_secs: number;
  default_unlock_secs: number;
  unlock_number_today: number;
  last_unlock_secs: number | null;
  next_schedule: string | null;
  server_now_ms: number;
}

export type OathRequest =
  | {
      mode: "unlock";
      scope: "group" | "rule";
      targetId: string;
      /** When triggered via toggle OFF on a rule, also let user opt into permanent disable */
      allowDisable?: boolean;
    }
  | {
      mode: "action";
      action:
        | "disable_rule"
        | "delete_rule"
        | "edit_rule"
        | "disable_group"
        | "delete_group"
        | "edit_group"
        | "disable_schedule"
        | "delete_schedule"
        | "weaken_settings";
      targetId: string;
      actionLabel: string;
      retryPath: string;
      retryMethod: "PATCH" | "PUT" | "POST" | "DELETE";
      retryBody: Record<string, unknown>;
      successMessage: string;
    };

export interface InsightsData {
  current_streak_secs: number;
  longest_streak_secs: number;
  unlocks_today: number;
  unlocks_week: number;
  unlocked_secs_today: number;
  blocked_today: number;
  blocked_window: number;
  last_unlock_secs: number | null;
  last_lock_drift_ms: number | null;
  daily_series: Array<{ date: string; unlock_secs: number; unlocks: number; blocked: number }>;
  hourly_blocked: number[];
  hourly_unlocks: number[];
  group_unlocked_secs: Record<string, number>;
}

export interface EventRow {
  id: number;
  ts_ms: number;
  kind: string;
  group_id: string | null;
  rule_id: string | null;
  label: string;
  duration_secs: number | null;
  drift_ms: number | null;
  detail: Record<string, unknown>;
}

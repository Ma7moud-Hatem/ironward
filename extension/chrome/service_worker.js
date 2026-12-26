/* Ironward Chrome MV3 Service Worker — instant tab close at T=0 */
importScripts("matcher.js");

const HOST_NAME = "com.ironward.host";
let port = null;
let rules = [];
let openNewTabWhenLastClosed = false;
let lastState = null;
let localTimers = [];

function clearLocalTimers() {
  for (const id of localTimers) clearTimeout(id);
  localTimers = [];
}

function scheduleLocalExpiryEnforcement(state) {
  clearLocalTimers();
  if (!state || !Array.isArray(state.active_unlocks)) return;
  const nowMs = Date.now();
  const offset = (state.server_now_ms || nowMs) - nowMs;

  for (const u of state.active_unlocks) {
    const delayMs = Math.max(0, u.expires_at_ms - (Date.now() + offset));
    const timer = setTimeout(() => {
      // Request fresh state and proactively sweep open tabs matching unlocked target
      if (state.groups) {
        const g = state.groups.find((gr) => gr.id === u.group_id);
        if (g) {
          const swept = [];
          for (const r of g.rules || []) {
            if (!r.enabled) continue;
            if (u.scope === "group" || r.id === u.target_id) {
              swept.push(r);
            }
          }
          if (swept.length) {
            closeMatchingTabs(swept, true);
          }
        }
      }
      requestState();
    }, delayMs + 25);
    localTimers.push(timer);
  }
}

function reportBlocked(rule, url) {
  if (!port) return;
  try {
    port.postMessage({
      type: "blocked_event",
      browser: "chrome",
      rule_id: rule.id || null,
      group_id: rule.group_id || null,
      label: rule.label || rule.pattern || url,
      url: url || "",
    });
  } catch (_) {}
}

async function closeTabImmediately(tabId, rule, url) {
  try {
    if (openNewTabWhenLastClosed) {
      const tab = await chrome.tabs.get(tabId);
      const siblings = await chrome.tabs.query({ windowId: tab.windowId });
      if (siblings.length <= 1) {
        await chrome.tabs.create({ windowId: tab.windowId, url: "chrome://newtab" });
      }
    }
    await chrome.tabs.remove(tabId);
    reportBlocked(rule, url);
  } catch (_) {}
}

async function closeMatchingTabs(activeRules, report = false) {
  if (!Array.isArray(activeRules) || activeRules.length === 0) return;
  let tabs = [];
  try {
    tabs = await chrome.tabs.query({});
  } catch (_) {
    return;
  }
  for (const tab of tabs) {
    const url = tab.pendingUrl || tab.url || "";
    const match = IronwardMatcher.findMatchingRule(activeRules, url, tab.title || "");
    if (match && typeof tab.id === "number") {
      try {
        if (openNewTabWhenLastClosed) {
          const siblings = await chrome.tabs.query({ windowId: tab.windowId });
          if (siblings.length <= 1) {
            await chrome.tabs.create({ windowId: tab.windowId, url: "chrome://newtab" });
          }
        }
        await chrome.tabs.remove(tab.id);
        if (report) reportBlocked(match, url);
      } catch (_) {}
    }
  }
}

function applyState(state) {
  lastState = state;
  rules = Array.isArray(state.effective_browser_rules) ? state.effective_browser_rules : [];
  openNewTabWhenLastClosed = Boolean(
    state.settings && state.settings.browser && state.settings.browser.open_new_tab_when_last_closed
  );
  chrome.storage.local.set({ ironward_rules: rules, ironward_open_newtab: openNewTabWhenLastClosed });
  scheduleLocalExpiryEnforcement(state);
  closeMatchingTabs(rules, false);
}

function requestState() {
  if (!port) return;
  try {
    port.postMessage({ type: "get_state" });
  } catch (_) {}
}

function sendHeartbeat() {
  if (!port) {
    connectHost();
    return;
  }
  try {
    port.postMessage({ type: "heartbeat", browser: "chrome" });
  } catch (_) {
    connectHost();
  }
}

function connectHost() {
  if (port) return;
  try {
    port = chrome.runtime.connectNative(HOST_NAME);
  } catch (_) {
    port = null;
    setTimeout(connectHost, 3000);
    return;
  }

  port.onMessage.addListener((msg) => {
    if (!msg) return;
    if (msg.type === "STATE" && msg.payload) {
      applyState(msg.payload);
    } else if (msg.data && Array.isArray(msg.data.effective_browser_rules)) {
      applyState(msg.data);
    } else if (msg.type === "LOCK_NOW" && msg.payload) {
      if (Array.isArray(msg.payload.rules)) {
        rules = msg.payload.rules;
      }
      if (typeof msg.payload.open_new_tab_when_last_closed === "boolean") {
        openNewTabWhenLastClosed = msg.payload.open_new_tab_when_last_closed;
      }
      chrome.storage.local.set({ ironward_rules: rules });
      closeMatchingTabs(rules, true);
    }
  });

  port.onDisconnect.addListener(() => {
    port = null;
    setTimeout(connectHost, 2500);
  });

  sendHeartbeat();
  requestState();
}

// Instant intercept on every navigation & tab change
chrome.webNavigation.onBeforeNavigate.addListener((details) => {
  if (details.frameId !== 0) return;
  const match = IronwardMatcher.findMatchingRule(rules, details.url, "");
  if (match) {
    closeTabImmediately(details.tabId, match, details.url);
  }
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  const url = changeInfo.url || tab.pendingUrl || tab.url || "";
  const title = changeInfo.title || tab.title || "";
  if (!url && !title) return;
  const match = IronwardMatcher.findMatchingRule(rules, url, title);
  if (match) {
    closeTabImmediately(tabId, match, url);
  }
});

chrome.tabs.onCreated.addListener((tab) => {
  const url = tab.pendingUrl || tab.url || "";
  if (!url || typeof tab.id !== "number") return;
  const match = IronwardMatcher.findMatchingRule(rules, url, tab.title || "");
  if (match) {
    closeTabImmediately(tab.id, match, url);
  }
});

chrome.tabs.onActivated.addListener(async ({ tabId }) => {
  try {
    const tab = await chrome.tabs.get(tabId);
    const url = tab.pendingUrl || tab.url || "";
    const match = IronwardMatcher.findMatchingRule(rules, url, tab.title || "");
    if (match) {
      closeTabImmediately(tabId, match, url);
    }
  } catch (_) {}
});

// Keep service worker responsive & reporting heartbeat
chrome.alarms.create("ironward_hb", { periodInMinutes: 0.25 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "ironward_hb") {
    sendHeartbeat();
  }
});

// Warm rules cache immediately on wake
chrome.storage.local.get(["ironward_rules", "ironward_open_newtab"], (res) => {
  if (Array.isArray(res.ironward_rules)) rules = res.ironward_rules;
  if (typeof res.ironward_open_newtab === "boolean") {
    openNewTabWhenLastClosed = res.ironward_open_newtab;
  }
  closeMatchingTabs(rules, false);
});

connectHost();

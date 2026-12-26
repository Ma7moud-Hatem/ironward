/* Ironward Firefox Background Script — instant tab close at T=0 */
const HOST_NAME = "com.ironward.host";
let port = null;
let rules = [];
let openNewTabWhenLastClosed = false;
let localTimers = [];

function clearLocalTimers() {
  for (const id of localTimers) clearTimeout(id);
  localTimers = [];
}

function scheduleLocalExpiry(state) {
  clearLocalTimers();
  if (!state || !Array.isArray(state.active_unlocks)) return;
  const nowMs = Date.now();
  const offset = (state.server_now_ms || nowMs) - nowMs;

  for (const u of state.active_unlocks) {
    const delayMs = Math.max(0, u.expires_at_ms - (Date.now() + offset));
    localTimers.push(
      setTimeout(() => {
        if (state.groups) {
          const g = state.groups.find((gr) => gr.id === u.group_id);
          if (g) {
            const swept = (g.rules || []).filter(
              (r) => r.enabled && (u.scope === "group" || r.id === u.target_id)
            );
            if (swept.length) closeMatchingTabs(swept, true);
          }
        }
        requestState();
      }, delayMs + 25)
    );
  }
}

function reportBlocked(rule, url) {
  if (!port) return;
  try {
    port.postMessage({
      type: "blocked_event",
      browser: "firefox",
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
      const tab = await browser.tabs.get(tabId);
      const siblings = await browser.tabs.query({ windowId: tab.windowId });
      if (siblings.length <= 1) {
        await browser.tabs.create({ windowId: tab.windowId });
      }
    }
    await browser.tabs.remove(tabId);
    reportBlocked(rule, url);
  } catch (_) {}
}

async function closeMatchingTabs(activeRules, report = false) {
  if (!Array.isArray(activeRules) || !activeRules.length) return;
  let tabs = [];
  try {
    tabs = await browser.tabs.query({});
  } catch (_) {
    return;
  }
  for (const tab of tabs) {
    const url = tab.url || "";
    const match = IronwardMatcher.findMatchingRule(activeRules, url, tab.title || "");
    if (match && typeof tab.id === "number") {
      try {
        await browser.tabs.remove(tab.id);
        if (report) reportBlocked(match, url);
      } catch (_) {}
    }
  }
}

function applyState(state) {
  rules = Array.isArray(state.effective_browser_rules) ? state.effective_browser_rules : [];
  openNewTabWhenLastClosed = Boolean(
    state.settings && state.settings.browser && state.settings.browser.open_new_tab_when_last_closed
  );
  browser.storage.local.set({ ironward_rules: rules });
  scheduleLocalExpiry(state);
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
    port.postMessage({ type: "heartbeat", browser: "firefox" });
  } catch (_) {
    connectHost();
  }
}

function connectHost() {
  if (port) return;
  try {
    port = browser.runtime.connectNative(HOST_NAME);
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
      if (Array.isArray(msg.payload.rules)) rules = msg.payload.rules;
      browser.storage.local.set({ ironward_rules: rules });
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

browser.webNavigation.onBeforeNavigate.addListener((details) => {
  if (details.frameId !== 0) return;
  const match = IronwardMatcher.findMatchingRule(rules, details.url, "");
  if (match) closeTabImmediately(details.tabId, match, details.url);
});

browser.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  const url = changeInfo.url || tab.url || "";
  const title = changeInfo.title || tab.title || "";
  const match = IronwardMatcher.findMatchingRule(rules, url, title);
  if (match) closeTabImmediately(tabId, match, url);
});

browser.tabs.onCreated.addListener((tab) => {
  const url = tab.url || "";
  if (!url || typeof tab.id !== "number") return;
  const match = IronwardMatcher.findMatchingRule(rules, url, tab.title || "");
  if (match) closeTabImmediately(tab.id, match, url);
});

setInterval(sendHeartbeat, 15000);

browser.storage.local.get("ironward_rules").then((res) => {
  if (Array.isArray(res.ironward_rules)) {
    rules = res.ironward_rules;
    closeMatchingTabs(rules, false);
  }
});

connectHost();

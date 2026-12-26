/* Shared URL, domain, and keyword matcher mirroring daemon/matcher.py */
(function (root) {
  const IGNORED_SCHEMES = [
    "chrome://",
    "chrome-extension://",
    "about:",
    "moz-extension://",
    "edge://",
    "file://",
  ];
  const IRONWARD_LOCAL_HOSTS = ["127.0.0.1:47821", "localhost:47821"];

  function normalizeDomain(raw) {
    let value = (raw || "").trim().toLowerCase();
    if (value.includes("://")) {
      try {
        value = new URL(value).hostname || "";
      } catch (_) {
        return "";
      }
    } else {
      value = value.split("/")[0].split("?")[0].split("#")[0];
      if (value.includes(":") && !value.startsWith("[")) {
        value = value.split(":")[0];
      }
    }
    return value.replace(/^\.+|\.+$/g, "");
  }

  function normalizeUrlPattern(raw) {
    let value = (raw || "").trim().toLowerCase();
    if (value.includes("://")) {
      try {
        const u = new URL(value);
        const host = (u.hostname || "").replace(/^\.+|\.+$/g, "");
        value = host + (u.pathname || "") + (u.search || "");
      } catch (_) {
        return "";
      }
    }
    if (value.startsWith("www.")) {
      value = value.slice(4);
    }
    return value.replace(/\/+$/, "");
  }

  function isSafeInternalUrl(url) {
    if (!url) return true;
    const low = url.trim().toLowerCase();
    if (IGNORED_SCHEMES.some((s) => low.startsWith(s))) return true;
    try {
      const parsed = new URL(low);
      if (IRONWARD_LOCAL_HOSTS.includes((parsed.host || "").toLowerCase())) {
        return true;
      }
    } catch (_) {
      return false;
    }
    return false;
  }

  function matchDomain(hostname, pattern, includeSubdomains = true) {
    const host = (hostname || "").trim().toLowerCase().replace(/^\.+|\.+$/g, "");
    const pat = normalizeDomain(pattern);
    if (!host || !pat) return false;
    if (host === pat) return true;
    if (includeSubdomains && host.endsWith("." + pat)) return true;
    return false;
  }

  function matchUrlPattern(url, pattern) {
    const pat = normalizeUrlPattern(pattern);
    if (!pat) return false;
    let parsed;
    try {
      parsed = new URL((url || "").trim().toLowerCase());
    } catch (_) {
      return false;
    }
    let host = (parsed.hostname || "").replace(/^\.+|\.+$/g, "");
    if (host.startsWith("www.")) host = host.slice(4);
    const fullPath = (parsed.pathname || "") + (parsed.search || "");
    const target = (host + fullPath).replace(/\/+$/, "");
    if (target === pat) return true;
    const slashIdx = pat.indexOf("/");
    if (slashIdx !== -1) {
      const patHost = pat.slice(0, slashIdx);
      const patPath = pat.slice(slashIdx);
      const hostOk = host === patHost || host.endsWith("." + patHost);
      const pathOk =
        fullPath === patPath ||
        fullPath.startsWith(patPath + "/") ||
        fullPath.startsWith(patPath + "?");
      return hostOk && pathOk;
    }
    return host === pat || host.endsWith("." + pat);
  }

  function matchKeyword(url, title, keyword) {
    const kw = (keyword || "").trim().toLowerCase();
    if (!kw) return false;
    return ((url || "") + " " + (title || "")).toLowerCase().includes(kw);
  }

  function findMatchingRule(rules, url, title) {
    if (!Array.isArray(rules) || isSafeInternalUrl(url)) return null;
    let hostname = "";
    try {
      hostname = (new URL(url.trim()).hostname || "").toLowerCase();
    } catch (_) {
      return null;
    }
    if (!hostname) return null;

    for (const rule of rules) {
      if (rule.enabled === false) continue;
      if (rule.kind === "domain") {
        if (matchDomain(hostname, rule.pattern, rule.include_subdomains !== false)) {
          return rule;
        }
      } else if (rule.kind === "url") {
        if (matchUrlPattern(url, rule.pattern)) {
          return rule;
        }
      } else if (rule.kind === "keyword") {
        if (matchKeyword(url, title || "", rule.pattern)) {
          return rule;
        }
      }
    }
    return null;
  }

  const api = {
    normalizeDomain,
    normalizeUrlPattern,
    isSafeInternalUrl,
    matchDomain,
    matchUrlPattern,
    matchKeyword,
    findMatchingRule,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.IronwardMatcher = api;
  }
})(typeof self !== "undefined" ? self : this);

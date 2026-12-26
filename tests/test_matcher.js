const assert = require("assert");
const m = require("../extension/shared/matcher.js");

assert.strictEqual(m.matchDomain("m.facebook.com", "facebook.com", true), true);
assert.strictEqual(m.matchDomain("web.whatsapp.com", "web.whatsapp.com", true), true);
assert.strictEqual(m.matchDomain("fakefacebook.com", "facebook.com", true), false);
assert.strictEqual(m.matchUrlPattern("https://www.youtube.com/shorts/xyz", "youtube.com/shorts"), true);
assert.strictEqual(m.matchUrlPattern("https://www.youtube.com/watch?v=123", "youtube.com/shorts"), false);
assert.strictEqual(m.isSafeInternalUrl("http://127.0.0.1:47821/"), true);
assert.strictEqual(m.isSafeInternalUrl("chrome://extensions"), true);

const rules = [
  { id: "fb", kind: "domain", pattern: "facebook.com", enabled: true, include_subdomains: true },
  { id: "sh", kind: "url", pattern: "youtube.com/shorts", enabled: true },
  { id: "kw", kind: "keyword", pattern: "reels", enabled: true },
  { id: "wa", kind: "domain", pattern: "web.whatsapp.com", enabled: false, include_subdomains: true },
];

assert.strictEqual(m.findMatchingRule(rules, "https://www.facebook.com/home", "").id, "fb");
assert.strictEqual(m.findMatchingRule(rules, "https://youtube.com/shorts/999", "").id, "sh");
assert.strictEqual(m.findMatchingRule(rules, "https://example.com/", "Trending Reels").id, "kw");
assert.strictEqual(m.findMatchingRule(rules, "https://web.whatsapp.com/", ""), null);
assert.strictEqual(m.findMatchingRule(rules, "http://127.0.0.1:47821/", "Ironward"), null);

console.log("JS matcher tests PASSED (13 assertions).");

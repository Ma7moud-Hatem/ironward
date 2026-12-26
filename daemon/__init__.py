"""Ironward — exact-to-the-second Linux website and desktop app blocker."""

VERSION = "1.0.0"

DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 47821
DEFAULT_SOCKET_PATH = "/run/ironward/daemon.sock"
DEFAULT_TOKEN_PATH = "/run/ironward/ui.token"
DEFAULT_DB_PATH = "/var/lib/ironward/ironward.db"
DEFAULT_UI_DIR = "/opt/ironward/ui/dist"
DEFAULT_HOSTS_PATH = "/etc/hosts"

HOSTS_BEGIN = "# BEGIN IRONWARD MANAGED BLOCK"
HOSTS_END = "# END IRONWARD MANAGED BLOCK"

CHROME_POLICY_PATH = "/etc/opt/chrome/policies/managed/ironward.json"
FIREFOX_POLICY_PATH = "/etc/firefox/policies/policies.json"
CHROME_NM_PATH = "/etc/opt/chrome/native-messaging-hosts/com.ironward.host.json"
FIREFOX_NM_PATH = "/usr/lib/mozilla/native-messaging-hosts/com.ironward.host.json"

GROUP_COLORS = {
    "cobalt": "#3B82F6",
    "copper": "#D97706",
    "teal": "#14B8A6",
    "rose": "#C04A7A",
    "ochre": "#CA9A04",
    "slate": "#6376D6",
}

DOMAIN_SUBDOMAIN_EXPANSIONS = {
    "facebook.com": [
        "www",
        "m",
        "web",
        "l",
        "lm",
        "mbasic",
        "touch",
        "business",
        "free",
    ],
    "tiktok.com": ["www", "m", "vm", "vt", "v16-webapp"],
    "youtube.com": ["www", "m", "music", "tv", "gaming"],
    "instagram.com": ["www", "m", "i"],
    "x.com": ["www", "mobile", "api"],
    "twitter.com": ["www", "mobile", "api"],
    "reddit.com": ["www", "old", "new", "m", "np", "sh"],
    "whatsapp.com": ["www", "web", "chat", "api"],
}

DOMAIN_ALIASES = {
    "facebook.com": ["fb.com", "www.fb.com", "fb.watch", "www.fb.watch"],
    "youtube.com": ["youtu.be", "www.youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com"],
    "x.com": ["twitter.com", "www.twitter.com", "mobile.twitter.com", "t.co"],
}

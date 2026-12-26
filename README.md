<p align="center">
  <img src="assets/ironward-banner.svg" alt="Ironward" width="100%" />
</p>

## The Problem

I started blocking distracting websites on Ubuntu with shell scripts that toggled `/etc/hosts` and spawned `(sleep $secs; sudo block-site) &` to re-lock after a short break. In practice, that broke constantly:

- **Drifting or dead timers:** `sudo` credentials expired inside the background subshell, terminal exits killed the job, and laptop suspend/resume stalled `sleep` — turning a 1-minute check into 30–60+ minutes.
- **Incomplete blocking:** Missing IPv6 (`::1`) entries and `youtube.com` left open paths; desktop apps had no guard at all.
- **Browsers ignoring `/etc/hosts`:** Chrome's internal DNS client, DNS-over-HTTPS (DoH), cached DNS answers, and persistent HTTP/2 & HTTP/3 (QUIC) sockets kept open tabs alive long after re-blocking.
- **Zero deliberate friction:** Confirmation phrases could be pasted, rules could be disabled silently, and there was no immediate tab termination when a timer hit `00:00`.

**Ironward** solves each failure mode at the OS, browser-policy, and extension layers while staying at **`~15.6 MB` RSS** with no Electron or Node runtime in the background.

---

## Architecture

```mermaid
flowchart TB
    subgraph User["User Space (GNOME / X11)"]
        UI["Static React UI (63 KB gzipped)<br/>Launched via Chrome --app"]
        Tray["GTK3 AppIndicator3 Tray<br/>Live countdown & Panic Lock"]
        Ext["Chrome MV3 & Firefox Extensions<br/>T=0 tab close + URL/keyword rules"]
        NM["Native Messaging Relay"]
        CLI["CLI (ironward)"]
    end

    subgraph Daemon["Root Systemd Service (~15.6 MB RSS)"]
        D["Python 3.8 asyncio Daemon<br/>HTTP/WS 127.0.0.1:47821 · Unix /run/ironward/daemon.sock"]
        DB[("SQLite WAL<br/>/var/lib/ironward/ironward.db")]
    end

    subgraph Enforce["Enforcement Layers"]
        Hosts["Atomic /etc/hosts Fence<br/>IPv4 0.0.0.0 + IPv6 ::1 + subdomains"]
        DNS["systemd-resolve --flush-caches"]
        Sock["ss -K SOCK_DESTROY (TCP + UDP)<br/>+ optional iptables IRONWARD_OUT"]
        Pol["Managed Browser Policies<br/>DoH off · BuiltInDnsClient off"]
        Proc["/proc Process Guard<br/>SIGTERM → SIGKILL"]
    end

    UI <-->|Token + Origin + WS| D
    Tray <-->|Unix socket| D
    CLI <-->|Unix socket| D
    Ext <-->|stdio| NM <-->|Unix socket| D
    D <--> DB
    D --> Hosts
    D --> DNS
    D --> Sock
    D --> Pol
    D --> Proc
```

---

## Key Engineering Choices

- **Exact Deadline Reconciliation (`daemon/scheduler.py`):** Unlock expirations are stored as UTC epoch milliseconds in SQLite WAL and driven by an `asyncio` wait loop capped at `1.0s`. Reboots, crashes, and laptop suspend/resume re-lock immediately on wake. Every automatic lock records `drift_ms = actual_lock_ms - expires_at_ms`.
- **Instant Network Teardown (`daemon/enforcement.py`):** While a domain is temporarily open, its live IPv4/IPv6 addresses are cached. At `T=0`, the daemon atomically rewrites only its fenced `# BEGIN IRONWARD` block via `mkstemp` + `fsync` + `os.replace`, flushes `systemd-resolved`, and fires `ss -K dst <ip>` across TCP and UDP to kill active HTTP/2 and QUIC sockets. Optional `iptables` / `ip6tables` reject chain is built in.
- **Browser Policy Hardening (`daemon/policies.py`):** Writes isolated managed policies for Chrome (`DnsOverHttpsMode: "off"`, `BuiltInDnsClientEnabled: false`, `QuicAllowed: false`) and Firefox (`DNSOverHTTPS: {Enabled: false, Locked: true}`) so browsers cannot bypass `/etc/hosts`.
- **T=0 Tab Closure & Sub-Path Matching (`extension/`):** Chrome MV3 and Firefox extensions share one matcher (`matcher.js` mirroring `daemon/matcher.py`) enforcing domain wildcards, URL paths (e.g., `youtube.com/shorts`), and title/URL keywords. On `LOCK_NOW` or local synchronized expiry timers, matching tabs close immediately via `tabs.remove()`.
- **Universal Server-Side Oath Gate (`daemon/oath.py`):** Unlocking, disabling/deleting rules or groups, editing oaths, disabling schedules, or weakening protection layers all require a **single-use server-issued nonce**, Unicode NFC exact match (Arabic & English supported), and a monotonic typing-speed floor (`max(1500ms, len * 55ms)`). The UI additionally blocks `paste`, `drop`, `contextmenu`, `Ctrl+V`/`Shift+Insert`, and >2-character insertion jumps. Enabling blocks, re-locking, Panic Lock, and Strict Lock require zero friction.
- **Strict Lock Mode:** Prevents unlocking, rule edits, schedule weakening, and settings changes inside the daemon itself until the deadline expires.
- **Monophonic Web Audio Synthesizer (`ui/src/lib/sound.ts`):** Every valid keystroke plays a short mechanical detent whose pitch ascends with oath progress; prior voices are choked over ~6ms so fast typing never overlaps or clips. Invalid keys and blocked pastes play a muted low thud; completion triggers a bolt-release fifth.
- **Security Model:** Loopback server enforces strict `Host` and `Origin` checks, `HttpOnly; SameSite=Strict` token cookie (`0600` token file), `0660` Unix socket for trusted local clients (CLI, tray, native host), and root-owned runtime files in `/opt/ironward`.
- **Minimal Footprint:** Pure Python 3.8 stdlib (including a compact RFC 6455 WebSocket + HTTP/1.1 server) and a static offline-font Vite/React/TypeScript bundle (`212 KB` raw / `63 KB` gzipped JS).

---

## Footprint

| Component | Runtime Footprint |
|---|---|
| `ironward.service` (daemon + HTTP/WS + SQLite + scheduler) | **~15–20 MB RSS** |
| Static UI bundle (`ui/dist`) | **~63 KB gzipped** JS · **0 MB** idle server |
| GTK3 `AppIndicator3` tray | On-demand lightweight process |
| Background Node / Electron | **None** |

---

## Quick Start (Ubuntu 20.04+)

```bash
git clone https://github.com/Ma7moud-Hatem/ironward.git
cd ironward
cd ui && npm install && npm run build && cd ..
sudo ./scripts/install.sh
```

> `install.sh` backs up `/etc/hosts` and existing browser policies before writing anything, and **never modifies existing scripts** in `/usr/local/bin/`.

### One-Time Browser Extension Link

1. **Chrome:** Open `chrome://extensions` → enable **Developer mode** → **Load unpacked** → `~/.local/share/ironward/chrome-extension` → enable **Allow in Incognito**, copy the Extension ID, then run:
   ```bash
   sudo sed -i 's/IRONWARD_CHROME_EXT_ID/<YOUR_ID>/' /etc/opt/chrome/native-messaging-hosts/com.ironward.host.json
   ```
   Click **Reload** on the extension. *(Re-running `install.sh` preserves an already configured ID.)*
2. **Firefox:** Open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** → `/opt/ironward/extension/firefox/manifest.json`.

---

## CLI

```bash
ironward ui                    # Open or focus dashboard window (Chrome --app)
ironward status                # Guard state, live countdowns, layers summary
ironward diag                  # 6-layer integrity check + live DNS resolution probe
ironward unlock youtube.com 1m # Terminal oath-gated timed unlock (supports 30s, 01:30, 5m)
ironward lock social           # Immediately re-lock a group
ironward panic                 # Seal all groups, clear unlocks, kill open sockets
```

---

## Tests

```bash
python3 -m py_compile daemon/*.py cli/ironward native-host/ironward_native_host.py tray/ironward_tray.py
python3 -m unittest discover -s tests -v
node tests/test_matcher.js
cd ui && npm run build
```

## Uninstall

```bash
sudo ./scripts/uninstall.sh
```

Removes the systemd unit, fenced `/etc/hosts` block, `IRONWARD_OUT` iptables chain, managed browser policies, native messaging manifests, and `/opt/ironward`.

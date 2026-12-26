"""OS enforcement engine: atomic /etc/hosts, DNS flush, ss -K, iptables, process killer."""

import ipaddress
import os
import signal
import socket
import subprocess
import tempfile
import time
from typing import Dict, List, Optional, Set, Tuple

from . import (
    DEFAULT_HOSTS_PATH,
    DOMAIN_ALIASES,
    DOMAIN_SUBDOMAIN_EXPANSIONS,
    HOSTS_BEGIN,
    HOSTS_END,
)
from .matcher import match_process, normalize_domain


IPTABLES_CHAIN = "IRONWARD_OUT"


def expand_domains(domains: List[str], include_subdomains_map: Optional[Dict[str, bool]] = None) -> List[str]:
    """Expand apex domains to common subdomains + well-known aliases (deterministic, deduped)."""
    out: Set[str] = set()
    sub_map = include_subdomains_map or {}
    for raw in domains:
        d = normalize_domain(raw)
        if not d:
            continue
        out.add(d)
        include_sub = sub_map.get(d, True)
        if not include_sub:
            continue
        if not d.startswith("www."):
            parts = d.split(".")
            if len(parts) == 2:
                out.add("www." + d)
        for sub in DOMAIN_SUBDOMAIN_EXPANSIONS.get(d, []):
            out.add(f"{sub}.{d}")
        for alias in DOMAIN_ALIASES.get(d, []):
            out.add(alias)
    return sorted(out)


def render_hosts_content(existing: str, blocked_domains: List[str]) -> str:
    """Replace only the Ironward fenced block in /etc/hosts content, preserving everything else."""
    lines = existing.splitlines()
    preserved: List[str] = []
    in_block = False
    for line in lines:
        stripped = line.strip()
        if stripped == HOSTS_BEGIN:
            in_block = True
            continue
        if stripped == HOSTS_END:
            in_block = False
            continue
        if not in_block:
            preserved.append(line)

    # Trim trailing blank lines cleanly before appending managed block
    while preserved and preserved[-1].strip() == "":
        preserved.pop()

    if not blocked_domains:
        return "\n".join(preserved) + "\n"

    block: List[str] = [HOSTS_BEGIN]
    for domain in blocked_domains:
        block.append(f"0.0.0.0 {domain}")
        block.append(f"::1 {domain}")
    block.append(HOSTS_END)

    return "\n".join(preserved) + "\n\n" + "\n".join(block) + "\n"


def write_hosts_atomic(blocked_domains: List[str], hosts_path: str = DEFAULT_HOSTS_PATH) -> bool:
    """Atomically rewrite the fenced Ironward block in hosts_path while preserving mode 0644."""
    existing = ""
    mode = 0o644
    if os.path.exists(hosts_path):
        st = os.stat(hosts_path)
        mode = st.st_mode & 0o777
        with open(hosts_path, "r", encoding="utf-8", errors="replace") as f:
            existing = f.read()

    new_content = render_hosts_content(existing, blocked_domains)
    if new_content == existing:
        return False

    parent = os.path.dirname(hosts_path) or "/etc"
    fd, tmp_path = tempfile.mkstemp(prefix=".ironward-hosts-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(new_content)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, hosts_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return True


def read_hosts_block(hosts_path: str = DEFAULT_HOSTS_PATH) -> List[str]:
    """Return list of domains currently inside the managed Ironward block."""
    if not os.path.exists(hosts_path):
        return []
    domains: Set[str] = set()
    in_block = False
    try:
        with open(hosts_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if s == HOSTS_BEGIN:
                    in_block = True
                    continue
                if s == HOSTS_END:
                    in_block = False
                    continue
                if in_block and s and not s.startswith("#"):
                    parts = s.split()
                    if len(parts) >= 2:
                        domains.add(parts[1].lower())
    except OSError:
        return []
    return sorted(domains)


def flush_dns_cache() -> Tuple[bool, str]:
    """Flush systemd-resolved cache on Ubuntu 20.04+."""
    for cmd in (["systemd-resolve", "--flush-caches"], ["resolvectl", "flush-caches"]):
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=3)
            if proc.returncode == 0:
                return True, " ".join(cmd)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return False, "No DNS flush command succeeded."


def resolve_domain_ips(domains: List[str]) -> Dict[str, List[Tuple[str, int]]]:
    """Resolve real IPv4/IPv6 addresses for domains (skips loopback/unspecified)."""
    results: Dict[str, List[Tuple[str, int]]] = {}
    for domain in domains:
        found: Set[Tuple[str, int]] = set()
        try:
            infos = socket.getaddrinfo(domain, None, type=socket.SOCK_STREAM)
        except socket.gaierror:
            continue
        except Exception:
            continue
        for family, _socktype, _proto, _canon, sockaddr in infos:
            ip_str = sockaddr[0]
            try:
                ip_obj = ipaddress.ip_address(ip_str)
                if ip_obj.is_loopback or ip_obj.is_unspecified:
                    continue
                fam = 6 if ip_obj.version == 6 else 4
                found.add((str(ip_obj), fam))
            except ValueError:
                continue
        if found:
            results[domain] = sorted(found)
    return results


def kill_sockets_for_ips(ips: List[Tuple[str, int]]) -> int:
    """Destroy active TCP and UDP sockets to target IPs using iproute2 ss -K (requires root)."""
    killed_attempts = 0
    seen: Set[str] = set()
    for ip_str, family in ips:
        if ip_str in seen:
            continue
        seen.add(ip_str)
        dst = f"[{ip_str}]" if family == 6 else ip_str
        for flag in ("-t", "-u"):
            try:
                subprocess.run(
                    ["ss", "-K", flag, "dst", dst],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                )
                killed_attempts += 1
            except (FileNotFoundError, subprocess.TimeoutExpired):
                return killed_attempts
    return killed_attempts


def _run_ipt(tool: str, args: List[str]) -> bool:
    try:
        proc = subprocess.run([tool] + args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        return proc.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def sync_iptables_rules(ips: List[Tuple[str, int]], enabled: bool) -> bool:
    """Maintain an isolated IRONWARD_OUT reject chain for blocked resolved IPs."""
    ok = True
    for tool, fam, reject_type in (
        ("iptables", 4, "tcp-reset"),
        ("ip6tables", 6, "tcp-reset"),
    ):
        _run_ipt(tool, ["-N", IPTABLES_CHAIN])
        # Always flush our isolated chain
        _run_ipt(tool, ["-F", IPTABLES_CHAIN])
        if not enabled:
            while _run_ipt(tool, ["-D", "OUTPUT", "-j", IPTABLES_CHAIN]):
                pass
            continue

        # Ensure single jump rule from OUTPUT
        if not _run_ipt(tool, ["-C", "OUTPUT", "-j", IPTABLES_CHAIN]):
            _run_ipt(tool, ["-I", "OUTPUT", "1", "-j", IPTABLES_CHAIN])

        fam_ips = sorted({ip for ip, f in ips if f == fam})
        for ip_str in fam_ips:
            if not _run_ipt(tool, ["-A", IPTABLES_CHAIN, "-d", ip_str, "-p", "tcp", "-j", "REJECT", "--reject-with", reject_type]):
                ok = False
            if not _run_ipt(tool, ["-A", IPTABLES_CHAIN, "-d", ip_str, "-p", "udp", "-j", "REJECT"]):
                ok = False
    return ok


def teardown_iptables() -> None:
    for tool in ("iptables", "ip6tables"):
        while _run_ipt(tool, ["-D", "OUTPUT", "-j", IPTABLES_CHAIN]):
            pass
        _run_ipt(tool, ["-F", IPTABLES_CHAIN])
        _run_ipt(tool, ["-X", IPTABLES_CHAIN])


def _read_proc_info(pid: int) -> Optional[Tuple[int, str, str, str]]:
    """Return (uid, comm, cmdline, exe_name) for a PID, or None if vanished."""
    base = f"/proc/{pid}"
    try:
        uid = os.stat(base).st_uid
        with open(f"{base}/comm", "r", encoding="utf-8", errors="ignore") as f:
            comm = f.read().strip()
        with open(f"{base}/cmdline", "rb") as f:
            raw_cmd = f.read().replace(b"\x00", b" ").decode("utf-8", errors="ignore").strip()
        exe_name = ""
        try:
            exe_name = os.path.basename(os.readlink(f"{base}/exe"))
        except OSError:
            pass
        return uid, comm, raw_cmd, exe_name
    except OSError:
        return None


def kill_matching_processes(app_patterns: List[str], immediate_sigkill: bool = False) -> List[Dict]:
    """Terminate user processes matching blocked desktop app patterns."""
    if not app_patterns:
        return []
    my_pid = os.getpid()
    killed: List[Dict] = []
    matched_pids: List[Tuple[int, str, str]] = []

    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid <= 1 or pid == my_pid:
            continue
        info = _read_proc_info(pid)
        if not info:
            continue
        uid, comm, cmdline, exe_name = info
        if uid == 0:
            # Never touch root system daemons
            continue
        for pat in app_patterns:
            if match_process(comm, cmdline, exe_name, pat):
                matched_pids.append((pid, pat, comm or exe_name))
                break

    for pid, pat, comm in matched_pids:
        sig = signal.SIGKILL if immediate_sigkill else signal.SIGTERM
        try:
            os.kill(pid, sig)
            killed.append({"pid": pid, "pattern": pat, "comm": comm, "signal": sig.name})
        except OSError:
            continue

    if not immediate_sigkill and matched_pids:
        time.sleep(0.35)
        for pid, _pat, _comm in matched_pids:
            try:
                os.kill(pid, 0)
                os.kill(pid, signal.SIGKILL)
            except OSError:
                continue

    return killed


def list_user_processes() -> List[Dict[str, str]]:
    """Return deduplicated list of running non-root user apps for the UI picker."""
    skip = {
        "systemd", "dbus-daemon", "pulseaudio", "pipewire", "pipewire-media-session",
        "gnome-shell", "gnome-session-binary", "gdm-x-session", "xorg", "ibus-daemon",
        "bash", "sh", "zsh", "python3", "ironward", "ironward_tray.py",
    }
    seen: Dict[str, Dict[str, str]] = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        info = _read_proc_info(int(entry))
        if not info:
            continue
        uid, comm, cmdline, exe_name = info
        if uid < 1000:
            continue
        key = (exe_name or comm).strip().lower()
        if not key or key in skip or key.startswith("gvfs") or key.startswith("xdg-") or key.startswith("gsd-"):
            continue
        if "ironward" in (cmdline or "").lower():
            continue
        if key not in seen:
            seen[key] = {"pattern": key, "comm": comm, "exe": exe_name or comm}
    return sorted(seen.values(), key=lambda x: x["pattern"])

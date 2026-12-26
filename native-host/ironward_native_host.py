#!/usr/bin/env python3
"""Native Messaging stdio <-> /run/ironward/daemon.sock bidirectional relay."""

import json
import os
import socket
import struct
import sys
import threading
from typing import Any, Dict


SOCKET_PATH = os.environ.get("IRONWARD_SOCKET", "/run/ironward/daemon.sock")
stdout_lock = threading.Lock()


def send_native_msg(obj: Dict[str, Any]) -> None:
    data = json.dumps(obj).encode("utf-8")
    with stdout_lock:
        sys.stdout.buffer.write(struct.pack("<I", len(data)))
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


def read_native_msg() -> Dict[str, Any]:
    raw_len = sys.stdin.buffer.read(4)
    if len(raw_len) < 4:
        return {}
    msg_len = struct.unpack("<I", raw_len)[0]
    if msg_len == 0 or msg_len > 2 * 1024 * 1024:
        return {}
    raw = sys.stdin.buffer.read(msg_len)
    if len(raw) < msg_len:
        return {}
    return json.loads(raw.decode("utf-8"))


def detect_browser() -> str:
    argv_str = " ".join(sys.argv).lower()
    if "firefox" in argv_str or "ironward@local" in argv_str:
        return "firefox"
    return "chrome"


def main() -> None:
    browser = detect_browser()
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(SOCKET_PATH)
    except OSError as exc:
        send_native_msg({"type": "ERROR", "error": f"Daemon unreachable: {exc}"})
        return

    sock_lock = threading.Lock()

    def ipc_send(payload: Dict[str, Any]) -> None:
        line = (json.dumps(payload) + "\n").encode("utf-8")
        with sock_lock:
            sock.sendall(line)

    # Subscribe to live pushes (STATE, LOCK_NOW, etc.)
    ipc_send({"action": "subscribe", "client": browser})

    stop = threading.Event()

    def pump_daemon_to_browser() -> None:
        buf = b""
        try:
            while not stop.is_set():
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line.decode("utf-8"))
                        send_native_msg(msg)
                    except Exception:
                        pass
        finally:
            stop.set()

    t = threading.Thread(target=pump_daemon_to_browser, daemon=True)
    t.start()

    try:
        while not stop.is_set():
            incoming = read_native_msg()
            if not incoming:
                break
            kind = incoming.get("type")
            if kind == "heartbeat":
                ipc_send({
                    "method": "POST",
                    "path": "/api/heartbeat",
                    "body": {"client": incoming.get("browser") or browser},
                    "req_id": incoming.get("req_id"),
                })
            elif kind == "blocked_event":
                ipc_send({
                    "method": "POST",
                    "path": "/api/event/blocked",
                    "body": {
                        "rule_id": incoming.get("rule_id"),
                        "group_id": incoming.get("group_id"),
                        "label": incoming.get("label"),
                        "url": incoming.get("url"),
                        "browser": incoming.get("browser") or browser,
                    },
                })
            elif kind == "get_state":
                ipc_send({"method": "GET", "path": "/api/state", "req_id": incoming.get("req_id")})
    except (KeyboardInterrupt, BrokenPipeError, OSError):
        pass
    finally:
        stop.set()
        try:
            sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    main()

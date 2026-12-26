"""Minimal, rock-solid asyncio HTTP/1.1 + RFC 6455 WebSocket server (Python 3.8 stdlib)."""

import asyncio
import base64
import hashlib
import struct
from typing import Dict, List, Optional, Tuple


WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_HEADER_BYTES = 32768
MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB cap for config import


def make_ws_accept(client_key: str) -> str:
    raw = (client_key.strip() + WS_MAGIC).encode("ascii")
    return base64.b64encode(hashlib.sha1(raw).digest()).decode("ascii")


def encode_ws_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    """Encode an unmasked server->client WebSocket frame."""
    header = bytearray()
    header.append(0x80 | (opcode & 0x0F))
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


async def read_ws_frame(reader: asyncio.StreamReader) -> Optional[Tuple[int, bytes]]:
    """Read one client->server WebSocket frame. Returns (opcode, payload) or None on EOF."""
    try:
        head = await reader.readexactly(2)
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        return None
    b1, b2 = head[0], head[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    try:
        if length == 126:
            length = struct.unpack("!H", await reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await reader.readexactly(8))[0]
        if length > MAX_BODY_BYTES:
            return None
        mask_key = await reader.readexactly(4) if masked else b""
        data = await reader.readexactly(length) if length else b""
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        return None

    if masked and data:
        unmasked = bytearray(length)
        for i in range(length):
            unmasked[i] = data[i] ^ mask_key[i & 3]
        data = bytes(unmasked)
    return opcode, data


async def read_http_request(
    reader: asyncio.StreamReader,
) -> Optional[Tuple[str, str, Dict[str, str], bytes]]:
    """Parse one HTTP/1.1 request from reader. Returns (method, target, headers_lower, body)."""
    try:
        raw_headers = await reader.readuntil(b"\r\n\r\n")
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, OSError):
        return None
    if len(raw_headers) > MAX_HEADER_BYTES:
        return None

    text = raw_headers[:-4].decode("iso-8859-1", errors="replace")
    lines = text.split("\r\n")
    if not lines:
        return None
    parts = lines[0].split(" ")
    if len(parts) < 2:
        return None
    method, target = parts[0].upper(), parts[1]

    headers: Dict[str, str] = {}
    for line in lines[1:]:
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        headers[k.strip().lower()] = v.strip()

    content_length = 0
    if "content-length" in headers:
        try:
            content_length = int(headers["content-length"])
        except ValueError:
            return None
        if content_length < 0 or content_length > MAX_BODY_BYTES:
            return None

    body = b""
    if content_length > 0:
        try:
            body = await reader.readexactly(content_length)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            return None

    return method, target, headers, body


def parse_cookies(header_val: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not header_val:
        return out
    for part in header_val.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def format_http_response(
    status: int,
    reason: str,
    body: bytes,
    content_type: str = "application/json; charset=utf-8",
    extra_headers: Optional[List[Tuple[str, str]]] = None,
) -> bytes:
    headers = [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("Connection", "close"),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    head = f"HTTP/1.1 {status} {reason}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers) + "\r\n"
    return head.encode("iso-8859-1") + body

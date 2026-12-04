"""Per-launch authority for read-only access from the local Windows account."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import tempfile
import time
from urllib.parse import parse_qs

# Only these GET routes may use the agent capability. The desktop credential
# and WebSocket handshake continue to use their original authentication.
ROUTES = {
    "status": "/api/v1/agent/status",
    "sources": "/api/v1/venues/status",
    "catalog": "/api/v1/catalog",
    "live-flow": "/api/v1/live-flow",
    "option-chain": "/api/v1/chain",
    "volatility-index": "/api/v1/volatility-index",
}
HEADER = "X-OptionMesh-Read-Proof"
RECEIPT = "X-OptionMesh-Read-Receipt"
_QUERY_FIELDS = {
    ROUTES["live-flow"]: {"symbol", "days", "limit", "cursor", "venues"},
    ROUTES["option-chain"]: {"symbol", "mode", "venues", "view"},
    ROUTES["volatility-index"]: {"symbol", "target_days", "mode", "venues", "history_scope", "history_days"},
}
DESCRIPTOR = "agent-read-v1.bin"
MAX_DESCRIPTOR = 4096


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, *, encrypt: bool) -> bytes:
    """Use current-user Windows DPAPI, without UI or machine-wide scope."""
    source = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    incoming, outgoing = _Blob(len(data), source), _Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    func = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    func.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    func.restype = wintypes.BOOL
    if not func(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise OSError("Windows could not protect or open the local read capability.")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        release = ctypes.WinDLL("kernel32").LocalFree
        release.argtypes = [ctypes.c_void_p]
        release.restype = ctypes.c_void_p
        release(outgoing.data)


def publish(config: Path, port: int) -> bytes:
    key = secrets.token_bytes(32)
    sealed = _dpapi(json.dumps([port, key.hex()]).encode("ascii"), encrypt=True)
    handle = tempfile.NamedTemporaryFile(dir=config, delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            handle.write(sealed)
        os.replace(temp, config / DESCRIPTOR)
    finally:
        temp.unlink(missing_ok=True)
    return key


def discover(profile: Path) -> tuple[int, bytes]:
    with (profile / "config" / DESCRIPTOR).open("rb") as stream:
        sealed = stream.read(MAX_DESCRIPTOR + 1)
    if not 0 < len(sealed) <= MAX_DESCRIPTOR:
        raise ValueError("Invalid read capability.")
    port, encoded = json.loads(_dpapi(sealed, encrypt=False))
    key = bytes.fromhex(encoded)
    if type(port) is not int or not 1 <= port <= 65535 or len(key) != 32:
        raise ValueError("Invalid read capability.")
    return port, key


def _mac(key: bytes, message: bytes) -> str:
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def proof(key: bytes, target: bytes) -> str:
    challenge = f"{int(time.time())}.{secrets.token_hex(16)}"
    tag = _mac(key, b"GET\n" + target + b"\n" + challenge.encode("ascii"))
    return challenge + "." + tag


def receipt(key: bytes, signed: str) -> str:
    return _mac(key, b"response\n" + signed.encode("ascii"))


def authorize(key: bytes | None, method: str, path: str, target: bytes, signed: str) -> str | None:
    if key is None or method != "GET" or path not in ROUTES.values() or len(signed) > 120:
        return None
    parts = signed.split(".")
    if len(parts) != 3 or not signed.isascii():
        return None
    timestamp, nonce, tag = parts
    if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > 30 or len(nonce) != 32:
        return None
    expected = _mac(key, b"GET\n" + target + b"\n" + f"{timestamp}.{nonce}".encode("ascii"))
    if not hmac.compare_digest(tag, expected) or len(target) > 8192:
        return None
    try:
        query = parse_qs(target.partition(b"?")[2].decode("ascii"), keep_blank_values=True, max_num_fields=40)
    except ValueError:
        return None
    if query.keys() - _QUERY_FIELDS.get(path, set()):
        return None
    if path == ROUTES["option-chain"] and query.get("view") != ["quotes"]:
        return None
    if path == ROUTES["volatility-index"] and (
        query.get("history_scope") != ["recorded"] or query.get("history_days") != ["1"]
    ):
        return None
    return receipt(key, signed)

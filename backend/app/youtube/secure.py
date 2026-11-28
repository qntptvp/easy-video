"""Encrypt small secrets (the YouTube refresh token) for this Windows user only: DPAPI.

CryptProtectData through ctypes, no extra library. The file can only be decrypted by the same
Windows account on the same machine. Elsewhere (not Windows) the bytes are stored as they are,
in a file only the owner may read; the app targets Windows (CLAUDE.md §8).
"""

import ctypes
import os
import sys
from pathlib import Path

ENTROPY = b"easy-video youtube token v1"  # ties the blob to this app


def _blob(data: bytes) -> "ctypes.Structure":
    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    b = DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    b._buf = buf  # keep the buffer alive
    return b


def _crypt(data: bytes, protect: bool) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    src, ent = _blob(data), _blob(ENTROPY)
    out = _blob(b"")
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1,  # UI_FORBIDDEN
            ctypes.byref(out))  # fmt: skip
    if not ok:
        raise OSError(f"DPAPI {'protect' if protect else 'unprotect'} failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def protect(data: bytes) -> bytes:
    return _crypt(data, True) if sys.platform == "win32" else data


def unprotect(data: bytes) -> bytes:
    return _crypt(data, False) if sys.platform == "win32" else data


def write_secret(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(protect(data))
    if sys.platform != "win32":
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def read_secret(path: Path) -> bytes | None:
    if not path.is_file():
        return None
    return unprotect(path.read_bytes())

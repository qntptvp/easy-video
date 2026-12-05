"""Media files on the owner's disks that may be copied into the library (decision 0018).

Only inside the folders of IMPORT_ROOTS, only media files (by extension), never the app's own
data folder. Browsing shows folders and media files, nothing else: no text, no documents. The
original is only read (copied to data/originals), never changed or removed.
"""

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.config import Settings

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".m2ts", ".3gp", ".wmv"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp", ".gif"}
MEDIA_EXT = VIDEO_EXT | AUDIO_EXT | IMAGE_EXT
MAX_ENTRIES = 500
# Windows system folders: nothing to import there
SKIP_DIRS = {"$recycle.bin", "system volume information", "windows", "program files",
             "program files (x86)", "programdata", "appdata", "node_modules", ".git"}  # fmt: skip


class LocalFileError(Exception):
    """A path that is not allowed or not there (the message is for the user, Vietnamese)."""


@dataclass(frozen=True)
class Entry:
    name: str
    path: str
    is_dir: bool
    kind: str | None = None  # video / audio / image
    size_bytes: int | None = None
    modified: datetime | None = None


def kind_of(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in IMAGE_EXT:
        return "image"
    return None


def _inside(p: Path, root: Path) -> bool:
    return p == root or p.is_relative_to(root)


def check(s: Settings, raw: str, *, want_dir: bool) -> Path:
    """The resolved path if it may be browsed (want_dir) or imported; else LocalFileError."""
    roots = s.import_root_list
    if not roots:
        raise LocalFileError("chưa cho phép thư mục nào (IMPORT_ROOTS trong .env)")
    try:
        p = Path(raw.strip()).resolve(strict=True)
    except (OSError, RuntimeError) as e:
        raise LocalFileError(f"không tìm thấy: {raw}") from e
    if not any(_inside(p, r) for r in roots):
        raise LocalFileError(f"ngoài các thư mục được phép: {', '.join(map(str, roots))}")
    if _inside(p, s.data_dir.resolve()):
        raise LocalFileError("đây là thư mục dữ liệu của app, file đã nằm trong thư viện")
    if want_dir:
        if not p.is_dir():
            raise LocalFileError(f"không phải thư mục: {p}")
    elif not p.is_file() or kind_of(p) is None:
        raise LocalFileError(f"không phải file video, âm thanh hay ảnh: {p.name}")
    return p


def list_dir(s: Settings, raw: str | None) -> tuple[str | None, list[Entry], bool]:
    """(folder, entries, truncated). No folder: the allowed roots themselves."""
    if not raw:
        return (
            None,
            [Entry(name=str(r), path=str(r), is_dir=True) for r in s.import_root_list],
            False,
        )
    p = check(s, raw, want_dir=True)
    data = s.data_dir.resolve()
    dirs: list[Entry] = []
    files: list[Entry] = []
    try:
        items = list(os.scandir(p))
    except OSError as e:
        raise LocalFileError(f"không mở được thư mục: {p}") from e
    for it in items:
        name = it.name
        if name.startswith(".") or name.lower() in SKIP_DIRS:
            continue
        try:
            if it.is_dir():
                if not _inside(Path(it.path).resolve(), data):
                    dirs.append(Entry(name=name, path=it.path, is_dir=True))
            elif it.is_file() and (k := kind_of(Path(name))):
                st = it.stat()
                files.append(Entry(name=name, path=it.path, is_dir=False, kind=k,
                                   size_bytes=st.st_size,
                                   modified=datetime.fromtimestamp(st.st_mtime, UTC)))  # fmt: skip
        except OSError:
            continue
    dirs.sort(key=lambda e: e.name.lower())
    files.sort(key=lambda e: e.modified or datetime.min.replace(tzinfo=UTC), reverse=True)
    out = dirs + files
    return str(p), out[:MAX_ENTRIES], len(out) > MAX_ENTRIES


def source_record(p: Path) -> dict[str, object]:
    """Kept in assets.source: which file it came from (to find a second import of it)."""
    st = p.stat()
    return {"provider": "local", "path": str(p), "size": st.st_size, "mtime": int(st.st_mtime)}

"""Free music and sound effects the assistant may fetch (E5f, docs/editor-next-proposal.md C).

Two catalogues with an API and a licence on every file:
- Openverse (api.openverse.org, spec: docs/reference/openverse-openapi.json): no key needed;
- Freesound (freesound.org/apiv2): needs FREESOUND_API_KEY in .env; the HQ mp3 preview is
  downloaded (the original file needs an OAuth login).
Only CC0 / public domain and CC BY are kept (commercial use and changes allowed): NC and ND
never, whatever the catalogue says. CC BY needs credit: kept in `assets.source` and added to
the YouTube description on upload (app.services.credits).
The YouTube Audio Library has no API: the owner downloads from Studio and drops the file in.
"""

import asyncio
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from app.config import Settings

Provider = Literal["openverse", "freesound"]
Kind = Literal["music", "sfx"]
OPENVERSE = "https://api.openverse.org/v1"
FREESOUND = "https://freesound.org/apiv2"
USER_AGENT = "easy-video/1.0 (local video editor)"  # no personal data in requests
MAX_BYTES = 60 * 1024 * 1024
ALLOWED = ("cc0", "pdm", "by")  # licence codes kept (Openverse names; Freesound mapped to them)


class FreeAudioError(Exception):
    pass


@dataclass(frozen=True)
class Hit:
    provider: str
    id: str
    title: str
    creator: str
    license: str  # cc0 | pdm | by
    license_version: str
    license_url: str
    page_url: str
    duration_ms: int | None
    preview_url: str | None  # for listening in the app (the browser loads it directly)
    attribution: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# tests replace this to answer without the network
client_factory: Callable[[], httpx.AsyncClient] = lambda: httpx.AsyncClient(  # noqa: E731
    timeout=30, headers={"User-Agent": USER_AGENT}, follow_redirects=True
)


def credit_line(h: Hit) -> str:
    """'"Title" by Creator, CC BY 4.0, https://…' (what the licence asks for)."""
    lic = "CC0" if h.license in ("cc0", "pdm") else f"CC BY {h.license_version}".strip()
    by = f" — {h.creator}" if h.creator else ""
    return f'"{h.title}"{by} ({lic}) {h.page_url}'


def _openverse_hit(r: dict[str, Any]) -> Hit | None:
    lic = str(r.get("license") or "").lower()
    if lic not in ALLOWED:
        return None
    dur = r.get("duration")
    return Hit(
        provider="openverse", id=str(r["id"]), title=str(r.get("title") or "không tên")[:200],
        creator=str(r.get("creator") or "")[:200], license=lic,
        license_version=str(r.get("license_version") or ""),
        license_url=str(r.get("license_url") or ""),
        page_url=str(r.get("foreign_landing_url") or r.get("detail_url") or ""),
        duration_ms=int(dur) if isinstance(dur, int | float) else None,
        preview_url=str(r.get("url") or "") or None,
        attribution=str(r.get("attribution") or "")[:500],
    )  # fmt: skip


_FS_LICENSE = re.compile(r"creativecommons\.org/(publicdomain/zero|licenses/by)/(\d\.\d)", re.I)


def _freesound_hit(r: dict[str, Any]) -> Hit | None:
    m = _FS_LICENSE.search(str(r.get("license") or ""))
    if not m:  # NC, sampling+… or anything unknown: not kept
        return None
    lic = "cc0" if m.group(1).lower().startswith("publicdomain") else "by"
    previews = r.get("previews") or {}
    dur = r.get("duration")
    title, creator = str(r.get("name") or "không tên")[:200], str(r.get("username") or "")[:200]
    page = str(r.get("url") or f"https://freesound.org/s/{r.get('id')}/")
    return Hit(
        provider="freesound", id=str(r["id"]), title=title, creator=creator, license=lic,
        license_version=m.group(2), license_url=str(r.get("license") or ""), page_url=page,
        duration_ms=round(float(dur) * 1000) if isinstance(dur, int | float) else None,
        preview_url=previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3"),
        attribution=f'"{title}" by {creator} ({page})',
    )  # fmt: skip


FS_FIELDS = "id,name,username,license,duration,previews,url"


async def search(
    s: Settings,
    provider: Provider,
    query: str,
    kind: Kind = "music",
    max_seconds: int | None = None,
) -> list[Hit]:
    """Up to 20 files with an allowed licence."""
    q = query.strip()[:200]
    if not q:
        raise FreeAudioError("cần từ khoá tìm kiếm (tiếng Anh cho nhiều kết quả hơn)")
    async with client_factory() as c:
        if provider == "openverse":
            # sound effects from Freesound have no category on Openverse: filter by length
            params: dict[str, Any] = {"q": q, "license": "cc0,pdm,by", "page_size": 20}
            if kind == "music":
                params["category"] = "music"
                if max_seconds is not None:
                    params["length"] = (
                        "shortest,short" if max_seconds <= 240 else "shortest,short,medium"
                    )
            else:
                params["length"] = "shortest,short"
            r = await c.get(f"{OPENVERSE}/audio/", params=params)
            if r.status_code != 200:
                raise FreeAudioError(f"Openverse trả lỗi {r.status_code}")
            hits = [_openverse_hit(x) for x in r.json().get("results", [])]
        else:
            if not s.freesound_api_key:
                raise FreeAudioError("chưa có FREESOUND_API_KEY trong .env (đăng ký miễn phí ở "
                                     "freesound.org/apiv2/apply)")  # fmt: skip
            flt = 'license:("Creative Commons 0" OR "Attribution")'
            if max_seconds is not None:
                flt += f" duration:[0 TO {max_seconds}]"
            params = {"query": q, "filter": flt, "fields": FS_FIELDS, "page_size": 20,
                      "token": s.freesound_api_key}  # fmt: skip
            r = await c.get(f"{FREESOUND}/search/text/", params=params)
            if r.status_code != 200:
                raise FreeAudioError(f"Freesound trả lỗi {r.status_code}")
            hits = [_freesound_hit(x) for x in r.json().get("results", [])]
    out = [h for h in hits if h is not None]
    if max_seconds is not None:
        out = [h for h in out if h.duration_ms is None or h.duration_ms <= max_seconds * 1000]
    return out


async def details(s: Settings, provider: Provider, item_id: str) -> tuple[Hit, str]:
    """The file and its download URL, asked again from the catalogue (never trusted from the
    caller), with the licence checked again."""
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", item_id):
        raise FreeAudioError("mã bài không hợp lệ")
    async with client_factory() as c:
        if provider == "openverse":
            r = await c.get(f"{OPENVERSE}/audio/{item_id}/")
            hit = _openverse_hit(r.json()) if r.status_code == 200 else None
            url = hit.preview_url if hit else None
        else:
            if not s.freesound_api_key:
                raise FreeAudioError("chưa có FREESOUND_API_KEY trong .env")
            r = await c.get(f"{FREESOUND}/sounds/{item_id}/",
                            params={"fields": FS_FIELDS, "token": s.freesound_api_key})  # fmt: skip
            hit = _freesound_hit(r.json()) if r.status_code == 200 else None
            url = hit.preview_url if hit else None
    if r.status_code != 200:
        raise FreeAudioError(f"không đọc được bài {item_id} ({r.status_code})")
    if hit is None:
        raise FreeAudioError("giấy phép của bài này không cho dùng thương mại hoặc không cho sửa")
    if not url or not url.startswith("https://"):
        raise FreeAudioError("bài này không có link tải")
    return hit, url


async def download(url: str, dest: Path) -> int:
    """Stream `url` into `dest` (at most MAX_BYTES); returns the size. The file is written
    in a thread so the event loop never waits on the disk."""
    size = 0
    f = await asyncio.to_thread(dest.open, "wb")
    try:
        async with client_factory() as c, c.stream("GET", url) as r:
            if r.status_code != 200:
                raise FreeAudioError(f"tải về lỗi {r.status_code}")
            async for chunk in r.aiter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise FreeAudioError("file quá lớn (trên 60 MB)")
                await asyncio.to_thread(f.write, chunk)
    finally:
        await asyncio.to_thread(f.close)
    if size == 0:
        raise FreeAudioError("file tải về rỗng")
    return size


def source_record(h: Hit) -> dict[str, Any]:
    return {**h.as_dict(), "credit": credit_line(h), "fetched_at": datetime.now(UTC).isoformat()}

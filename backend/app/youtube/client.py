"""The few YouTube Data API v3 calls the app makes, with plain httpx (proposal §4.2 option A).

Quota (Google's quota calculator, 2026-11-28): videos.insert has its own 100 calls/day;
videos.update / thumbnails.set 50; captions.insert 400; channels.list 1 (10,000/day).
Uploads are resumable: the session URL is kept by the job, so a stopped upload continues
from the last byte YouTube confirmed.
"""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

from app.youtube import auth

API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
CHUNK = 16 * 256 * 1024 * 4  # 16 MiB, a multiple of 256 KiB as the resumable protocol wants

ProgressFn = Callable[[float], Awaitable[None]]
CancelFn = Callable[[], Awaitable[bool]]


class YouTubeApiError(Exception):
    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(f"YouTube {status} {reason}: {message}")
        self.status, self.reason = status, reason


class UploadCancelled(Exception):
    pass


def _error(r: httpx.Response) -> YouTubeApiError:
    try:
        e = r.json().get("error", {})
        reason = (e.get("errors") or [{}])[0].get("reason") or e.get("status") or ""
        return YouTubeApiError(r.status_code, str(reason), str(e.get("message", r.text[:300])))
    except ValueError:
        return YouTubeApiError(r.status_code, "", r.text[:300])


async def _headers(s: auth.Account) -> dict[str, str]:
    token = await asyncio.to_thread(auth.access_token, s)
    return {"Authorization": f"Bearer {token}"}


async def my_channel(s: auth.Account) -> dict[str, str] | None:
    """The connected channel (id, title, verification), 1 quota unit.

    `long_uploads` "allowed" means the account is verified (phone): it can then upload videos
    over 15 minutes and set custom thumbnails.
    """
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{API}/channels", params={"part": "snippet,status", "mine": "true"},
                        headers=await _headers(s))  # fmt: skip
    if r.status_code != 200:
        raise _error(r)
    items = r.json().get("items") or []
    if not items:
        return None
    status = items[0].get("status") or {}
    return {"id": items[0]["id"], "title": items[0]["snippet"]["title"],
            "long_uploads": str(status.get("longUploadsStatus", ""))}  # fmt: skip


async def start_upload(s: auth.Account, resource: dict[str, Any], size: int) -> str:
    """Open a resumable upload session (videos.insert); returns its URL."""
    h = {**await _headers(s), "X-Upload-Content-Type": "video/mp4",
         "X-Upload-Content-Length": str(size)}  # fmt: skip
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{UPLOAD}/videos", params={"uploadType": "resumable",
                                                     "part": ",".join(resource)},
                         json=resource, headers=h)  # fmt: skip
    if r.status_code != 200 or "location" not in r.headers:
        raise _error(r)
    return r.headers["location"]


async def uploaded_bytes(s: auth.Account, session: str, size: int) -> int | dict[str, Any]:
    """How far an upload session got: next byte to send, or the video if it is complete."""
    h = {**await _headers(s), "Content-Range": f"bytes */{size}", "Content-Length": "0"}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.put(session, headers=h)
    if r.status_code in (200, 201):
        video: dict[str, Any] = r.json()
        return video
    if r.status_code == 308:
        rng = r.headers.get("range")  # "bytes=0-12345"
        return int(rng.split("-")[1]) + 1 if rng else 0
    raise _error(r)


async def send_file(
    s: auth.Account,
    session: str,
    path: Path,
    start: int = 0,
    *,
    on_progress: ProgressFn | None = None,
    should_cancel: CancelFn | None = None,
) -> dict[str, Any]:
    """Send the file from byte `start` in chunks; returns the created video resource."""
    size = path.stat().st_size
    pos = start
    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=30)) as c:
        with path.open("rb") as f:
            while True:
                if should_cancel and await should_cancel():
                    raise UploadCancelled()
                f.seek(pos)
                data = f.read(CHUNK)
                end = pos + len(data) - 1
                h = {**await _headers(s), "Content-Length": str(len(data)),
                     "Content-Range": f"bytes {pos}-{end}/{size}"}  # fmt: skip
                r = await c.put(session, content=data, headers=h)
                if r.status_code in (200, 201):
                    if on_progress:
                        await on_progress(1.0)
                    video: dict[str, Any] = r.json()
                    return video
                if r.status_code != 308:
                    raise _error(r)
                rng = r.headers.get("range")
                pos = int(rng.split("-")[1]) + 1 if rng else 0
                if on_progress:
                    await on_progress(pos / size)


async def set_thumbnail(s: auth.Account, video_id: str, jpeg: bytes) -> None:
    h = {**await _headers(s), "Content-Type": "image/jpeg"}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{UPLOAD}/thumbnails/set", params={"videoId": video_id},
                         content=jpeg, headers=h)  # fmt: skip
    if r.status_code != 200:
        raise _error(r)


async def insert_caption(
    s: auth.Account, video_id: str, srt: bytes, language: str = "vi", name: str = ""
) -> str:
    """Upload a caption track (captions.insert, 400 units); returns its id."""
    import json
    import secrets

    boundary = "easyvideo" + secrets.token_hex(8)
    meta = {"snippet": {"videoId": video_id, "language": language, "name": name}}
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(meta)}\r\n--{boundary}\r\nContent-Type: application/octet-stream"
            f"\r\n\r\n").encode() + srt + f"\r\n--{boundary}--\r\n".encode()  # fmt: skip
    h = {**await _headers(s), "Content-Type": f"multipart/related; boundary={boundary}"}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{UPLOAD}/captions", params={"uploadType": "multipart",
                                                       "part": "snippet"},
                         content=body, headers=h)  # fmt: skip
    if r.status_code != 200:
        raise _error(r)
    return str(r.json()["id"])


async def video_status(s: auth.Account, video_id: str) -> dict[str, Any] | None:
    """status + processing details of one of the user's videos (1 unit)."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{API}/videos", params={"part": "status,processingDetails,snippet",
                                                 "id": video_id},
                        headers=await _headers(s))  # fmt: skip
    if r.status_code != 200:
        raise _error(r)
    items = r.json().get("items") or []
    return items[0] if items else None


async def comment_threads(
    s: auth.Account, channel_id: str, page_token: str | None = None
) -> dict[str, Any]:
    """Newest comment threads on all videos of the channel, with replies (1 unit a page)."""
    params = {"part": "snippet,replies", "allThreadsRelatedToChannelId": channel_id,
              "order": "time", "maxResults": "100", "textFormat": "plainText"}  # fmt: skip
    if page_token:
        params["pageToken"] = page_token
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{API}/commentThreads", params=params, headers=await _headers(s))
    if r.status_code != 200:
        raise _error(r)
    data: dict[str, Any] = r.json()
    return data


async def reply_to(s: auth.Account, parent_id: str, text: str) -> str:
    """Reply under a top-level comment (comments.insert, 50 units); returns the reply id."""
    body = {"snippet": {"parentId": parent_id, "textOriginal": text}}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{API}/comments", params={"part": "snippet"}, json=body,
                         headers=await _headers(s))  # fmt: skip
    if r.status_code != 200:
        raise _error(r)
    return str(r.json()["id"])


async def video_snippets(s: auth.Account, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Title and description of up to 50 videos (1 unit)."""
    if not ids:
        return {}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{API}/videos", params={"part": "snippet", "id": ",".join(ids[:50])},
                        headers=await _headers(s))  # fmt: skip
    if r.status_code != 200:
        raise _error(r)
    return {v["id"]: v["snippet"] for v in r.json().get("items", [])}


# ------------------------------------------------------------------ statistics (G1)

ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"


async def channel_statistics(s: auth.Account) -> dict[str, Any] | None:
    """The channel's current totals (Data API, 1 unit): subscribers, views, videos. YouTube
    rounds subscriber counts above 1,000 to three significant figures."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{API}/channels", params={"part": "statistics", "mine": "true"},
                        headers=await _headers(s))  # fmt: skip
    if r.status_code != 200:
        raise _error(r)
    items = r.json().get("items") or []
    if not items:
        return None
    st = items[0].get("statistics") or {}
    return {"subscribers": int(st.get("subscriberCount", 0) or 0),
            "hidden_subscribers": bool(st.get("hiddenSubscriberCount", False)),
            "views": int(st.get("viewCount", 0) or 0),
            "videos": int(st.get("videoCount", 0) or 0)}  # fmt: skip


async def channel_videos(s: auth.Account, max_videos: int = 500) -> list[dict[str, Any]]:
    """Every video of the channel (uploads playlist), with snippet, status, statistics and
    duration: 1 unit per page of the playlist + 1 per 50 videos."""
    async with httpx.AsyncClient(timeout=30) as c:
        h = await _headers(s)
        r = await c.get(f"{API}/channels", params={"part": "contentDetails", "mine": "true"},
                        headers=h)  # fmt: skip
        if r.status_code != 200:
            raise _error(r)
        items = r.json().get("items") or []
        if not items:
            return []
        playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        ids: list[str] = []
        token: str | None = None
        while len(ids) < max_videos:
            params = {"part": "contentDetails", "playlistId": playlist, "maxResults": "50"}
            if token:
                params["pageToken"] = token
            r = await c.get(f"{API}/playlistItems", params=params, headers=h)
            if r.status_code == 404:  # a channel without uploads has no playlist yet
                break
            if r.status_code != 200:
                raise _error(r)
            data = r.json()
            ids += [i["contentDetails"]["videoId"] for i in data.get("items", [])]
            token = data.get("nextPageToken")
            if not token:
                break
        out: list[dict[str, Any]] = []
        for i in range(0, len(ids), 50):
            params = {"part": "snippet,status,statistics,contentDetails",
                      "id": ",".join(ids[i : i + 50])}  # fmt: skip
            r = await c.get(f"{API}/videos", params=params, headers=h)
            if r.status_code != 200:
                raise _error(r)
            out += r.json().get("items", [])
    return out


async def analytics(
    s: auth.Account,
    start: str,
    end: str,
    metrics: str,
    dimensions: str,
    sort: str | None = None,
    max_results: int | None = None,
) -> list[dict[str, Any]]:
    """One YouTube Analytics report of the own channel, as a list of {column: value}.
    Needs the yt-analytics.readonly scope (else 403)."""
    params: dict[str, str] = {"ids": "channel==MINE", "startDate": start, "endDate": end,
                              "metrics": metrics, "dimensions": dimensions}  # fmt: skip
    if sort:
        params["sort"] = sort
    if max_results:
        params["maxResults"] = str(max_results)
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.get(ANALYTICS, params=params, headers=await _headers(s))
    if r.status_code != 200:
        raise _error(r)
    data = r.json()
    cols = [h["name"] for h in data.get("columnHeaders", [])]
    return [dict(zip(cols, row, strict=False)) for row in data.get("rows") or []]

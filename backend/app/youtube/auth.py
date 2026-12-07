"""Sign in to YouTube (Google OAuth for desktop apps): loopback redirect + PKCE.

docs/youtube-proposal.md §4.1. The user's own Google Cloud project supplies the client
(data/youtube/client_secret.json, a "Desktop app" client). `start_login` opens a one-shot HTTP
server on 127.0.0.1:<random port> in a thread; Google redirects the browser there with a code,
which is exchanged for tokens. Only the refresh token is kept, encrypted with DPAPI
(app.youtube.secure); access tokens live in memory. Nothing here is ever logged.
"""

import base64
import contextlib
import hashlib
import json
import secrets
import socket
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings
from app.youtube import secure

SCOPE_YOUTUBE = "https://www.googleapis.com/auth/youtube.force-ssl"
SCOPE_ANALYTICS = "https://www.googleapis.com/auth/yt-analytics.readonly"  # G1, read only
SCOPE = f"{SCOPE_YOUTUBE} {SCOPE_ANALYTICS}"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
LOGIN_TIMEOUT_S = 300


class YouTubeAuthError(Exception):
    """Not connected, or Google refused (revoked, expired, wrong client)."""


def ydir(s: Settings) -> Path:
    return s.data_dir / "youtube"


def client_path(s: Settings) -> Path:
    return ydir(s) / "client_secret.json"


@dataclass(frozen=True)
class Account:
    """One YouTube connection: the channel of one channel profile (P5). The OAuth client
    (client_secret.json) is shared; each profile has its own token in data/youtube/<id>/."""

    settings: Settings
    profile_id: uuid.UUID

    @property
    def dir(self) -> Path:
        return ydir(self.settings) / str(self.profile_id)


def token_path(a: Account) -> Path:
    return a.dir / "token.bin"


def expired_path(a: Account) -> Path:
    """Written when Google refused the refresh token (invalid_grant: in Testing mode a token
    lasts 7 days, or the owner revoked it); removed by the next login."""
    return a.dir / "expired.json"


EXPIRED_MSG = ("đăng nhập YouTube đã hết hạn (ở chế độ Testing, Google cho hết hạn sau 7 ngày): "
               "bấm Kết nối kênh ở trang YouTube")  # fmt: skip


def expired_at(a: Account) -> datetime | None:
    """When the login ran out, or None."""
    try:
        raw = json.loads(expired_path(a).read_text("utf-8"))
        return datetime.fromisoformat(raw["since"])
    except (OSError, ValueError, KeyError):
        return None


def _mark_expired(a: Account) -> None:
    if expired_path(a).is_file():
        return
    a.dir.mkdir(parents=True, exist_ok=True)
    expired_path(a).write_text(json.dumps({"since": datetime.now(UTC).isoformat()}), "utf-8")


@dataclass(frozen=True)
class Client:
    client_id: str
    client_secret: str
    project_id: str | None


def load_client(s: Settings) -> Client | None:
    p = client_path(s)
    if not p.is_file():
        return None
    d = json.loads(p.read_text("utf-8"))
    c = d.get("installed") or d.get("web") or {}
    if not c.get("client_id") or not c.get("client_secret"):
        raise YouTubeAuthError(
            "client_secret.json không hợp lệ (cần OAuth client loại Desktop app)"
        )
    return Client(c["client_id"], c["client_secret"], c.get("project_id"))


def save_client(s: Settings, raw: bytes) -> Client:
    """Store an uploaded client_secret.json after checking it is a Desktop app client."""
    try:
        d = json.loads(raw)
    except ValueError as e:
        raise YouTubeAuthError("không phải file JSON") from e
    if "installed" not in d:
        raise YouTubeAuthError("cần OAuth client loại 'Desktop app' (file có mục 'installed')")
    p = client_path(s)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(raw)
    c = load_client(s)
    assert c is not None
    return c


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    return verifier, challenge.decode()


@dataclass
class LoginState:
    url: str
    port: int
    started: float
    done: bool = False
    error: str | None = None


_logins: dict[uuid.UUID, LoginState] = {}
_lock = threading.Lock()


def login_state(profile_id: uuid.UUID) -> LoginState | None:
    return _logins.get(profile_id)


def _store_refresh_token(a: Account, tok: dict[str, Any]) -> None:
    if not tok.get("refresh_token"):
        raise YouTubeAuthError("Google không trả refresh token")
    data = {"refresh_token": tok["refresh_token"], "scope": tok.get("scope", SCOPE),
            "saved_at": time.time()}  # fmt: skip
    secure.write_secret(token_path(a), json.dumps(data).encode())
    expired_path(a).unlink(missing_ok=True)
    _access.pop(a.profile_id, None)


def start_login(a: Account, on_done: Any = None) -> LoginState:
    """Begin a sign-in for one profile: returns the Google URL to open; a thread waits for the
    redirect. `on_done(account)` runs after the token is stored (e.g. read the channel); if it
    raises, the token is removed again and its message shown."""
    s = a.settings
    client = load_client(s)
    if client is None:
        raise YouTubeAuthError("chưa có client_secret.json (xem docs/youtube-setup.md)")
    with _lock:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(24)
        redirect = f"http://127.0.0.1:{port}/"
        url = AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": client.client_id, "redirect_uri": redirect, "response_type": "code",
            "scope": SCOPE, "code_challenge": challenge, "code_challenge_method": "S256",
            "state": state, "access_type": "offline", "prompt": "consent select_account",
        })  # fmt: skip
        st = LoginState(url=url, port=port, started=time.time())
        _logins[a.profile_id] = st

    def finish(code: str) -> None:
        r = httpx.post(TOKEN_URL, data={
            "code": code, "client_id": client.client_id, "client_secret": client.client_secret,
            "redirect_uri": redirect, "grant_type": "authorization_code",
            "code_verifier": verifier,
        }, timeout=30)  # fmt: skip
        if r.status_code != 200:
            raise YouTubeAuthError(f"đổi mã đăng nhập thất bại: {r.status_code}")
        _store_refresh_token(a, r.json())
        if on_done is not None:
            try:
                on_done(a)
            except Exception:
                token_path(a).unlink(missing_ok=True)
                _access.pop(a.profile_id, None)
                raise

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:  # never log the code
            return

        def do_GET(self) -> None:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            msg = "Đã kết nối YouTube. Có thể đóng tab này và quay lại easy-video."
            ok = True
            try:
                if q.get("state", [""])[0] != state:
                    raise YouTubeAuthError("state không khớp")
                if "error" in q:
                    raise YouTubeAuthError(f"Google báo: {q['error'][0]}")
                finish(q.get("code", [""])[0])
            except Exception as e:  # shown on the page; the thread must not die silently
                ok, msg = False, f"Không kết nối được: {e}"
                st.error = msg
            st.done = True
            body = (f"<!doctype html><meta charset=utf-8><title>easy-video</title>"
                    f"<body style='font-family:sans-serif;padding:40px'><h2>"
                    f"{'✓' if ok else '✗'} {msg}</h2>").encode()  # fmt: skip
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

    def serve() -> None:
        server = HTTPServer(("127.0.0.1", port), Handler)
        server.timeout = 1
        while not st.done and time.time() - st.started < LOGIN_TIMEOUT_S:
            server.handle_request()
        server.server_close()
        if not st.done:
            st.error, st.done = "hết thời gian chờ đăng nhập (5 phút)", True

    threading.Thread(target=serve, daemon=True).start()
    return st


# ------------------------------------------------------------------ access tokens

# per profile: (access token, expiry, mtime of token.bin it came from). Another process (the
# API) may store a new token after a new sign-in: then the cached one is dropped here too.
_access: dict[uuid.UUID, tuple[str, float, float]] = {}


def connected(a: Account) -> bool:
    """A token is there and Google has not refused it (an expired login is not connected:
    the scheduled jobs then wait instead of failing every few hours)."""
    return token_path(a).is_file() and not expired_path(a).is_file()


def not_connected_reason(a: Account) -> str:
    return EXPIRED_MSG if expired_path(a).is_file() else "chưa kết nối kênh YouTube"


def has_scope(a: Account, scope: str) -> bool:
    """Whether the stored token was granted `scope` (older tokens lack analytics: connect
    again to add it)."""
    raw = secure.read_secret(token_path(a))
    if raw is None:
        return False
    return scope in str(json.loads(raw).get("scope", SCOPE_YOUTUBE)).split()


def access_token(a: Account) -> str:
    """A valid access token (refreshed when needed). Raises YouTubeAuthError if not connected."""
    s = a.settings
    try:
        stamp = token_path(a).stat().st_mtime
    except OSError:
        stamp = 0.0
    cached = _access.get(a.profile_id)
    if cached and cached[1] - 60 > time.time() and cached[2] == stamp:
        return cached[0]
    client = load_client(s)
    raw = secure.read_secret(token_path(a))
    if client is None or raw is None:
        raise YouTubeAuthError("chưa kết nối YouTube")
    if expired_path(a).is_file():
        raise YouTubeAuthError(EXPIRED_MSG)
    refresh = json.loads(raw)["refresh_token"]
    r = httpx.post(TOKEN_URL, data={
        "client_id": client.client_id, "client_secret": client.client_secret,
        "refresh_token": refresh, "grant_type": "refresh_token",
    }, timeout=30)  # fmt: skip
    if r.status_code != 200:
        err = r.json().get("error", r.status_code) if r.content else r.status_code
        if err == "invalid_grant":  # expired or revoked: no use asking again until a login
            _mark_expired(a)
            _access.pop(a.profile_id, None)
            raise YouTubeAuthError(EXPIRED_MSG)
        raise YouTubeAuthError(f"cần đăng nhập YouTube lại ({err})")
    tok = r.json()
    expires = time.time() + float(tok.get("expires_in", 3600))
    _access[a.profile_id] = (tok["access_token"], expires, stamp)
    return str(tok["access_token"])


def disconnect(a: Account) -> None:
    """Revoke the token at Google (best effort) and delete it here."""
    raw = secure.read_secret(token_path(a))
    if raw is not None:
        with contextlib.suppress(httpx.HTTPError):
            httpx.post(REVOKE_URL, data={"token": json.loads(raw)["refresh_token"]}, timeout=15)
    token_path(a).unlink(missing_ok=True)
    expired_path(a).unlink(missing_ok=True)
    (a.dir / "channel.json").unlink(missing_ok=True)
    _access.pop(a.profile_id, None)

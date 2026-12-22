"""Channel profiles (docs/channel-profiles-proposal.md): what each channel is, how it speaks,
its glossary, defaults for publishing, comment rules. Each project belongs to one profile.

The first profile is made from what used to be global (the glossary file, the comment rules
file, the auto-reply switch, the connected YouTube channel), so nothing is lost on upgrade.
"""

import json
import shutil
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.glossary import DEFAULT_GLOSSARY, Glossary, parse_glossary
from app.config import REPO_ROOT, Settings
from app.models import ChannelProfile, Project, YouTubeComment

# topic → defaults the wizard fills in (YouTube category ids: videoCategories, region VN)
TOPICS: dict[str, dict[str, Any]] = {
    "cooking": {"label": "Nấu ăn", "category_id": "26"},
    "travel": {"label": "Du lịch", "category_id": "19"},
    "education": {"label": "Giáo dục", "category_id": "27"},
    "tech": {"label": "Công nghệ", "category_id": "28"},
    "vlog": {"label": "Vlog, đời sống", "category_id": "22"},
    "gaming": {"label": "Game", "category_id": "20"},
    "music": {"label": "Âm nhạc", "category_id": "10"},
    "other": {"label": "Khác", "category_id": "22"},
}
LANGUAGES = {"vi": "Tiếng Việt", "en": "English", "ja": "日本語", "ko": "한국어", "zh": "中文"}
RULES_FILE = REPO_ROOT / "docs" / "youtube-comment-rules.md"


def rules_template() -> str:
    """Sections 1–4 of docs/youtube-comment-rules.md: the starting rules of a new profile."""
    text = RULES_FILE.read_text("utf-8") if RULES_FILE.is_file() else ""
    start, end = text.find("## 1."), text.find("## 5.")
    return text[start:end].strip() if start >= 0 else text.strip()


def youtube_dir(s: Settings, profile_id: uuid.UUID) -> Path:
    """Where this profile's YouTube connection lives (token, channel, settings)."""
    return s.data_dir / "youtube" / str(profile_id)


def _legacy_auto_reply(s: Settings) -> bool:
    try:
        return bool(json.loads((s.data_dir / "youtube" / "settings.json").read_text("utf-8"))
                    .get("auto_reply", False))  # fmt: skip
    except (OSError, ValueError):
        return False


def _move_legacy_youtube(s: Settings, profile_id: uuid.UUID) -> str | None:
    """data/youtube/{token.bin,channel.json} (one channel for the whole app) → the profile's
    folder. Returns the channel id if there was one."""
    old = s.data_dir / "youtube"
    new = youtube_dir(s, profile_id)
    channel_id = None
    for name in ("token.bin", "channel.json"):
        if (old / name).is_file():
            new.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old / name), str(new / name))
    if (new / "channel.json").is_file():
        try:
            channel_id = json.loads((new / "channel.json").read_text("utf-8")).get("id")
        except ValueError:
            channel_id = None
    (old / "settings.json").unlink(missing_ok=True)
    return channel_id


async def default_profile(session: AsyncSession, s: Settings) -> ChannelProfile:
    """The default profile; made on first use from the old global settings. If the app was
    already in use (there are projects) the profile counts as set up, else the setup wizard
    shows first."""
    p = await session.scalar(select(ChannelProfile).where(ChannelProfile.is_default.is_(True)))
    if p is not None:
        return p
    try:
        return await _make_default(session, s)
    except IntegrityError:  # another request made it at the same moment (one default: 0012)
        await session.rollback()
        p = await session.scalar(select(ChannelProfile).where(ChannelProfile.is_default.is_(True)))
        if p is None:
            raise
        return p


async def _make_default(session: AsyncSession, s: Settings) -> ChannelProfile:
    p = await session.scalar(select(ChannelProfile).order_by(ChannelProfile.created_at).limit(1))
    if p is not None:
        p.is_default = True
        await session.commit()
        return p
    used = await session.scalar(select(Project.id).limit(1)) is not None
    gl = s.glossary_path.read_text("utf-8") if s.glossary_path.is_file() else None
    p = ChannelProfile(
        id=uuid.uuid4(), name="Kênh của tôi", topic="cooking" if used else "other",
        description="Nấu món Nhật tại nhà, giới thiệu nguyên liệu Nhật" if used else "",
        language=(s.whisper_language or "vi"), extra_languages=["ja", "en"] if used else [],
        address_self="mình", address_viewer="bạn",
        style="thân mật, câu ngắn, nói việc đang làm và mẹo" if used else "thân mật, câu ngắn",
        avoid="", glossary_text=gl,
        youtube_defaults={"privacy": "private", "category_id": "26" if used else "22",
                          "tags": [], "made_for_kids": False if used else None},
        comment_rules=None, auto_reply=_legacy_auto_reply(s), is_default=True, setup_done=used,
    )  # fmt: skip
    session.add(p)
    await session.flush()
    p.youtube_channel_id = _move_legacy_youtube(s, p.id)
    await session.execute(update(Project).where(Project.profile_id.is_(None))
                          .values(profile_id=p.id))  # fmt: skip
    await session.execute(update(YouTubeComment).where(YouTubeComment.profile_id.is_(None))
                          .values(profile_id=p.id))  # fmt: skip
    await session.commit()
    return p


async def get(session: AsyncSession, s: Settings, profile_id: uuid.UUID | None) -> ChannelProfile:
    """The given profile, or the default one."""
    if profile_id is not None:
        p = await session.get(ChannelProfile, profile_id)
        if p is not None:
            return p
    return await default_profile(session, s)


async def for_project(
    session: AsyncSession, s: Settings, project_id: uuid.UUID | None
) -> ChannelProfile:
    """The profile of a project (projects without one get the default)."""
    if project_id is not None:
        project = await session.get(Project, project_id)
        if project is not None and project.profile_id is not None:
            p = await session.get(ChannelProfile, project.profile_id)
            if p is not None:
                return p
    return await default_profile(session, s)


def glossary_text(p: ChannelProfile) -> tuple[str, bool]:
    """(text, saved): the profile's glossary, or the built-in suggestion when not saved yet."""
    return (p.glossary_text, True) if p.glossary_text is not None else (DEFAULT_GLOSSARY, False)


def glossary(p: ChannelProfile) -> Glossary:
    return parse_glossary(p.glossary_text) if p.glossary_text is not None else Glossary()


def comment_rules(p: ChannelProfile) -> str:
    return p.comment_rules if p.comment_rules else rules_template()


def prompt(p: ChannelProfile) -> str:
    """The channel part of the assistant's role (P2): appended to agent/CLAUDE.md."""
    topic = TOPICS.get(p.topic, TOPICS["other"])["label"]
    lang = LANGUAGES.get(p.language, p.language)
    extra = ", ".join(LANGUAGES.get(x, x) for x in p.extra_languages) or "không"
    lines = [
        "## Hồ sơ kênh (của project đang làm, hoặc hồ sơ mặc định khi chưa mở project)",
        "",
        f"- Kênh: **{p.name}**. Chủ đề: {topic}." + (f" {p.description}" if p.description else ""),
        # tools that need a profile_id (comments, plan, library…): never a guess like "default"
        f"- `profile_id` của hồ sơ này: `{p.id}`. Tool nào cần `profile_id` thì dùng đúng giá trị "
        "này.",
        f"- Ngôn ngữ chính: {lang}; hay gặp thêm: {extra}. Trả lời người dùng bằng tiếng Việt.",
        f"- Khi viết lời cho kênh (phụ đề, lời đọc, tiêu đề, mô tả, trả lời bình luận): xưng "
        f'"{p.address_self}", gọi người xem là "{p.address_viewer}".',
    ]
    if p.style:
        lines.append(f"- Giọng văn: {p.style}.")
    if p.avoid:
        lines.append(f"- Tránh: {p.avoid}.")
    return "\n".join(lines) + "\n"

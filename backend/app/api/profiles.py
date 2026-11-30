"""Channel profiles (P1/P3, docs/channel-profiles-proposal.md)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.models import ChannelProfile, Project, Voice
from app.schemas.api import ProfileIn, ProfileOut, ProfilesMetaOut
from app.services import profiles

router = APIRouter(prefix="/api/profiles", tags=["profiles"])
Session = Annotated[AsyncSession, Depends(get_session)]


async def _out(session: AsyncSession, p: ChannelProfile) -> ProfileOut:
    q = select(func.count()).select_from(Project).where(Project.profile_id == p.id)
    n = await session.scalar(q)
    fields = {c: getattr(p, c) for c in ProfileOut.model_fields if hasattr(p, c)}
    fields |= {"comment_rules": profiles.comment_rules(p), "projects": int(n or 0)}
    return ProfileOut.model_validate(fields)


@router.get("/meta", response_model=ProfilesMetaOut)
async def meta(session: Session) -> ProfilesMetaOut:
    d = await profiles.default_profile(session, get_settings())
    q = select(ChannelProfile.id).where(ChannelProfile.setup_done.is_(True)).limit(1)
    done = await session.scalar(q)
    return ProfilesMetaOut(topics=profiles.TOPICS, languages=profiles.LANGUAGES,
                           setup_needed=done is None, default_profile_id=d.id)  # fmt: skip


@router.get("", response_model=list[ProfileOut])
async def list_profiles(session: Session) -> list[ProfileOut]:
    await profiles.default_profile(session, get_settings())
    rows = await session.scalars(select(ChannelProfile).order_by(ChannelProfile.created_at))
    return [await _out(session, p) for p in rows]


async def _get(session: AsyncSession, profile_id: uuid.UUID) -> ChannelProfile:
    p = await session.get(ChannelProfile, profile_id)
    if p is None:
        raise HTTPException(404, "profile not found")
    return p


@router.get("/{profile_id}", response_model=ProfileOut)
async def get_profile(profile_id: uuid.UUID, session: Session) -> ProfileOut:
    return await _out(session, await _get(session, profile_id))


async def _apply(session: AsyncSession, p: ChannelProfile, body: ProfileIn) -> None:
    data = body.model_dump(exclude_unset=True)
    if "topic" in data and data["topic"] not in profiles.TOPICS:
        raise HTTPException(422, f"unknown topic {data['topic']}")
    vid = data.get("default_voice_id")
    if vid and await session.get(Voice, vid) is None:
        raise HTTPException(404, "voice not found")
    for k, v in data.items():
        if k == "youtube_defaults" and body.youtube_defaults is not None:
            v = body.youtube_defaults.model_dump()
        if k == "comment_rules" and isinstance(v, str) and not v.strip():
            v = None  # empty: back to the default rules
        setattr(p, k, v)


@router.post("", response_model=ProfileOut, status_code=201)
async def create_profile(body: ProfileIn, session: Session) -> ProfileOut:
    """A new profile. Topic defaults (YouTube category) are filled in when not given."""
    await profiles.default_profile(session, get_settings())
    if not body.name:
        raise HTTPException(422, "name is required")
    topic = body.topic or "other"
    category = profiles.TOPICS.get(topic, profiles.TOPICS["other"])["category_id"]
    p = ChannelProfile(id=uuid.uuid4(), name=body.name, topic=topic, description="",
                       language="vi", extra_languages=[], address_self="mình",
                       address_viewer="bạn", style="", avoid="", glossary_text=None,
                       youtube_defaults={"privacy": "private", "tags": [], "made_for_kids": None,
                                         "category_id": category},
                       comment_rules=None, auto_reply=False, is_default=False,
                       setup_done=False)  # fmt: skip
    await _apply(session, p, body)
    session.add(p)
    await session.commit()
    await session.refresh(p)
    return await _out(session, p)


@router.patch("/{profile_id}", response_model=ProfileOut)
async def update_profile(profile_id: uuid.UUID, body: ProfileIn, session: Session) -> ProfileOut:
    p = await _get(session, profile_id)
    await _apply(session, p, body)
    await session.commit()
    await session.refresh(p)
    return await _out(session, p)


@router.post("/{profile_id}/default", response_model=ProfileOut)
async def make_default(profile_id: uuid.UUID, session: Session) -> ProfileOut:
    """The profile new projects get when none is chosen."""
    p = await _get(session, profile_id)
    for other in await session.scalars(select(ChannelProfile).where(ChannelProfile.is_default)):
        other.is_default = False
    await session.flush()  # unset first: at most one default at any moment (0012)
    p.is_default = True
    await session.commit()
    return await _out(session, p)


@router.delete("/{profile_id}", status_code=204)
async def delete_profile(profile_id: uuid.UUID, session: Session) -> None:
    """Only an unused, non-default profile without a connected channel."""
    p = await _get(session, profile_id)
    if p.is_default:
        raise HTTPException(409, "this is the default profile: make another one default first")
    if (await _out(session, p)).projects:
        raise HTTPException(409, "projects use this profile: move them to another one first")
    if p.youtube_channel_id:
        raise HTTPException(409, "a YouTube channel is connected: disconnect it first")
    await session.delete(p)
    await session.commit()


@router.get("/{profile_id}/prompt")
async def profile_prompt(profile_id: uuid.UUID, session: Session) -> dict[str, str]:
    """The channel part of the assistant's role for this profile (P2)."""
    return {"prompt": profiles.prompt(await _get(session, profile_id))}

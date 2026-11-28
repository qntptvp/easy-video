"""Narration: captions read aloud by text-to-speech, placed on a "Lời đọc" track (N2b).

Design: docs/narration-proposal.md. The spoken audio of each caption is an ordinary asset (a WAV,
hidden in the library) and an ordinary item on an audio track, anchored to the clip under the
caption, so it follows cuts. All items of one run are added in ONE timeline version (one undo).
`narration_lines` only remembers which text was read for which caption.

Pure planning here; the job (app.jobs.handlers.narrate) does the I/O.
"""

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from app.analysis.glossary import speak_text
from app.media.tts import PAD_MS
from app.schemas.operations import AddItem, AddTrack, DeleteItem, Operation
from app.schemas.timeline import Timeline, Track

TRACK_NAME = "Lời đọc"
TOLERANCE = 0.15  # up to 15% too long: read again squeezed into the room; more: not placed
MIN_FORCED_MS = 500

Fit = Literal["fit", "force", "too_long"]
Status = Literal["none", "ok", "stale", "too_long"]


@dataclass(frozen=True)
class Line:
    caption_id: str
    text: str  # the caption's text (what the viewer reads)
    speak: str  # what the voice says ("say" rules of the glossary applied)
    start_ms: int  # timeline time
    room_ms: int  # until the next caption / other item on the track / end of the main track


@dataclass(frozen=True)
class Placement:
    line: Line
    asset_id: str
    audio_ms: int
    item_id: str


def narration_track(tl: Timeline) -> Track | None:
    return next((t for t in tl.tracks if t.kind == "audio" and t.name == TRACK_NAME), None)


def lines_for(
    tl: Timeline,
    caption_ids: Iterable[str] | None,
    say: tuple[tuple[tuple[str, ...], str], ...] = (),
    replaced_items: Iterable[str] = (),
) -> list[Line]:
    """Lines to read: the given captions (None = all), in timeline order.

    The room of a line ends at the next caption's start, at the next item on the narration
    track that is not being replaced, or at the end of the main track; a line whose start is
    covered by such an item has no room (0).
    """
    wanted = None if caption_ids is None else set(caption_ids)
    end = tl.duration_ms
    starts = sorted(tl.caption_start_ms(c) for c in tl.captions.items)
    track = narration_track(tl)
    keep = set(replaced_items)
    others = [] if track is None else [
        (tl.item_start_ms(i), tl.item_start_ms(i) + i.duration_ms)
        for i in track.items if i.id not in keep
    ]  # fmt: skip
    out: list[Line] = []
    for c in tl.captions.items:
        if wanted is not None and c.id not in wanted:
            continue
        s = tl.caption_start_ms(c)
        room_end = min([end, *(x for x in starts if x > s), *(a for a, _ in others if a > s)])
        if any(a <= s < b for a, b in others):
            room_end = s
        out.append(Line(c.id, c.text, speak_text(c.text, say), s, max(0, room_end - s)))
    return sorted(out, key=lambda ln: ln.start_ms)


def fit(audio_ms: int, room_ms: int) -> Fit:
    """Does a reading of `audio_ms` fit its room? "force": read again with a fixed length."""
    if audio_ms <= room_ms:
        return "fit"
    if audio_ms <= room_ms * (1 + TOLERANCE) and room_ms - PAD_MS >= MIN_FORCED_MS:
        return "force"
    return "too_long"


def forced_ms(room_ms: int) -> int:
    """`duration` to ask the model for, so that reading + padding fills the room."""
    return room_ms - PAD_MS


def audio_key(model: str, voice: str, steps: int, speak: str, forced: int | None = None) -> str:
    """Same text, voice and settings → same audio (reused instead of read again)."""
    raw = "\x1f".join([model, voice, str(steps), speak, str(forced or "")])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def asset_id_for(key: str) -> str:
    return "ast_tts" + key[:24]


def build_ops(
    tl: Timeline, placements: list[Placement], remove_items: Iterable[str], new_track_id: str
) -> list[Operation]:
    """One batch: the narration track if missing, old readings out, new readings in."""
    track = narration_track(tl)
    ops: list[Operation] = []
    if track is None:
        ops.append(AddTrack(name=TRACK_NAME, kind="audio", track_id=new_track_id))
        track_id, present = new_track_id, set()
    else:
        track_id, present = track.id, {i.id for t in tl.tracks for i in t.items}
    ops += [DeleteItem(item_id=i) for i in dict.fromkeys(remove_items) if i in present]
    ops += [AddItem(track_id=track_id, asset_id=p.asset_id, at_ms=p.line.start_ms,
                    placement="anchored", item_id=p.item_id) for p in placements]  # fmt: skip
    return ops


@dataclass(frozen=True)
class Recorded:
    """What narration_lines remembers about one caption."""

    text: str
    item_id: str | None
    over_ms: int = 0


def statuses(tl: Timeline, recorded: Mapping[str, Recorded]) -> dict[str, Status]:
    """Per caption: "none" (never read, or its audio was removed), "ok", "stale" (the caption's
    text changed since), "too_long" (the reading did not fit, nothing placed)."""
    items = {i.id for t in tl.tracks for i in t.items}
    out: dict[str, Status] = {}
    for c in tl.captions.items:
        r = recorded.get(c.id)
        if r is None:
            out[c.id] = "none"
        elif r.text != c.text:
            out[c.id] = "stale"
        elif r.item_id is None:
            out[c.id] = "too_long" if r.over_ms > 0 else "none"
        else:
            out[c.id] = "ok" if r.item_id in items else "none"
    return out

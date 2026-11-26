"""Planners: pure functions that turn analysis data into a list of ordinary operations.

They never change a timeline themselves. The resulting ops go through the same
apply/version/undo path as manual edits (CLAUDE.md §4.2), so an automatic edit is
fully visible in the history and undoable in one step.
"""

from collections.abc import Mapping, Sequence

from app.schemas.analysis import SilenceRule
from app.schemas.operations import CutRange
from app.schemas.timeline import Timeline

Segments = Sequence[tuple[int, int]]


def _silences_in(in_ms: int, out_ms: int, speech: Segments) -> list[tuple[int, int, bool, bool]]:
    """Silent sub-ranges of [in_ms, out_ms) as (start, end, speech_before, speech_after)."""
    gaps: list[tuple[int, int, bool, bool]] = []
    cursor = in_ms
    had_speech = False
    for s, e in speech:
        if e <= in_ms:
            continue
        if s >= out_ms:
            break
        s, e = max(s, in_ms), min(e, out_ms)
        if s > cursor:
            gaps.append((cursor, s, had_speech, True))
        cursor = max(cursor, e)
        had_speech = True
    if cursor < out_ms:
        gaps.append((cursor, out_ms, had_speech, False))
    return gaps


def plan_silence_cuts(
    tl: Timeline,
    speech_by_asset: Mapping[str, Segments],
    rule: SilenceRule,
) -> list[CutRange]:
    """Cut ranges (timeline ms) removing pauses >= rule.min_silence_ms.

    `rule.padding_ms` of silence is kept next to speech (not at clip edges that have
    no speech on that side). A clip that falls entirely inside a pause is removed.
    Clips are never touched when their asset has no audio stream, or contains no speech
    at all (silent track, music, ambient b-roll): those are not talking footage.
    Returned in DESCENDING order so they can be applied one after another without
    shifting the positions of the remaining ranges.

    Raises KeyError if an asset WITH audio has no speech analysis.
    """
    min_ms = tl.output.fps.min_clip_ms
    ranges: list[CutRange] = []
    for p in tl.placed():
        c = p.clip
        if not tl.assets[c.asset_id].has_audio:
            continue
        speech = speech_by_asset[c.asset_id]
        if not speech:
            continue
        for a, b, before, after in _silences_in(c.in_ms, c.out_ms, speech):
            if b - a < rule.min_silence_ms:
                continue
            cut_a = a + (rule.padding_ms if before else 0)
            cut_b = b - (rule.padding_ms if after else 0)
            if cut_b - cut_a < min_ms:
                continue
            start = p.start_ms + (cut_a - c.in_ms)
            end = p.start_ms + (cut_b - c.in_ms)
            ranges.append(CutRange(start_ms=start, end_ms=end))
    ranges.sort(key=lambda r: r.start_ms, reverse=True)
    return ranges

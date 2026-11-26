"""Planners: pure functions that turn analysis data into a list of ordinary operations.

They never change a timeline themselves. The resulting ops go through the same
apply/version/undo path as manual edits (CLAUDE.md §4.2), so an automatic edit is
fully visible in the history and undoable in one step.
"""

from collections.abc import Mapping, Sequence

from app.schemas.analysis import FillerRule, SilenceRule, TranscriptAnalysis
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


def norm_word(text: str) -> str:
    return text.strip().strip(".,!?…;:\"'()-–—").lower()


def plan_filler_cuts(
    tl: Timeline,
    transcript_by_asset: Mapping[str, TranscriptAnalysis],
    rule: FillerRule,
) -> list[CutRange]:
    """Cut ranges (timeline ms) removing filler words ("ừ", "ờ"...) found in the transcripts.

    Only words whose midpoint is still on the timeline count. Each cut is the word plus
    `rule.padding_ms` on both sides, never reaching into the neighbouring words. Cuts closer
    than two frames are merged (no sub-frame slivers left between them). Assets without a
    transcript entry are skipped. Returned in DESCENDING order (see plan_silence_cuts).
    """
    fillers = {norm_word(w) for w in rule.words}
    min_ms = tl.output.fps.min_clip_ms
    ranges: list[CutRange] = []
    for p in tl.placed():
        c = p.clip
        tr = transcript_by_asset.get(c.asset_id)
        if tr is None:
            continue
        words = [w for seg in tr.segments for w in seg.words]
        words.sort(key=lambda w: w.start_ms)
        cuts: list[tuple[int, int]] = []
        for i, w in enumerate(words):
            mid = (w.start_ms + w.end_ms) // 2
            if not (c.in_ms <= mid < c.out_ms) or norm_word(w.text) not in fillers:
                continue
            lo = words[i - 1].end_ms if i > 0 else 0
            hi = words[i + 1].start_ms if i + 1 < len(words) else c.out_ms
            a = max(c.in_ms, min(w.start_ms, max(lo, w.start_ms - rule.padding_ms)))
            b = min(c.out_ms, max(w.end_ms, min(hi, w.end_ms + rule.padding_ms)))
            if cuts and a - cuts[-1][1] < 2 * min_ms:
                cuts[-1] = (cuts[-1][0], max(cuts[-1][1], b))
            elif b > a:
                cuts.append((a, b))
        for a, b in cuts:
            if b - a >= min_ms:
                ranges.append(
                    CutRange(start_ms=p.start_ms + a - c.in_ms, end_ms=p.start_ms + b - c.in_ms)
                )
    ranges.sort(key=lambda r: r.start_ms, reverse=True)
    return ranges

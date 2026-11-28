"""Planners: pure functions that turn analysis data into a list of ordinary operations.

They never change a timeline themselves. The resulting ops go through the same
apply/version/undo path as manual edits (CLAUDE.md §4.2), so an automatic edit is
fully visible in the history and undoable in one step.
"""

from collections.abc import Mapping, Sequence
from itertools import pairwise

from app.schemas.analysis import (
    CaptionRule,
    FillerRule,
    SceneAnalysis,
    SilenceRule,
    TimelineScene,
    TranscriptAnalysis,
    TranscriptLine,
)
from app.schemas.operations import (
    AddCaption,
    ClearCaptions,
    CutRange,
    InsertClip,
    Operation,
    SetCaptionTrack,
)
from app.schemas.timeline import CaptionWord, Timeline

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


def speech_with_words(speech: Segments, transcript: TranscriptAnalysis | None) -> Segments:
    """VAD speech segments widened by the transcript's word timings (union, sorted).

    Silero VAD often marks speech as starting a little late (first syllable soft); words from
    the transcript fill that in, so a silence cut never removes the start or end of a word.
    """
    if transcript is None:
        return speech
    spans = sorted(
        [*speech, *((w.start_ms, w.end_ms) for seg in transcript.segments for w in seg.words)]
    )
    out: list[tuple[int, int]] = []
    for s, e in spans:
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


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


def plan_captions_from_transcript(
    tl: Timeline,
    transcript_by_asset: Mapping[str, TranscriptAnalysis],
    rule: CaptionRule,
) -> list[Operation]:
    """Captions for the words still on the timeline: [clear_captions] + add_caption ops.

    Words are taken in timeline order (a word counts when its midpoint is inside a clip).
    A caption ends at a pause >= rule.gap_ms, after a sentence end (. ? ! …), before it would
    exceed rule.max_chars / rule.max_ms, and wherever the source jumps (a cut). Short
    captions are held up to rule.min_ms when the next one leaves room. Each caption keeps
    its word timings, so later cuts can remove words from it.
    """
    words: list[tuple[int, int, str, bool]] = []  # (start, end, text, source jumps before)
    prev = None
    for p in tl.placed():
        c = p.clip
        jump = prev is not None and (prev.asset_id != c.asset_id or prev.out_ms != c.in_ms)
        prev = c
        tr = transcript_by_asset.get(c.asset_id)
        if tr is None:
            continue
        first = True
        for seg in tr.segments:
            for w in seg.words:
                text = w.text.strip()
                mid = (w.start_ms + w.end_ms) // 2
                if not text or not (c.in_ms <= mid < c.out_ms):
                    continue
                s = p.start_ms + max(w.start_ms, c.in_ms) - c.in_ms
                e = p.start_ms + min(w.end_ms, c.out_ms) - c.in_ms
                words.append((s, max(e, s + 1), text, jump and first))
                first = False

    groups: list[list[tuple[int, int, str, bool]]] = []
    for wd in words:
        cur = groups[-1] if groups else None
        if cur is not None:
            chars = sum(len(x[2]) + 1 for x in cur) + len(wd[2])
            last = cur[-1]
            if not (
                wd[3]
                or wd[0] - last[1] >= rule.gap_ms
                or last[2][-1] in ".?!…"
                or chars > rule.max_chars
                or wd[1] - cur[0][0] > rule.max_ms
            ):
                cur.append(wd)
                continue
        groups.append([wd])

    total = tl.duration_ms
    ops: list[Operation] = [ClearCaptions()] if tl.captions.items else []
    k = 0
    while k < len(groups):
        g = groups[k]
        start, end = g[0][0], g[-1][1]
        limit = groups[k + 1][0][0] if k + 1 < len(groups) else total
        if limit <= start:
            # Whisper sometimes reports overlapping (or zero-length, duplicated) words, so the
            # next caption can start no later than this one: merge the two instead
            groups[k + 1] = sorted([*g, *groups[k + 1]])
            k += 1
            continue
        # hold short captions up to min_ms, but never past the next caption (no overlaps)
        end = min(max(end, start + rule.min_ms), limit, total)
        k += 1
        if end <= start:
            continue
        cw = tuple(
            CaptionWord(offset_ms=s - start, duration_ms=max(1, min(e, end) - s), text=t)
            for s, e, t, _ in sorted(g)
            if s < end
        )
        text = " ".join(x[2] for x in g)[:500]
        ops.append(AddCaption(at_ms=start, duration_ms=end - start, text=text, words=cw))
    return ops


# ------------------------------------------------------------------ short from a range

SHORT_CAPTION_SIZE = 64  # vertical video: bigger captions...
SHORT_CAPTION_MARGIN = 320  # ...placed above the platform's buttons and description


def plan_short(tl: Timeline, start_ms: int, end_ms: int) -> list[Operation]:
    """Operations that rebuild timeline range [start_ms, end_ms) in a NEW (empty) project:
    its main-track clips (with their volume and frame) and the captions inside the range
    (shortened, words outside dropped) restyled for vertical video. Secondary tracks (music,
    b-roll) are not copied. Raises ValueError for an empty or out-of-range range."""
    if not 0 <= start_ms < end_ms <= tl.duration_ms:
        raise ValueError(f"range {start_ms}..{end_ms} ms is not inside the timeline")
    min_ms = tl.output.fps.min_clip_ms
    ops: list[Operation] = []
    for p in tl.placed():
        a, b = max(start_ms, p.start_ms), min(end_ms, p.end_ms)
        if b - a < min_ms:
            continue
        c = p.clip
        ops.append(InsertClip(asset_id=c.asset_id, in_ms=c.in_ms + a - p.start_ms,
                              out_ms=c.in_ms + b - p.start_ms, volume_db=c.volume_db,
                              frame_x=c.frame_x))  # fmt: skip
    if not ops:
        raise ValueError("the range is shorter than one frame")
    for cap in tl.captions.items:
        s = tl.caption_start_ms(cap)
        e = s + cap.duration_ms
        a, b = max(s, start_ms), min(e, end_ms)
        if b <= a:
            continue
        words = tuple(
            CaptionWord(offset_ms=max(s + w.offset_ms, a) - a,
                        duration_ms=max(1, min(s + w.offset_ms + w.duration_ms, b)
                                        - max(s + w.offset_ms, a)), text=w.text)
            for w in cap.words
            if a <= s + w.offset_ms + w.duration_ms // 2 < b
        )  # fmt: skip
        if cap.words and not words:
            continue
        text = " ".join(w.text.strip() for w in words) if len(words) != len(cap.words) else cap.text
        ops.append(AddCaption(at_ms=a - start_ms, duration_ms=b - a, text=text or cap.text,
                              words=words))  # fmt: skip
    style = tl.captions.style.model_copy(
        update={"size": SHORT_CAPTION_SIZE, "margin_v": SHORT_CAPTION_MARGIN, "position": "bottom"}
    )
    ops.append(SetCaptionTrack(style=style, muted=tl.captions.muted))
    return ops


def timeline_transcript(
    tl: Timeline, transcript_by_asset: Mapping[str, TranscriptAnalysis], low_prob: float = 0.5
) -> list[TranscriptLine]:
    """What is said on the timeline, in TIMELINE time: one line per transcript segment and clip.

    Only words whose midpoint is still on the timeline count (same rule as the filler cut), so
    cut-away words are gone. `unsure` lists words Whisper was not confident about (prob below
    `low_prob`): likely mis-heard, worth checking against the context. Sorted by start.
    """
    lines: list[TranscriptLine] = []
    for p in tl.placed():
        c = p.clip
        tr = transcript_by_asset.get(c.asset_id)
        if tr is None:
            continue
        for seg in tr.segments:
            ws = [w for w in seg.words if c.in_ms <= (w.start_ms + w.end_ms) // 2 < c.out_ms]
            ws = [w for w in ws if w.text.strip()]
            if not ws:
                continue

            start = p.start_ms + max(ws[0].start_ms, c.in_ms) - c.in_ms
            end = p.start_ms + min(ws[-1].end_ms, c.out_ms) - c.in_ms
            lines.append(TranscriptLine(
                start_ms=start, end_ms=max(end, start + 1),
                clip_id=c.id, text=" ".join(w.text.strip() for w in ws),
                unsure=[w.text.strip() for w in ws if w.prob < low_prob],
            ))  # fmt: skip
    lines.sort(key=lambda x: (x.start_ms, x.end_ms))
    return lines


def timeline_scenes(
    tl: Timeline, scenes_by_asset: Mapping[str, SceneAnalysis], min_ms: int = 1000
) -> list[TimelineScene]:
    """The shots on the timeline's main track, in TIMELINE time, in order.

    Each video clip is split at the scene changes of its asset that fall inside it; a clip
    boundary is always a boundary too. Shots shorter than `min_ms` (flashes, fades) are merged
    into the previous shot of the same clip. Clips without a picture are left out; a clip
    whose asset has no scene analysis is one shot.
    """
    out: list[TimelineScene] = []
    for p in tl.placed():
        c = p.clip
        if not tl.assets[c.asset_id].has_video:
            continue
        sa = scenes_by_asset.get(c.asset_id)
        cuts = sorted({p.start_ms + t - c.in_ms for t in (sa.cuts_ms if sa else ())
                       if c.in_ms < t < c.out_ms})  # fmt: skip
        bounds = [p.start_ms]
        for t in cuts:
            if t - bounds[-1] >= min_ms and p.end_ms - t >= min_ms:
                bounds.append(t)
        bounds.append(p.end_ms)
        out += [TimelineScene(start_ms=a, end_ms=b, clip_id=c.id, asset_id=c.asset_id)
                for a, b in pairwise(bounds)]  # fmt: skip
    return out

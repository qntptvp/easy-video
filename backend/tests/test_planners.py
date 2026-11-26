"""Silence-cut planner (pure) — including that its output applies cleanly."""

import pytest
from pydantic import ValidationError

from app.operations import OpContext, apply_operations
from app.operations.context import sequential_ids
from app.operations.planners import plan_silence_cuts
from app.schemas.analysis import SilenceRule, SpeechAnalysis
from app.schemas.timeline import AssetRef, Clip, MainTrack, Timeline

A = "ast_AAAA"
B = "ast_BBBB"
REF = AssetRef(duration_ms=20_000, has_video=True, has_audio=True)


def tl(*clips: tuple[str, int, int]) -> Timeline:
    return Timeline(
        assets={a: REF for a, _, _ in clips},
        main=MainTrack(clips=tuple(
            Clip(id=f"clp_{i:04d}", asset_id=a, in_ms=s, out_ms=e)
            for i, (a, s, e) in enumerate(clips)
        )),
    )  # fmt: skip


RULE = SilenceRule(min_silence_ms=500, padding_ms=100)
# speech 1000-3000, 4000-5000 (gap 1000), 5300-8000 (gap 300: kept), 12000-13000
SPEECH = {A: [(1000, 3000), (4000, 5000), (5300, 8000), (12_000, 13_000)]}


def spans(t: Timeline) -> list[tuple[int, int]]:
    return [(c.in_ms, c.out_ms) for c in t.main.clips]


def test_basic_plan_and_apply() -> None:
    t = tl((A, 0, 14_000))
    ranges = plan_silence_cuts(t, SPEECH, RULE)
    assert [(r.start_ms, r.end_ms) for r in ranges] == [
        (13_100, 14_000),  # trailing silence: padding only after speech
        (8100, 11_900),
        (3100, 3900),
        (0, 900),  # leading silence: padding only before speech
    ]
    out = apply_operations(t, ranges, OpContext(new_id=sequential_ids()))
    assert spans(out) == [(900, 3100), (3900, 8100), (11_900, 13_100)]
    assert out.duration_ms == 2200 + 4200 + 1200


def test_short_pauses_are_kept() -> None:
    t = tl((A, 4000, 8000))  # contains only the 300 ms pause
    assert plan_silence_cuts(t, SPEECH, RULE) == []


def test_clip_offsets_and_multiple_clips() -> None:
    # second clip starts at timeline 2000; its silence 8000-12000 maps to 2000+(8100-7000)...
    t = tl((A, 1000, 3000), (A, 7000, 12_500))
    ranges = plan_silence_cuts(t, SPEECH, RULE)
    assert [(r.start_ms, r.end_ms) for r in ranges] == [(3100, 6900)]
    out = apply_operations(t, ranges, OpContext(new_id=sequential_ids()))
    assert spans(out) == [(1000, 3000), (7000, 8100), (11_900, 12_500)]


def test_clip_inside_a_pause_is_removed() -> None:
    t = tl((A, 8200, 11_800), (A, 1000, 3000))  # first clip lies entirely in a pause
    out = apply_operations(
        t, plan_silence_cuts(t, SPEECH, RULE), OpContext(new_id=sequential_ids())
    )
    assert spans(out) == [(1000, 3000)]


def test_asset_without_any_speech_is_untouched() -> None:
    # e.g. camera with the mic off (digital silence), music or ambient b-roll
    t = tl((B, 0, 2000), (A, 1000, 3000))
    assert plan_silence_cuts(t, {A: SPEECH[A], B: []}, RULE) == []


def test_missing_analysis_raises() -> None:
    with pytest.raises(KeyError):
        plan_silence_cuts(tl((B, 0, 1000)), SPEECH, RULE)


def test_rule_validation() -> None:
    with pytest.raises(ValidationError):
        SilenceRule(min_silence_ms=300, padding_ms=150)  # padding eats the whole pause
    with pytest.raises(ValidationError):
        SilenceRule(min_silence_ms=50)


def test_speech_analysis_validation() -> None:
    SpeechAnalysis(duration_ms=1000, segments=[(0, 100), (200, 1000)])
    with pytest.raises(ValidationError):
        SpeechAnalysis(duration_ms=1000, segments=[(200, 300), (100, 150)])
    with pytest.raises(ValidationError):
        SpeechAnalysis(duration_ms=1000, segments=[(900, 1100)])


def test_clips_without_audio_are_untouched() -> None:
    silent_broll = AssetRef(duration_ms=5000, has_video=True, has_audio=False)
    t = Timeline(
        assets={A: REF, B: silent_broll},
        main=MainTrack(clips=(
            Clip(id="clp_0001", asset_id=B, in_ms=0, out_ms=5000),
            Clip(id="clp_0002", asset_id=A, in_ms=0, out_ms=3000),
        )),
    )  # fmt: skip
    ranges = plan_silence_cuts(t, SPEECH, RULE)  # no entry for B needed
    assert [(r.start_ms, r.end_ms) for r in ranges] == [(5000, 5900)]  # only A's leading pause

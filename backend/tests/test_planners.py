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


# ------------------------------------------------------------------ filler cut

from app.operations.planners import plan_filler_cuts  # noqa: E402
from app.schemas.analysis import FillerRule, TranscriptAnalysis  # noqa: E402


def _tr(words: list[tuple[int, int, str]]) -> TranscriptAnalysis:
    return TranscriptAnalysis.model_validate({
        "duration_ms": 20_000, "language": "vi",
        "segments": [{"start_ms": words[0][0], "end_ms": words[-1][1], "text": "x",
                      "words": [{"start_ms": s, "end_ms": e, "text": f" {t}", "prob": 0.9}
                                for s, e, t in words]}],
    })  # fmt: skip


WORDS = [(1000, 1400, "Xin"), (1400, 1800, "chào"), (2500, 2800, "ừm,"), (2900, 3300, "hôm"),
         (3300, 3600, "nay"), (3600, 3800, "à"), (5000, 5200, "Ờ"), (5200, 5400, "ờ"),
         (5500, 5900, "ăn")]  # fmt: skip


def test_filler_plan_and_apply() -> None:
    t = tl((A, 0, 10_000))
    ranges = plan_filler_cuts(t, {A: _tr(WORDS)}, FillerRule(padding_ms=40))
    # "ừm," ± 40 ms; "Ờ ờ" merged; "à" is not in the default list (real particle)
    assert [(r.start_ms, r.end_ms) for r in ranges] == [(4960, 5440), (2460, 2840)]
    out = apply_operations(t, ranges, OpContext(new_id=sequential_ids()))
    assert out.duration_ms == 10_000 - 480 - 380


def test_filler_padding_never_reaches_neighbours() -> None:
    t = tl((A, 0, 10_000))
    ranges = plan_filler_cuts(t, {A: _tr(WORDS)}, FillerRule(padding_ms=300))
    # ừm: prev word ends 1800 (pad would reach 2200 → ok), next starts 2900 → capped
    assert (2200, 2900) in [(r.start_ms, r.end_ms) for r in ranges]
    # Ờ ờ: prev "à" ends 3800, next "ăn" starts 5500
    assert (4700, 5500) in [(r.start_ms, r.end_ms) for r in ranges]


def test_filler_only_words_still_on_timeline_and_in_timeline_time() -> None:
    # clip covers source 2000..6000 only, placed after a 1000 ms clip of another asset
    t = tl((B, 0, 1000), (A, 2000, 6000))
    ranges = plan_filler_cuts(t, {A: _tr(WORDS)}, FillerRule(words=["ừm"], padding_ms=0))
    assert [(r.start_ms, r.end_ms) for r in ranges] == [(1500, 1800)]  # 1000 + (2500-2000)
    assert plan_filler_cuts(t, {}, FillerRule()) == []  # no transcript: untouched


def test_filler_rule_validation() -> None:
    with pytest.raises(ValidationError):
        FillerRule(words=[])
    with pytest.raises(ValidationError):
        FillerRule(padding_ms=-1)


def test_silence_cut_never_cuts_into_transcribed_words() -> None:
    from app.operations.planners import speech_with_words

    # VAD says speech 1000..3000, but the transcript's first word starts at 850 and the last
    # one ends at 3080: those soft edges must stay
    tr = _tr([(850, 1200, "Xin"), (1200, 2900, "chào"), (2900, 3080, "nhé")])
    speech = speech_with_words([(1000, 3000), (6000, 7000)], tr)
    assert speech == [(850, 3080), (6000, 7000)]
    assert speech_with_words([(1, 2)], None) == [(1, 2)]
    t = tl((A, 0, 8000))
    ranges = plan_silence_cuts(t, {A: speech}, SilenceRule(min_silence_ms=500, padding_ms=100))
    assert [(r.start_ms, r.end_ms) for r in ranges] == [(7100, 8000), (3180, 5900), (0, 750)]

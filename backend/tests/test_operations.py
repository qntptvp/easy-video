"""Unit tests for every timeline operation, including invalid parameters (CLAUDE.md §10)."""

import pytest
from pydantic import ValidationError

from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.operations.context import sequential_ids
from app.schemas.operations import (
    CutRange,
    DeleteClip,
    InsertClip,
    MoveClip,
    OperationBatch,
    SetOutput,
    SplitClip,
    TrimClip,
)
from app.schemas.timeline import (
    SCHEMA_VERSION,
    AssetRef,
    Clip,
    MainTrack,
    Rational,
    Timeline,
    empty_timeline,
)

A = "ast_AAAA"
B = "ast_BBBB"
ASSET_A = AssetRef(
    duration_ms=10_000,
    has_video=True,
    has_audio=True,
    width=1920,
    height=1080,
    fps=Rational(num=30, den=1),
)
ASSET_B = AssetRef(duration_ms=5_000, has_video=True, has_audio=False)


def ctx() -> OpContext:
    return OpContext(assets={A: ASSET_A, B: ASSET_B}, new_id=sequential_ids())


def tl3() -> Timeline:
    """A[0..4000] + B[1000..3000] + A[6000..9000]  → 4000 + 2000 + 3000 = 9000 ms."""
    return Timeline(
        assets={A: ASSET_A, B: ASSET_B},
        main=MainTrack(
            clips=(
                Clip(id="clp_one1", asset_id=A, in_ms=0, out_ms=4000),
                Clip(id="clp_two2", asset_id=B, in_ms=1000, out_ms=3000),
                Clip(id="clp_thr3", asset_id=A, in_ms=6000, out_ms=9000),
            )
        ),
    )


def spans(tl: Timeline) -> list[tuple[str, int, int]]:
    return [(c.asset_id, c.in_ms, c.out_ms) for c in tl.main.clips]


def expect_error(code: str, tl: Timeline, op: object) -> OperationError:
    with pytest.raises(OperationError) as ei:
        apply_operation(tl, op, ctx())  # type: ignore[arg-type]
    assert ei.value.code == code, ei.value.message
    return ei.value


# ------------------------------------------------------------------ schema


class TestTimelineSchema:
    def test_empty_timeline_is_valid(self) -> None:
        tl = empty_timeline()
        assert tl.duration_ms == 0
        assert tl.output.width == 1920

    def test_positions_are_derived(self) -> None:
        placed = list(tl3().placed())
        assert [(p.start_ms, p.end_ms) for p in placed] == [(0, 4000), (4000, 6000), (6000, 9000)]

    def test_rejects_unknown_asset(self) -> None:
        with pytest.raises(ValidationError):
            Timeline(main=MainTrack(clips=(Clip(id="clp_x123", asset_id=A, in_ms=0, out_ms=100),)))

    def test_rejects_unused_asset(self) -> None:
        with pytest.raises(ValidationError):
            Timeline(assets={A: ASSET_A})

    def test_rejects_clip_past_asset_end(self) -> None:
        with pytest.raises(ValidationError):
            Timeline(
                assets={A: ASSET_A},
                main=MainTrack(clips=(Clip(id="clp_x123", asset_id=A, in_ms=0, out_ms=10_001),)),
            )

    def test_rejects_duplicate_ids(self) -> None:
        c = Clip(id="clp_x123", asset_id=A, in_ms=0, out_ms=100)
        with pytest.raises(ValidationError):
            Timeline(assets={A: ASSET_A}, main=MainTrack(clips=(c, c)))

    def test_rejects_sub_frame_clip(self) -> None:
        with pytest.raises(ValidationError):
            Timeline(
                assets={A: ASSET_A},
                main=MainTrack(clips=(Clip(id="clp_x123", asset_id=A, in_ms=0, out_ms=20),)),
            )

    def test_rejects_extra_fields(self) -> None:
        with pytest.raises(ValidationError):
            Timeline.model_validate({"schema_version": 2, "speed": 2})

    def test_rejects_future_schema_version(self) -> None:
        with pytest.raises(ValidationError):
            Timeline.model_validate({"schema_version": SCHEMA_VERSION + 1})

    def test_min_clip_ms_ntsc(self) -> None:
        assert Rational(num=30000, den=1001).min_clip_ms == 34
        assert Rational(num=25, den=1).min_clip_ms == 40

    def test_json_roundtrip(self) -> None:
        tl = tl3()
        assert Timeline.model_validate_json(tl.model_dump_json()) == tl


# ------------------------------------------------------------------ insert_clip


class TestInsertClip:
    def test_append_full_asset_to_empty(self) -> None:
        tl = apply_operation(empty_timeline(), InsertClip(asset_id=A), ctx())
        assert spans(tl) == [(A, 0, 10_000)]
        assert tl.assets == {A: ASSET_A}

    def test_insert_at_boundary(self) -> None:
        tl = apply_operation(tl3(), InsertClip(asset_id=B, in_ms=0, out_ms=500, at_ms=4000), ctx())
        assert spans(tl)[1] == (B, 0, 500)
        assert tl.duration_ms == 9500

    def test_insert_at_start(self) -> None:
        tl = apply_operation(tl3(), InsertClip(asset_id=B, out_ms=100, at_ms=0), ctx())
        assert spans(tl)[0] == (B, 0, 100)

    def test_insert_inside_clip_splits_it(self) -> None:
        tl = apply_operation(tl3(), InsertClip(asset_id=B, in_ms=0, out_ms=500, at_ms=1000), ctx())
        assert spans(tl)[:3] == [(A, 0, 1000), (B, 0, 500), (A, 1000, 4000)]
        assert tl.main.clips[0].id == "clp_one1"

    def test_unknown_asset(self) -> None:
        expect_error("asset_not_found", tl3(), InsertClip(asset_id="ast_ZZZZ"))

    def test_source_range_past_end(self) -> None:
        expect_error("range_out_of_bounds", tl3(), InsertClip(asset_id=A, in_ms=0, out_ms=10_001))

    def test_inverted_source_range(self) -> None:
        expect_error("range_out_of_bounds", tl3(), InsertClip(asset_id=A, in_ms=500, out_ms=400))

    def test_at_past_end(self) -> None:
        expect_error("range_out_of_bounds", tl3(), InsertClip(asset_id=A, at_ms=9001))

    def test_too_short(self) -> None:
        expect_error("clip_too_short", tl3(), InsertClip(asset_id=A, in_ms=0, out_ms=10))

    def test_split_too_close_to_edge(self) -> None:
        expect_error("clip_too_short", tl3(), InsertClip(asset_id=B, out_ms=500, at_ms=10))

    def test_schema_rejects_negative(self) -> None:
        with pytest.raises(ValidationError):
            InsertClip(asset_id=A, in_ms=-1)

    def test_schema_rejects_bad_asset_id(self) -> None:
        with pytest.raises(ValidationError):
            InsertClip(asset_id="../etc/passwd")


# ------------------------------------------------------------------ cut_range


class TestCutRange:
    def test_cut_inside_one_clip(self) -> None:
        tl = apply_operation(tl3(), CutRange(start_ms=1000, end_ms=2000), ctx())
        assert spans(tl) == [(A, 0, 1000), (A, 2000, 4000), (B, 1000, 3000), (A, 6000, 9000)]
        assert tl.duration_ms == 8000
        ids = [c.id for c in tl.main.clips]
        assert ids[0] == "clp_one1" and ids[1] != "clp_one1"
        assert len(set(ids)) == 4

    def test_cut_across_clips(self) -> None:
        tl = apply_operation(tl3(), CutRange(start_ms=3000, end_ms=7000), ctx())
        assert spans(tl) == [(A, 0, 3000), (A, 7000, 9000)]
        assert B not in tl.assets  # unused asset pruned

    def test_cut_exact_clip(self) -> None:
        tl = apply_operation(tl3(), CutRange(start_ms=4000, end_ms=6000), ctx())
        assert spans(tl) == [(A, 0, 4000), (A, 6000, 9000)]

    def test_cut_head_keeps_id(self) -> None:
        tl = apply_operation(tl3(), CutRange(start_ms=0, end_ms=500), ctx())
        assert tl.main.clips[0].id == "clp_one1"
        assert spans(tl)[0] == (A, 500, 4000)

    def test_cut_everything(self) -> None:
        tl = apply_operation(tl3(), CutRange(start_ms=0, end_ms=9000), ctx())
        assert tl.main.clips == () and tl.assets == {}

    def test_sub_frame_sliver_is_dropped(self) -> None:
        tl = apply_operation(tl3(), CutRange(start_ms=10, end_ms=4000), ctx())
        assert spans(tl)[0] == (B, 1000, 3000)

    def test_past_end(self) -> None:
        expect_error("range_out_of_bounds", tl3(), CutRange(start_ms=8000, end_ms=9001))

    def test_on_empty_timeline(self) -> None:
        expect_error("range_out_of_bounds", empty_timeline(), CutRange(start_ms=0, end_ms=1))

    def test_schema_rejects_inverted(self) -> None:
        with pytest.raises(ValidationError):
            CutRange(start_ms=500, end_ms=500)


# ------------------------------------------------------------------ split_clip


class TestSplitClip:
    def test_split(self) -> None:
        tl = apply_operation(tl3(), SplitClip(at_ms=5000), ctx())
        assert spans(tl) == [(A, 0, 4000), (B, 1000, 2000), (B, 2000, 3000), (A, 6000, 9000)]
        assert tl.main.clips[1].id == "clp_two2"
        assert tl.duration_ms == 9000

    def test_on_boundary(self) -> None:
        expect_error("not_inside_clip", tl3(), SplitClip(at_ms=4000))

    def test_at_end(self) -> None:
        expect_error("range_out_of_bounds", tl3(), SplitClip(at_ms=9000))

    def test_too_close_to_edge(self) -> None:
        expect_error("clip_too_short", tl3(), SplitClip(at_ms=4010))

    def test_schema_rejects_zero(self) -> None:
        with pytest.raises(ValidationError):
            SplitClip(at_ms=0)


# ------------------------------------------------------------------ delete_clip


class TestDeleteClip:
    def test_delete_middle(self) -> None:
        tl = apply_operation(tl3(), DeleteClip(clip_id="clp_two2"), ctx())
        assert spans(tl) == [(A, 0, 4000), (A, 6000, 9000)]
        assert B not in tl.assets

    def test_unknown(self) -> None:
        expect_error("clip_not_found", tl3(), DeleteClip(clip_id="clp_nope"))

    def test_schema_rejects_bad_id(self) -> None:
        with pytest.raises(ValidationError):
            DeleteClip(clip_id="nope")


# ------------------------------------------------------------------ move_clip


class TestMoveClip:
    def test_move_to_front(self) -> None:
        tl = apply_operation(tl3(), MoveClip(clip_id="clp_thr3", to_index=0), ctx())
        assert [c.id for c in tl.main.clips] == ["clp_thr3", "clp_one1", "clp_two2"]

    def test_move_to_end(self) -> None:
        tl = apply_operation(tl3(), MoveClip(clip_id="clp_one1", to_index=2), ctx())
        assert [c.id for c in tl.main.clips] == ["clp_two2", "clp_thr3", "clp_one1"]

    def test_same_index(self) -> None:
        expect_error("no_op", tl3(), MoveClip(clip_id="clp_one1", to_index=0))

    def test_out_of_range(self) -> None:
        expect_error("index_out_of_bounds", tl3(), MoveClip(clip_id="clp_one1", to_index=3))

    def test_unknown(self) -> None:
        expect_error("clip_not_found", tl3(), MoveClip(clip_id="clp_nope", to_index=0))


# ------------------------------------------------------------------ trim_clip


class TestTrimClip:
    def test_trim_both(self) -> None:
        tl = apply_operation(tl3(), TrimClip(clip_id="clp_two2", in_ms=0, out_ms=5000), ctx())
        assert spans(tl)[1] == (B, 0, 5000)
        assert tl.duration_ms == 12_000

    def test_trim_out_only(self) -> None:
        tl = apply_operation(tl3(), TrimClip(clip_id="clp_one1", out_ms=1000), ctx())
        assert spans(tl)[0] == (A, 0, 1000)

    def test_past_asset_end(self) -> None:
        expect_error("range_out_of_bounds", tl3(), TrimClip(clip_id="clp_two2", out_ms=5001))

    def test_inverted(self) -> None:
        expect_error("range_out_of_bounds", tl3(), TrimClip(clip_id="clp_two2", in_ms=3000))

    def test_too_short(self) -> None:
        expect_error("clip_too_short", tl3(), TrimClip(clip_id="clp_two2", in_ms=2990))

    def test_unchanged(self) -> None:
        expect_error("no_op", tl3(), TrimClip(clip_id="clp_two2", in_ms=1000))

    def test_unknown(self) -> None:
        expect_error("clip_not_found", tl3(), TrimClip(clip_id="clp_nope", in_ms=0))

    def test_schema_needs_a_field(self) -> None:
        with pytest.raises(ValidationError):
            TrimClip(clip_id="clp_two2")


# ------------------------------------------------------------------ set_output


class TestSetOutput:
    def test_change_resolution(self) -> None:
        tl = apply_operation(tl3(), SetOutput(width=1280, height=720), ctx())
        assert (tl.output.width, tl.output.height) == (1280, 720)
        assert tl.main == tl3().main

    def test_change_fps(self) -> None:
        tl = apply_operation(tl3(), SetOutput(fps=Rational(num=60, den=1)), ctx())
        assert tl.output.fps.num == 60

    def test_unchanged(self) -> None:
        expect_error("no_op", tl3(), SetOutput(width=1920))

    def test_fps_that_invalidates_short_clip(self) -> None:
        tl = Timeline(
            assets={A: ASSET_A},
            main=MainTrack(clips=(Clip(id="clp_x123", asset_id=A, in_ms=0, out_ms=35),)),
        )
        expect_error("invalid_result", tl, SetOutput(fps=Rational(num=24, den=1)))

    def test_schema_rejects_odd_width(self) -> None:
        with pytest.raises(ValidationError):
            SetOutput(width=1921)

    def test_schema_rejects_silly_fps(self) -> None:
        with pytest.raises(ValidationError):
            SetOutput(fps=Rational(num=1000, den=1))

    def test_schema_needs_a_field(self) -> None:
        with pytest.raises(ValidationError):
            SetOutput()


# ------------------------------------------------------------------ batches


class TestBatch:
    def test_sequential_application(self) -> None:
        tl = apply_operations(
            empty_timeline(),
            [
                InsertClip(asset_id=A),
                CutRange(start_ms=2000, end_ms=3000),
                SplitClip(at_ms=1000),
                MoveClip(clip_id="clp_00001", to_index=2),
            ],
            ctx(),
        )
        assert spans(tl) == [(A, 1000, 2000), (A, 3000, 10_000), (A, 0, 1000)]

    def test_failure_reports_index_and_is_atomic(self) -> None:
        original = tl3()
        with pytest.raises(OperationError) as ei:
            apply_operations(
                original,
                [
                    CutRange(start_ms=0, end_ms=1000),
                    DeleteClip(clip_id="clp_nope"),
                ],
                ctx(),
            )
        assert ei.value.code == "clip_not_found"
        assert ei.value.op_index == 1
        assert original == tl3()  # input is never mutated

    def test_batch_parses_discriminated_union(self) -> None:
        batch = OperationBatch.model_validate(
            {
                "base_version": 3,
                "ops": [
                    {"op": "cut_range", "start_ms": 0, "end_ms": 10},
                    {"op": "move_clip", "clip_id": "clp_one1", "to_index": 1},
                ],
            }
        )
        assert isinstance(batch.ops[0], CutRange) and isinstance(batch.ops[1], MoveClip)

    def test_batch_rejects_unknown_op(self) -> None:
        with pytest.raises(ValidationError):
            OperationBatch.model_validate({"base_version": 1, "ops": [{"op": "replace_all"}]})

    def test_batch_rejects_empty(self) -> None:
        with pytest.raises(ValidationError):
            OperationBatch.model_validate({"base_version": 1, "ops": []})

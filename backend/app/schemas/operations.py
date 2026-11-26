"""Operation payloads — the only way to change a timeline (CLAUDE.md §4.2).

Shared by the REST API and (in phase 3) agent tools.
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.timeline import AssetId, ClipId, Rational


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class InsertClip(_Op):
    """Insert a source range at timeline time `at_ms` (default: end). Splits a clip if needed."""

    op: Literal["insert_clip"] = "insert_clip"
    asset_id: AssetId
    in_ms: int | None = Field(default=None, ge=0, description="Source start; default 0")
    out_ms: int | None = Field(default=None, gt=0, description="Source end; default full length")
    at_ms: int | None = Field(default=None, ge=0, description="Timeline position; default end")


class CutRange(_Op):
    """Remove timeline range [start_ms, end_ms) and close the gap (ripple)."""

    op: Literal["cut_range"] = "cut_range"
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.start_ms >= self.end_ms:
            raise ValueError("start_ms must be < end_ms")
        return self


class SplitClip(_Op):
    """Split the clip under timeline time `at_ms` into two clips."""

    op: Literal["split_clip"] = "split_clip"
    at_ms: int = Field(gt=0)


class DeleteClip(_Op):
    """Delete a whole clip and close the gap (ripple)."""

    op: Literal["delete_clip"] = "delete_clip"
    clip_id: ClipId


class MoveClip(_Op):
    """Move a clip so that it ends up at position `to_index` in the main track."""

    op: Literal["move_clip"] = "move_clip"
    clip_id: ClipId
    to_index: int = Field(ge=0)


class TrimClip(_Op):
    """Set a clip's source range. Omitted fields keep their current value."""

    op: Literal["trim_clip"] = "trim_clip"
    clip_id: ClipId
    in_ms: int | None = Field(default=None, ge=0)
    out_ms: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.in_ms is None and self.out_ms is None:
            raise ValueError("trim_clip needs in_ms and/or out_ms")
        return self


class SetOutput(_Op):
    """Change output resolution and/or frame rate."""

    op: Literal["set_output"] = "set_output"
    width: int | None = Field(default=None, ge=16, le=7680, multiple_of=2)
    height: int | None = Field(default=None, ge=16, le=4320, multiple_of=2)
    fps: Rational | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.width is None and self.height is None and self.fps is None:
            raise ValueError("set_output needs width, height and/or fps")
        return self


Operation = Annotated[
    InsertClip | CutRange | SplitClip | DeleteClip | MoveClip | TrimClip | SetOutput,
    Field(discriminator="op"),
]

MAX_OPS_PER_BATCH = 500


class OperationBatch(BaseModel):
    """Apply `ops` in order, atomically, on top of `base_version`. Produces one new version."""

    model_config = ConfigDict(extra="forbid")

    base_version: int = Field(ge=1)
    ops: list[Operation] = Field(min_length=1, max_length=MAX_OPS_PER_BATCH)

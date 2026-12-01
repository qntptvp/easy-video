from typing import Any, Literal

ErrorCode = Literal[
    "asset_not_found",
    "clip_not_found",
    "range_out_of_bounds",
    "index_out_of_bounds",
    "not_inside_clip",
    "clip_too_short",
    "track_not_found",
    "item_not_found",
    "item_overlap",
    "no_audio",
    "no_video",
    "too_many_tracks",
    "still_on_main",
    "not_a_video_track",
    "caption_not_found",
    "title_not_found",
    "caption_overlap",
    "no_word_timings",
    "not_between_words",
    "no_next_caption",
    "no_op",
    "invalid_result",
    "id_in_use",
    "first_clip",
    "transition_too_long",
    "animation_not_supported",
]


class OperationError(Exception):
    """A semantically invalid operation. `code` is stable so UI and agent can react to it."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        op_index: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message
        self.op_index = op_index
        self.details = details or {}

    def with_index(self, op_index: int) -> "OperationError":
        return OperationError(self.code, self.message, op_index=op_index, details=self.details)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "op_index": self.op_index,
            "details": self.details,
        }

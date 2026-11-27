"""Text templates (presets): a layout and a starting look for a new text element.

One list for the UI and the agent (`GET /api/title-presets`). Adding a preset needs no schema
change: a new text element simply gets the preset's fields (`add_title` with `style`).
"""

from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.timeline import TitleStyle, TitleTemplate


class TitlePreset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    label: str
    hint: str
    template: TitleTemplate
    text: str
    subtitle: str | None = None
    x: float
    y: float
    size: int = Field(ge=8, le=600)
    style: TitleStyle


_WHITE: Final = "#FFFFFF"
_BLACK: Final = "#000000"

TITLE_PRESETS: Final[tuple[TitlePreset, ...]] = (
    TitlePreset(
        id="big_title", label="Tiêu đề lớn", hint="Chữ to giữa màn hình, viền đen",
        template="title", text="Tiêu đề", x=0.5, y=0.5, size=100,
        style=TitleStyle(color=_WHITE, outline=4, outline_color=_BLACK),
    ),
    TitlePreset(
        id="title_box", label="Tiêu đề trên nền", hint="Chữ trắng trên nền xanh đặc",
        template="title", text="Tiêu đề", x=0.5, y=0.5, size=90,
        style=TitleStyle(outline=0, box=True, box_color="#1E5EFF", box_opacity=1, box_padding=24),
    ),
    TitlePreset(
        id="highlight", label="Highlight", hint="Chữ đen trên nền vàng",
        template="title", text="Điểm chính", x=0.5, y=0.5, size=72,
        style=TitleStyle(color=_BLACK, outline=0, box=True, box_color="#FFD400", box_opacity=1,
                         box_padding=18, fade_ms=150),
    ),
    TitlePreset(
        id="shorts_yellow", label="Chữ vàng viền", hint="Kiểu Shorts: vàng, viền đen dày, có bóng",
        template="title", text="WOW!", x=0.5, y=0.22, size=84,
        style=TitleStyle(color="#FFE600", outline=6, outline_color=_BLACK, shadow=4, fade_ms=100),
    ),
    TitlePreset(
        id="lower_third", label="Lower-third", hint="Tên và mô tả ở góc dưới trái, nền đen mờ",
        template="lower_third", text="Tên", subtitle="Mô tả", x=0.25, y=0.8, size=54,
        style=TitleStyle(outline=0, box=True, box_color=_BLACK, box_opacity=0.7),
    ),
    TitlePreset(
        id="lower_third_color", label="Lower-third màu", hint="Tên và mô tả trên nền đỏ",
        template="lower_third", text="Tên", subtitle="Mô tả", x=0.25, y=0.8, size=54,
        style=TitleStyle(outline=0, box=True, box_color="#D62828", box_opacity=1),
    ),
    TitlePreset(
        id="corner_label", label="Nhãn góc", hint="Chữ nhỏ góc trên trái, nền đen mờ",
        template="label", text="Nhãn", x=0.12, y=0.07, size=38,
        style=TitleStyle(outline=0, box=True, box_color=_BLACK, box_opacity=0.7, box_padding=10),
    ),
    TitlePreset(
        id="quote", label="Trích dẫn", hint="Nghiêng, phông có chân, bóng mờ",
        template="title", text="“Một câu đáng nhớ”", x=0.5, y=0.5, size=60,
        style=TitleStyle(font="Georgia", bold=False, italic=True, outline=0, shadow=3),
    ),
    TitlePreset(
        id="small_note", label="Chú thích nhỏ", hint="Chữ nhỏ dưới giữa, viền mảnh",
        template="title", text="Chú thích", x=0.5, y=0.9, size=40,
        style=TitleStyle(bold=False, outline=2, fade_ms=0),
    ),
)  # fmt: skip

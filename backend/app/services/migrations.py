"""Timeline schema migrations (docs/timeline-schema.md §6).

Stored versions are never rewritten. Old JSON is migrated lazily on load; the
migrated form is only persisted as part of the next new version.

To change the schema:
  1. bump SCHEMA_VERSION in app/schemas/timeline.py;
  2. add MIGRATIONS[old] = function(old_json) -> json at old + 1;
  3. add a test with a sample timeline at the old version;
  4. update docs/timeline-schema.md.
"""

from collections.abc import Callable
from typing import Any

from app.schemas.timeline import SCHEMA_VERSION, Timeline

Json = dict[str, Any]


def _v1_to_v2(data: Json) -> Json:
    """v2 adds audio tracks and per-clip volume. Both have defaults; only `tracks` is new."""
    data.setdefault("tracks", [])
    return data


def _v2_to_v3(data: Json) -> Json:
    """v3 adds the caption track (`captions`), which has a default: nothing to convert."""
    return data


def _v3_to_v4(data: Json) -> Json:
    """v4 adds output.fit (default "contain" = how v3 rendered) and clip.frame_x: defaults only."""
    return data


def _v4_to_v5(data: Json) -> Json:
    """v5 adds Title.style (None = the template's look, as in v4): defaults only."""
    return data


def _v5_to_v6(data: Json) -> Json:
    """v6 adds CaptionStyle.highlight (None = no word highlight, as in v5): defaults only."""
    return data


def _v6_to_v7(data: Json) -> Json:
    """v7 adds Clip.transition_in (None = a straight cut, as in v6): defaults only."""
    return data


def _v7_to_v8(data: Json) -> Json:
    """v8 adds Title.width (None = wraps at the frame edge, as in v7): defaults only."""
    return data


MIGRATIONS: dict[int, Callable[[Json], Json]] = {
    1: _v1_to_v2,
    2: _v2_to_v3,
    3: _v3_to_v4,
    4: _v4_to_v5,
    5: _v5_to_v6,
    6: _v6_to_v7,
    7: _v7_to_v8,
}


class UnsupportedSchemaVersion(Exception):
    pass


def migrate(data: Json) -> Json:
    v = data.get("schema_version")
    if not isinstance(v, int) or v < 1:
        raise UnsupportedSchemaVersion(f"invalid schema_version {v!r}")
    if v > SCHEMA_VERSION:
        raise UnsupportedSchemaVersion(
            f"timeline schema_version {v} is newer than this code supports ({SCHEMA_VERSION})"
        )
    while v < SCHEMA_VERSION:
        data = MIGRATIONS[v](data)
        v += 1
        data["schema_version"] = v
    return data


def load_timeline(data: Json) -> Timeline:
    return Timeline.model_validate(migrate(dict(data)))

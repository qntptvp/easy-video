import secrets
import string
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from app.schemas.timeline import AssetRef

_ALPHABET = string.ascii_letters + string.digits


def random_id(prefix: str, length: int = 10) -> str:
    return f"{prefix}_" + "".join(secrets.choice(_ALPHABET) for _ in range(length))


@dataclass(frozen=True)
class OpContext:
    """Everything an operation may need besides the timeline itself.

    - `new_id(prefix)` creates ids for new clips (tests inject a deterministic one).
    - `assets` holds metadata for assets that are not yet in the timeline (for insert_clip).
    """

    assets: Mapping[str, AssetRef] = field(default_factory=dict)
    new_id: Callable[[str], str] = random_id


def sequential_ids() -> Callable[[str], str]:
    """Deterministic id factory for tests: clp_00001, clp_00002, ..."""
    counter = 0

    def _next(prefix: str) -> str:
        nonlocal counter
        counter += 1
        return f"{prefix}_{counter:05d}"

    return _next

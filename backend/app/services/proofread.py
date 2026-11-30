"""Caption proofreading for planned Shorts: the checks around the assistant (no LLM here).

The assistant only proposes new text per caption; the app keeps a fix only when it is a fix
(same caption, close to the old text, not longer by more than a couple of words) and applies
the kept ones as one `set_caption` version, undoable like any edit (decision 0016, G3).
"""

import difflib
import json
import re
import unicodedata
from typing import Any

from app.schemas.timeline import MAX_CAPTION_CHARS

MIN_SIMILARITY = 0.5  # of the texts without accents, case or punctuation
MAX_EXTRA_WORDS = 2

INSTRUCTION = """\
Nhiệm vụ: soát phụ đề của một video Short. Phụ đề do máy chép lời (Whisper) nên có thể sai \
chính tả, thiếu hoặc sai dấu tiếng Việt, sai tên riêng, thiếu dấu câu, còn tiếng đệm (à, ờ, ừm).

Sửa từng câu cho đúng chuẩn, theo đúng lời người nói:
- sửa chính tả, dấu tiếng Việt, viết hoa đầu câu và tên riêng, dấu câu;
- viết tên riêng và thuật ngữ theo từ điển của kênh ở dưới;
- bỏ tiếng đệm và từ lặp vô nghĩa;
- KHÔNG thêm ý mới, KHÔNG viết lại câu theo ý mình, KHÔNG gộp hay tách câu, KHÔNG dịch.
Câu nào đã đúng thì bỏ qua. Không gọi tool nào.

Từ điển của kênh: {glossary}

Phụ đề (JSON, theo thứ tự trên video): {captions}

Chỉ trả lời đúng một khối JSON, không giải thích:
{{"fixes": [{{"id": "<id của câu>", "text": "<câu đã sửa>"}}]}}
"""


def message(captions: list[dict[str, str]], glossary: str) -> str:
    return INSTRUCTION.format(
        glossary=glossary.strip() or "(chưa có)",
        captions=json.dumps(captions, ensure_ascii=False),
    )


def parse_reply(text: str | None) -> list[dict[str, Any]]:
    """The fixes from the assistant's answer (a JSON block, maybe in a code fence)."""
    if not text:
        raise ValueError("trợ lý không trả lời")
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        raise ValueError("câu trả lời không có JSON")
    try:
        data = json.loads(text[a : b + 1])
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON sai: {e.msg}") from None
    fixes = data.get("fixes") if isinstance(data, dict) else None
    if not isinstance(fixes, list):
        raise ValueError('JSON thiếu "fixes"')
    return [f for f in fixes if isinstance(f, dict)]


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return " ".join(re.sub(r"[^\w\s]", " ", s).split())


def check(old: str, new: str) -> str | None:
    """Why `new` is not a plain fix of `old`, or None when it is."""
    if not new:
        return "câu rỗng"
    if len(new) > MAX_CAPTION_CHARS:
        return "câu quá dài"
    if len(new.split()) > len(old.split()) + MAX_EXTRA_WORDS:
        return "thêm chữ"
    if difflib.SequenceMatcher(None, _plain(old), _plain(new)).ratio() < MIN_SIMILARITY:
        return "khác câu gốc quá nhiều"
    return None


def to_ops(
    captions: list[dict[str, str]], fixes: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """(set_caption ops for the kept fixes, notes on the refused ones)."""
    texts = {c["id"]: c["text"] for c in captions}
    ops: list[dict[str, Any]] = []
    refused: list[str] = []
    seen: set[str] = set()
    for f in fixes:
        cid, new = str(f.get("id", "")), " ".join(str(f.get("text", "")).split())
        if cid not in texts or cid in seen:
            continue
        seen.add(cid)
        if new == texts[cid]:
            continue
        if why := check(texts[cid], new):
            refused.append(f'"{texts[cid]}" → "{new}": {why}')
            continue
        ops.append({"op": "set_caption", "caption_id": cid, "text": new})
    return ops, refused

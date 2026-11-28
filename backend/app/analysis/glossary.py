"""Channel glossary: words Whisper should know, and fixes for words it keeps getting wrong.

Plain text, one entry per line (decision 0009):

    Kinmedai            a term: passed to faster-whisper as `hotwords`
    thịa => thìa        a fix: applied to the transcript afterwards (word by word, same
                        number of words on both sides); the right side is also a hotword
    sake ~> xa kê       how to SAY it: only the text given to text-to-speech changes
                        (captions keep "sake"); any number of words on each side
    # comment

Pure functions; the file lives in DATA_DIR/glossary.txt (see app.api.glossary).
"""

from dataclasses import dataclass, field

from app.schemas.analysis import TranscriptSegment

ARROW = "=>"
SAY = "~>"
MAX_LINES = 500
PUNCT = ".,!?…;:\"'()-–—"

DEFAULT_GLOSSARY = """# Từ điển của kênh — mỗi dòng một từ, hoặc một luật sửa "sai => đúng".
# Từ ở đây được gợi ý cho Whisper khi chép lời; luật sửa áp dụng sau khi chép.
# Sửa xong thì chép lại video (nút ↻ ở tab Lời thoại) để áp dụng.
Kinmedai
Shiokazunoko
Nihonshu
sashimi
nitsuke
mirin
ponzu
shoyu
sake
kombu
cá trích
ướp muối
tảo bẹ
thịa => thìa
# Cách đọc cho giọng đọc (TTS): "chữ ~> cách đọc", chỉ đổi lời đọc, phụ đề giữ nguyên.
sake ~> xa kê
"""


@dataclass(frozen=True)
class Glossary:
    terms: tuple[str, ...] = ()
    fixes: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()  # (wrong words, right words)
    errors: tuple[str, ...] = field(default=())
    say: tuple[tuple[tuple[str, ...], str], ...] = ()  # (written words, how to say them)

    @property
    def hotwords(self) -> str | None:
        """Terms plus the right side of every fix, for faster-whisper's `hotwords`."""
        seen: dict[str, None] = {}
        for t in (*self.terms, *(" ".join(right) for _, right in self.fixes)):
            seen.setdefault(t, None)
        return ", ".join(seen) or None

    def fix_rules(self) -> list[list[str]]:
        """JSON-friendly form (stored with the transcript's params)."""
        return [[" ".join(w), " ".join(r)] for w, r in self.fixes]


def _norm(word: str) -> str:
    return word.strip().strip(PUNCT).lower()


def parse_glossary(text: str) -> Glossary:
    terms: list[str] = []
    fixes: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    say: list[tuple[tuple[str, ...], str]] = []
    errors: list[str] = []
    for n, raw in enumerate(text.splitlines()[:MAX_LINES], start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if SAY in line:
            left, _, right = line.partition(SAY)
            written = tuple(_norm(w) for w in left.split() if _norm(w))
            if not written or not right.strip():
                errors.append(f"dòng {n}: luật đọc cần chữ ở cả hai bên '~>'")
            else:
                say.append((written, " ".join(right.split())))
        elif ARROW in line:
            left, _, right = line.partition(ARROW)
            wrong, good = tuple(left.split()), tuple(right.split())
            if not wrong or not good:
                errors.append(f"dòng {n}: luật sửa cần chữ ở cả hai bên '=>'")
            elif len(wrong) != len(good):
                errors.append(
                    f"dòng {n}: hai bên '=>' phải có cùng số từ ({len(wrong)} và {len(good)})"
                )
            else:
                fixes.append((wrong, good))
        else:
            terms.append(" ".join(line.split()))
    return Glossary(tuple(terms), tuple(fixes), tuple(errors), tuple(say))


def _apply_case(src: str, new: str) -> str:
    """Keep the capitalisation of the original word's first letter."""
    core = src.strip().strip(PUNCT)
    if core[:1].isupper() and new[:1].islower():
        return new[:1].upper() + new[1:]
    return new


def _replace_core(word_text: str, new: str) -> str:
    """Replace the word itself, keeping its leading space and surrounding punctuation."""
    lead = word_text[: len(word_text) - len(word_text.lstrip())]
    body = word_text.strip()
    start = len(body) - len(body.lstrip(PUNCT))
    end = len(body.rstrip(PUNCT))
    return lead + body[:start] + _apply_case(body, new) + body[end:]


def apply_fixes(
    segments: list[TranscriptSegment], fixes: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]
) -> tuple[list[TranscriptSegment], int]:
    """Apply fix rules word by word (case-insensitive, punctuation kept). Returns (segments,
    number of replacements). Longer rules are tried first; matches never overlap."""
    if not fixes:
        return segments, 0
    rules = sorted(
        ((tuple(_norm(w) for w in wrong), right) for wrong, right in fixes),
        key=lambda r: -len(r[0]),
    )
    out: list[TranscriptSegment] = []
    count = 0
    for seg in segments:
        words = list(seg.words)
        i, changed = 0, False
        while i < len(words):
            for wrong, right in rules:
                n = len(wrong)
                if tuple(_norm(w.text) for w in words[i : i + n]) == wrong:
                    for k in range(n):
                        words[i + k] = words[i + k].model_copy(
                            update={"text": _replace_core(words[i + k].text, right[k])}
                        )
                    i += n
                    count += 1
                    changed = True
                    break
            else:
                i += 1
        if changed:
            seg = seg.model_copy(
                update={"words": words, "text": "".join(w.text for w in words).strip()}
            )
        out.append(seg)
    return out, count


def speak_text(text: str, say: tuple[tuple[tuple[str, ...], str], ...]) -> str:
    """The text as text-to-speech should read it: "say" rules applied word by word
    (case-insensitive, punctuation around a word kept, longer rules first)."""
    if not say:
        return text
    rules = sorted(say, key=lambda r: -len(r[0]))
    words = text.split()
    out: list[str] = []
    i = 0
    while i < len(words):
        for written, spoken in rules:
            n = len(written)
            if tuple(_norm(w) for w in words[i : i + n]) == written:
                first, last = words[i], words[i + n - 1]
                lead = first[: len(first) - len(first.lstrip(PUNCT))]
                trail = last[len(last.rstrip(PUNCT)) :]
                out.append(lead + spoken + trail)
                i += n
                break
        else:
            out.append(words[i])
            i += 1
    return " ".join(out)

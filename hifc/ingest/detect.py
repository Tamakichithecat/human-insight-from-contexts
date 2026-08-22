from __future__ import annotations

import re
from pathlib import PurePath

from hifc.schemas.folder_manifest import DetectionSource
from hifc.schemas.source import AuthorPerspective, SourceType

AUTHOR_PERSPECTIVE_DEFAULT: AuthorPerspective = "third_party"

_HINTS: tuple[tuple[tuple[str, ...], SourceType], ...] = (
    (("interview",), "interview"),
    (("video", "transcript"), "video_transcript"),
    (("book",), "book"),
    (("news", "article"), "news"),
    (("blog",), "blog"),
    (("sns",), "sns"),
    (("meeting", "meeting_note"), "meeting_note"),
)
_PREFIX_RE = re.compile(r"^\[([^\]]+)\]")


def detect_source_type(filename: str) -> tuple[SourceType, DetectionSource]:
    name = PurePath(filename).name
    match = _PREFIX_RE.match(name)
    if match:
        hint = _normalize_hint(match.group(1))
        for aliases, source_type in _HINTS:
            if hint in aliases:
                return source_type, "filename_hint"

    if PurePath(filename).suffix.casefold() == ".pdf":
        return "book", "extension"
    return "other", "default"


def detect_language(text: str) -> str:
    chars = [char for char in text if not char.isspace()]
    if not chars:
        return "en"
    japanese_chars = sum(1 for char in chars if _is_japanese_char(char))
    return "ja" if japanese_chars / len(chars) >= 0.05 else "en"


def _normalize_hint(value: str) -> str:
    return value.strip().casefold().replace("-", "_").replace(" ", "_")


def _is_japanese_char(char: str) -> bool:
    codepoint = ord(char)
    return (
        0x3040 <= codepoint <= 0x309F
        or 0x30A0 <= codepoint <= 0x30FF
        or 0x3400 <= codepoint <= 0x9FFF
    )


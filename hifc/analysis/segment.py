from __future__ import annotations

from hifc.ingest.chunking import locate_quote
from hifc.llm.backend import LLMBackend
from hifc.prompts.analysis.segment_prompt import (
    SEGMENT_PROMPT_VERSION,
    SegmentationResult,
    SegmentItem,
    build_segment_prompt,
)
from hifc.schemas.source import SourceDocument
from hifc.storage.repository import quote_exists


def segment_meeting_note(meeting_source: SourceDocument, backend: LLMBackend) -> list[SegmentItem]:
    """Split a meeting note into statement/behavior units (DESIGN.md §6.1 [segment]).

    Segments whose text cannot be found verbatim in the source, or whose
    locator cannot be resolved to an actual chunk of the source, are dropped
    rather than saved -- matching the "never silently persist broken data"
    principle already applied to evidence extraction (DESIGN.md §8.1). The
    locator is always the one resolved from the source's own chunks, never
    the LLM-claimed locator, since a fabricated locator would otherwise be
    trusted verbatim.
    """
    prompt = build_segment_prompt(meeting_source)
    result = backend.complete(
        prompt, schema=SegmentationResult, prompt_version=SEGMENT_PROMPT_VERSION
    )

    segments: list[SegmentItem] = []
    for item in result.segments:
        if not quote_exists(item.text, meeting_source.raw_text):
            continue
        locator = locate_quote(meeting_source.chunks, item.text)
        if locator is None:
            continue
        segments.append(SegmentItem(text=item.text, locator=locator))
    return segments

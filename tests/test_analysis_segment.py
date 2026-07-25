from __future__ import annotations

from datetime import UTC, datetime

from hifc.analysis.segment import segment_meeting_note
from hifc.llm import MockBackend
from hifc.prompts.analysis.segment_prompt import SegmentationResult, SegmentItem
from hifc.schemas.source import Chunk, SourceDocument
from hifc.storage import source_content_hash

MEETING_TEXT = "この件は社内でよく検討させてください。\n\n来月には結論を出します。"


def _meeting_source() -> SourceDocument:
    return SourceDocument(
        source_id="src-meeting-1",
        person_id="person-1",
        content_hash=source_content_hash(MEETING_TEXT),
        source_type="meeting_note",
        origin="paste",
        author_perspective="third_party",
        published_at=None,
        retrieved_at=datetime(2026, 4, 1, tzinfo=UTC),
        language="ja",
        raw_text=MEETING_TEXT,
        chunks=[
            Chunk(
                chunk_id="src-meeting-1-p1",
                text="この件は社内でよく検討させてください。",
                locator="paragraph:1",
            ),
            Chunk(
                chunk_id="src-meeting-1-p2",
                text="来月には結論を出します。",
                locator="paragraph:2",
            ),
        ],
    )


def test_segment_drops_hallucinated_quote_not_in_source():
    meeting_source = _meeting_source()
    result = SegmentationResult(
        segments=[
            SegmentItem(text="この件は社内でよく検討させてください。", locator="paragraph:1"),
            SegmentItem(text="全社を挙げて予算を倍増します。", locator="paragraph:1"),
        ]
    )
    backend = MockBackend([result])

    segments = segment_meeting_note(meeting_source, backend)

    assert len(segments) == 1
    assert segments[0].text == "この件は社内でよく検討させてください。"


def test_segment_ignores_llm_claimed_locator_and_uses_resolved_one():
    meeting_source = _meeting_source()
    result = SegmentationResult(
        segments=[
            # Real quote, but the LLM claims a locator that belongs to a different chunk.
            SegmentItem(text="来月には結論を出します。", locator="paragraph:1")
        ]
    )
    backend = MockBackend([result])

    segments = segment_meeting_note(meeting_source, backend)

    assert len(segments) == 1
    assert segments[0].locator == "paragraph:2"


def test_segment_drops_item_with_locator_outside_source_chunk_range():
    meeting_source = _meeting_source()
    result = SegmentationResult(
        segments=[
            # Fabricated locator that does not correspond to any real chunk,
            # and text that (despite superficially looking plausible) is not
            # verbatim in the source.
            SegmentItem(text="来月には結論を必ず出します。", locator="paragraph:99")
        ]
    )
    backend = MockBackend([result])

    segments = segment_meeting_note(meeting_source, backend)

    assert segments == []

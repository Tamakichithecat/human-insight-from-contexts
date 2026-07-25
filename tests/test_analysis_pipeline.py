from __future__ import annotations

from datetime import UTC, datetime

import pytest

from hifc.analysis import AnalysisError, analyze_meeting_note
from hifc.llm import MockBackend
from hifc.prompts.analysis.interpret_prompt import InterpretedSegmentItem
from hifc.prompts.analysis.segment_prompt import SegmentationResult, SegmentItem
from hifc.prompts.analysis.synthesize_prompt import NextActionItem, OverallSynthesisResult
from hifc.schemas.source import Chunk, SourceDocument
from hifc.storage import DataRepository, source_content_hash

MEETING_TEXT = "この件は社内でよく検討させてください。"


def _make_repo(tmp_path, sample_sources, sample_evidence, sample_persona) -> DataRepository:
    repo = DataRepository(root=tmp_path / "data")
    for source in sample_sources:
        repo.write_source(source)
    repo.write_evidence("person-1", sample_evidence)
    repo.write_persona(sample_persona)
    return repo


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
        chunks=[Chunk(chunk_id="src-meeting-1-p1", text=MEETING_TEXT, locator="paragraph:1")],
    )


def test_analyze_meeting_note_end_to_end(tmp_path, sample_sources, sample_evidence, sample_persona):
    repo = _make_repo(tmp_path, sample_sources, sample_evidence, sample_persona)
    meeting_source = _meeting_source()
    repo.write_source(meeting_source)

    segmentation = SegmentationResult(
        segments=[SegmentItem(text=MEETING_TEXT, locator="paragraph:1")]
    )
    interpretation = InterpretedSegmentItem(
        surface_meaning="社内で検討すると述べている。",
        inferred_intent="即答を避け、裁量の余地を残したい可能性がある。",
        supporting_claim_ids=["claim-1"],
        directness="inferred",
        misread_risk="単なる先送りと誤読するリスクがある。",
    )
    synthesis = OverallSynthesisResult(
        overall_reading="自律性を重視する姿勢がにじむ回答。",
        next_actions=[
            NextActionItem(
                action="即断を求めず選択肢を提示する。",
                rationale="自律性重視の傾向(interp-001)を踏まえる。",
                interpretation_refs=["interp-001"],
                verifiable=True,
            )
        ],
        risk_alerts=["先送りと誤解して過度に譲歩しないよう注意する。"],
    )
    backend = MockBackend([segmentation, interpretation, synthesis])

    result = analyze_meeting_note(
        "person-1", meeting_source, repo=repo, backend=backend, model_id="mock-model"
    )

    report = result.report
    assert result.json_path.exists()
    assert result.md_path.exists()
    assert report.persona_version == 1
    assert report.meeting_source_id == "src-meeting-1"
    assert len(report.interpretations) == 1
    assert report.interpretations[0].supporting_claim_ids == ["claim-1"]
    assert report.interpretations[0].confidence.score == pytest.approx(0.5 * 0.4)
    assert len(report.next_actions) == 1
    assert report.next_actions[0].interpretation_refs == ["interp-001"]
    assert report.next_actions[0].prediction_id == "src-meeting-1-001"
    assert report.risk_alerts

    md_text = result.md_path.read_text(encoding="utf-8")
    assert "Overall Reading" in md_text
    assert "Next Actions" in md_text
    assert not backend.responses


def test_analyze_meeting_note_drops_ungrounded_interpretation(
    tmp_path, sample_sources, sample_evidence, sample_persona
):
    repo = _make_repo(tmp_path, sample_sources, sample_evidence, sample_persona)
    meeting_source = _meeting_source()
    repo.write_source(meeting_source)

    segmentation = SegmentationResult(
        segments=[SegmentItem(text=MEETING_TEXT, locator="paragraph:1")]
    )
    ungrounded_interpretation = InterpretedSegmentItem(
        surface_meaning="社内で検討すると述べている。",
        inferred_intent="不明。",
        supporting_claim_ids=["no-such-claim"],
        directness="inferred",
        misread_risk="リスク不明。",
    )
    backend = MockBackend([segmentation, ungrounded_interpretation])

    with pytest.raises(AnalysisError, match="No claim-grounded interpretation"):
        analyze_meeting_note(
            "person-1", meeting_source, repo=repo, backend=backend, model_id="mock-model"
        )


def test_analyze_meeting_note_drops_hallucinated_segment(
    tmp_path, sample_sources, sample_evidence, sample_persona
):
    repo = _make_repo(tmp_path, sample_sources, sample_evidence, sample_persona)
    meeting_source = _meeting_source()
    repo.write_source(meeting_source)

    segmentation = SegmentationResult(
        segments=[SegmentItem(text="全社を挙げて予算を倍増します。", locator="paragraph:1")]
    )
    backend = MockBackend([segmentation])

    with pytest.raises(AnalysisError, match="No claim-grounded interpretation"):
        analyze_meeting_note(
            "person-1", meeting_source, repo=repo, backend=backend, model_id="mock-model"
        )
    # Only the segmentation call happens: the hallucinated segment is dropped
    # before any interpret/synthesize LLM call is made.
    assert len(backend.calls) == 1

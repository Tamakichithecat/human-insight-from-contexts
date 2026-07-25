from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from hifc.analysis.interpret import interpret_segment
from hifc.analysis.segment import segment_meeting_note
from hifc.analysis.synthesize import synthesize_overall
from hifc.llm.backend import LLMBackend
from hifc.prompts.analysis.interpret_prompt import INTERPRET_PROMPT_VERSION
from hifc.prompts.analysis.segment_prompt import SEGMENT_PROMPT_VERSION
from hifc.prompts.analysis.synthesize_prompt import SYNTHESIZE_ANALYSIS_PROMPT_VERSION
from hifc.render.analysis_render import analysis_report_to_markdown
from hifc.schemas.analysis import AnalysisReport
from hifc.schemas.common import GeneratorInfo
from hifc.schemas.source import SourceDocument
from hifc.storage import DataRepository

_PROMPT_VERSION = (
    f"{SEGMENT_PROMPT_VERSION}+{INTERPRET_PROMPT_VERSION}+{SYNTHESIZE_ANALYSIS_PROMPT_VERSION}"
)


class AnalysisError(RuntimeError):
    pass


@dataclass
class AnalysisResult:
    report: AnalysisReport
    json_path: Path
    md_path: Path


def analyze_meeting_note(
    person_id: str,
    meeting_source: SourceDocument,
    *,
    repo: DataRepository,
    backend: LLMBackend,
    model_id: str,
    persona_version: int | None = None,
    pipeline_version: str = "0.1.0",
) -> AnalysisResult:
    """Run the full segment→interpret→synthesize→score→validate pipeline (DESIGN.md §6)."""
    persona = repo.read_persona(person_id, version=persona_version)

    segments = segment_meeting_note(meeting_source, backend)
    interpretations = []
    for segment in segments:
        interpretation = interpret_segment(segment, persona, backend)
        if interpretation is not None:
            interpretations.append(interpretation)

    if not interpretations:
        raise AnalysisError(
            f"No claim-grounded interpretation could be produced for "
            f"meeting_source_id={meeting_source.source_id!r}"
        )

    synthesis = synthesize_overall(
        interpretations, backend, prediction_id_prefix=meeting_source.source_id
    )
    generated_at = datetime.now(UTC)

    report = AnalysisReport(
        person_id=person_id,
        persona_version=persona.persona_version,
        meeting_source_id=meeting_source.source_id,
        interpretations=interpretations,
        overall_reading=synthesis.overall_reading,
        next_actions=synthesis.next_actions,
        risk_alerts=synthesis.risk_alerts,
        generated_at=generated_at,
        generator=GeneratorInfo(
            model_id=model_id,
            prompt_version=_PROMPT_VERSION,
            pipeline_version=pipeline_version,
        ),
    )

    slug = f"{generated_at.date().isoformat()}-{meeting_source.source_id}"
    json_path = repo.write_analysis(report, slug=slug)
    md_path = json_path.with_suffix(".md")
    md_path.write_text(analysis_report_to_markdown(report), encoding="utf-8")

    return AnalysisResult(report=report, json_path=json_path, md_path=md_path)

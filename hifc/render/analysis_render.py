from __future__ import annotations

from hifc.schemas.analysis import AnalysisReport


def analysis_report_to_markdown(report: AnalysisReport) -> str:
    lines: list[str] = [
        f"# Analysis: {report.person_id} (persona v{report.persona_version})",
        "",
        f"- meeting_source_id: {report.meeting_source_id}",
        f"- generated_at: {report.generated_at.isoformat()}",
        f"- generator: {report.generator.model_id} "
        f"(prompt_version={report.generator.prompt_version}, "
        f"pipeline_version={report.generator.pipeline_version})",
        "",
        "## Overall Reading",
        "",
        report.overall_reading,
        "",
        "## Interpretations",
        "",
    ]

    for index, interpretation in enumerate(report.interpretations, start=1):
        confidence = interpretation.confidence
        lines.append(f"### {index}. {interpretation.statement}")
        lines.append(f"- surface_meaning: {interpretation.surface_meaning}")
        lines.append(f"- inferred_intent: {interpretation.inferred_intent}")
        lines.append(
            f"- confidence: **{confidence.band}** (score={confidence.score:.2f}, "
            f"n_evidence={confidence.n_evidence}, n_sources={confidence.n_sources}, "
            f"single_source={confidence.single_source}, "
            f"contradiction_present={confidence.contradiction_present})"
        )
        lines.append(f"- misread_risk: {interpretation.misread_risk}")
        lines.append(
            "- supporting_claim_ids: " + ", ".join(interpretation.supporting_claim_ids)
        )
        lines.append("")

    lines.append("## Next Actions")
    lines.append("")
    if not report.next_actions:
        lines.append("_(推奨アクションなし)_")
        lines.append("")
    for action in report.next_actions:
        lines.append(f"### {action.action}")
        lines.append(f"- rationale: {action.rationale}")
        lines.append(f"- prediction_id: `{action.prediction_id}`")
        lines.append(f"- verifiable: {action.verifiable}")
        lines.append("- interpretation_refs: " + ", ".join(action.interpretation_refs))
        lines.append("")

    if report.risk_alerts:
        lines.append("## Risk Alerts")
        lines.append("")
        for alert in report.risk_alerts:
            lines.append(f"- {alert}")
        lines.append("")

    return "\n".join(lines)

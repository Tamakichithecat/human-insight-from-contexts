from __future__ import annotations

from hifc.bench.models import BenchmarkCase
from hifc.schemas.persona import Evidence, Persona
from hifc.schemas.source import SourceDocument


class BenchLeakError(ValueError):
    pass


def verify_no_leak(case: BenchmarkCase, sources: dict[str, SourceDocument]) -> None:
    """Reject cases whose declared input sources were published after cutoff (DESIGN.md §7.2).

    This only checks the case's declared ``input_source_ids``. It does not by
    itself guarantee the persona used for prediction is leak-free -- see
    ``verify_persona_no_leak`` for that.
    """
    for source_id in case.input_source_ids:
        source = sources.get(source_id)
        if source is None:
            raise BenchLeakError(
                f"Case {case.case_id} references unknown source_id: {source_id}"
            )
        _check_source_date(case, source, context="input_source_ids")


def verify_persona_no_leak(
    case: BenchmarkCase,
    persona: Persona,
    *,
    sources: dict[str, SourceDocument],
    evidence: dict[str, Evidence],
) -> None:
    """Reject personas grounded in post-cutoff information (DESIGN.md §7.2).

    A persona can be rebuilt with newer sources at any time, independently of
    when a benchmark case was authored, so ``verify_no_leak`` (which only
    inspects the case's declared ``input_source_ids``) is not enough: this
    walks the actual persona.source_manifest and every claim's evidence chain
    that bench predictions will be grounded in, and rejects the persona if any
    of it postdates the case's cutoff_date.
    """
    for source_ref in persona.source_manifest:
        source = sources.get(source_ref.source_id)
        if source is None:
            raise BenchLeakError(
                f"Case {case.case_id}: persona v{persona.persona_version} source_manifest "
                f"references unknown source {source_ref.source_id}"
            )
        _check_source_date(
            case, source, context=f"persona v{persona.persona_version} source_manifest"
        )

    for claim in persona.claims():
        for evidence_ref in claim.evidence_refs:
            item = evidence.get(evidence_ref)
            if item is None:
                raise BenchLeakError(
                    f"Case {case.case_id}: claim {claim.claim_id} references "
                    f"unknown evidence {evidence_ref}"
                )
            source = sources.get(item.source_id)
            if source is None:
                raise BenchLeakError(
                    f"Case {case.case_id}: evidence {item.evidence_id} references "
                    f"unknown source {item.source_id}"
                )
            _check_source_date(
                case, source, context=f"claim {claim.claim_id} evidence {evidence_ref}"
            )


def _check_source_date(case: BenchmarkCase, source: SourceDocument, *, context: str) -> None:
    reference_date = source.published_at or source.retrieved_at.date()
    if reference_date > case.cutoff_date:
        raise BenchLeakError(
            f"Case {case.case_id}: {context} source {source.source_id} published_at "
            f"{reference_date} is after cutoff_date {case.cutoff_date}"
        )

from __future__ import annotations

from hifc.analysis.score import score_interpretation
from hifc.llm.backend import LLMBackend
from hifc.prompts.analysis.interpret_prompt import (
    INTERPRET_PROMPT_VERSION,
    InterpretedSegmentItem,
    build_interpret_prompt,
)
from hifc.prompts.analysis.segment_prompt import SegmentItem
from hifc.schemas.analysis import Interpretation
from hifc.schemas.persona import Claim, Persona


def interpret_segment(
    segment: SegmentItem,
    persona: Persona,
    backend: LLMBackend,
) -> Interpretation | None:
    """Interpret one segment in the context of the persona (DESIGN.md §6.1 [interpret]).

    Returns None if the LLM's supporting_claim_ids do not resolve to any real claim,
    matching the "never silently persist ungrounded output" principle (DESIGN.md §8.1).
    """
    claims_by_id: dict[str, Claim] = {claim.claim_id: claim for claim in persona.claims()}
    prompt = build_interpret_prompt(segment, persona)
    item = backend.complete(
        prompt, schema=InterpretedSegmentItem, prompt_version=INTERPRET_PROMPT_VERSION
    )

    valid_claim_ids = [cid for cid in item.supporting_claim_ids if cid in claims_by_id]
    if not valid_claim_ids:
        return None

    confidence = score_interpretation(
        valid_claim_ids, claims_by_id=claims_by_id, directness=item.directness
    )
    return Interpretation(
        statement=segment.text,
        surface_meaning=item.surface_meaning,
        inferred_intent=item.inferred_intent,
        supporting_claim_ids=valid_claim_ids,
        confidence=confidence,
        misread_risk=item.misread_risk,
    )

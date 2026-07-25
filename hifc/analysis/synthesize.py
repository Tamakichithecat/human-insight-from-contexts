from __future__ import annotations

from dataclasses import dataclass

from hifc.llm.backend import LLMBackend
from hifc.prompts.analysis.synthesize_prompt import (
    SYNTHESIZE_ANALYSIS_PROMPT_VERSION,
    OverallSynthesisResult,
    build_synthesize_prompt,
)
from hifc.schemas.analysis import Interpretation, NextAction

_INTERPRETATION_REF_PREFIX = "interp"


@dataclass
class OverallSynthesis:
    overall_reading: str
    next_actions: list[NextAction]
    risk_alerts: list[str]


def interpretation_ref(index: int) -> str:
    """Stable positional id for an interpretation (Interpretation has no id field)."""
    return f"{_INTERPRETATION_REF_PREFIX}-{index + 1:03d}"


def synthesize_overall(
    interpretations: list[Interpretation],
    backend: LLMBackend,
    *,
    prediction_id_prefix: str,
) -> OverallSynthesis:
    """Synthesize overall reading, next actions, and risk alerts (DESIGN.md §6.1 [synthesize])."""
    refs = [interpretation_ref(i) for i in range(len(interpretations))]
    ref_set = set(refs)
    prompt = build_synthesize_prompt(
        [
            (ref, item.surface_meaning, item.inferred_intent, item.misread_risk)
            for ref, item in zip(refs, interpretations, strict=True)
        ]
    )
    result = backend.complete(
        prompt,
        schema=OverallSynthesisResult,
        prompt_version=SYNTHESIZE_ANALYSIS_PROMPT_VERSION,
    )

    next_actions: list[NextAction] = []
    for action_item in result.next_actions:
        valid_refs = [ref for ref in action_item.interpretation_refs if ref in ref_set]
        if not valid_refs:
            continue
        next_actions.append(
            NextAction(
                action=action_item.action,
                rationale=action_item.rationale,
                interpretation_refs=valid_refs,
                prediction_id=f"{prediction_id_prefix}-{len(next_actions) + 1:03d}",
                verifiable=action_item.verifiable,
            )
        )

    return OverallSynthesis(
        overall_reading=result.overall_reading,
        next_actions=next_actions,
        risk_alerts=list(result.risk_alerts),
    )

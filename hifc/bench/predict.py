from __future__ import annotations

from datetime import UTC, datetime

from hifc.bench.leak import verify_no_leak, verify_persona_no_leak
from hifc.bench.models import BenchmarkCase, PredictionRecord
from hifc.bench.repository import BenchRepository
from hifc.llm.backend import LLMBackend
from hifc.prompts.bench.predict_prompt import (
    PREDICT_PROMPT_VERSION,
    PredictedItem,
    build_predict_prompt,
)
from hifc.storage import DataRepository


def run_case(
    case: BenchmarkCase,
    *,
    repo: DataRepository,
    bench_repo: BenchRepository,
    backend: LLMBackend,
) -> list[PredictionRecord]:
    """Generate predictions for every task in a benchmark case (DESIGN.md §7.2).

    Refuses to run if any input source postdates the case's cutoff_date, or if
    the persona that would be used is itself grounded (via its source_manifest
    or any claim's evidence chain) in a source published after the cutoff --
    a persona can be rebuilt with newer sources at any time, independently of
    the case, so both checks are required (leak prevention). Only then does it
    ask the LLM backend to predict each task grounded in the persona's claims.
    """
    sources = repo.read_sources(case.person_id)
    verify_no_leak(case, sources)

    persona = repo.read_persona(case.person_id)
    evidence = repo.read_evidence(case.person_id)
    verify_persona_no_leak(case, persona, sources=sources, evidence=evidence)

    claims_by_id = {claim.claim_id: claim for claim in persona.claims()}

    predictions: list[PredictionRecord] = []
    for task in case.prediction_tasks:
        prompt = build_predict_prompt(task, persona)
        item = backend.complete(prompt, schema=PredictedItem, prompt_version=PREDICT_PROMPT_VERSION)

        valid_claim_ids = [cid for cid in item.supporting_claim_ids if cid in claims_by_id]
        if not valid_claim_ids:
            continue

        limiting_confidence = min(
            (claims_by_id[cid].confidence for cid in valid_claim_ids),
            key=lambda confidence: confidence.score,
        )
        predictions.append(
            PredictionRecord(
                case_id=case.case_id,
                task_id=task.task_id,
                persona_version=persona.persona_version,
                prediction_text=item.prediction_text,
                supporting_claim_ids=valid_claim_ids,
                confidence_band=limiting_confidence.band,
                generated_at=datetime.now(UTC),
            )
        )

    bench_repo.write_predictions(case.case_id, predictions)
    return predictions

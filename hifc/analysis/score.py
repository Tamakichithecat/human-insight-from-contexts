from __future__ import annotations

from hifc.schemas.persona import Claim, Confidence, Directness
from hifc.scoring.confidence import ScoringConfig, confidence_band, load_scoring_config


def score_interpretation(
    supporting_claim_ids: list[str],
    *,
    claims_by_id: dict[str, Claim],
    directness: Directness,
    config: ScoringConfig | None = None,
) -> Confidence:
    """Calculate deterministic interpretation confidence (DESIGN.md §6.1 [score]).

    confidence = min(referenced claim confidence) * directness weight of the
    interpretation itself, reusing the same directness weight table as evidence
    scoring (hifc/scoring/weights.yaml) so the two scales stay comparable.
    The n_evidence/n_sources/single_source/contradiction_present fields are
    inherited from the limiting (lowest-confidence) claim, since that claim is
    what bounds the interpretation's reliability.
    """
    config = config or load_scoring_config()
    try:
        claims = [claims_by_id[claim_id] for claim_id in supporting_claim_ids]
    except KeyError as exc:
        raise ValueError(f"Unknown supporting claim_id: {exc}") from exc

    limiting = min(claims, key=lambda claim: claim.confidence.score)
    try:
        directness_weight = config.directness_weights[directness]
    except KeyError as exc:
        raise ValueError(f"No directness weight configured for {directness}") from exc

    score = limiting.confidence.score * directness_weight
    return Confidence(
        score=score,
        band=confidence_band(score, config),
        n_evidence=limiting.confidence.n_evidence,
        n_sources=limiting.confidence.n_sources,
        single_source=limiting.confidence.single_source,
        contradiction_present=limiting.confidence.contradiction_present,
    )

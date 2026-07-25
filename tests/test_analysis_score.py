from __future__ import annotations

import pytest

from hifc.analysis.score import score_interpretation
from hifc.schemas.persona import Claim, Confidence


def _claim(claim_id: str, score: float, band: str) -> Claim:
    return Claim(
        claim_id=claim_id,
        statement="stmt",
        theory_tag="scarf:autonomy",
        confidence=Confidence(
            score=score,
            band=band,
            n_evidence=2,
            n_sources=2,
            single_source=False,
            contradiction_present=False,
        ),
        evidence_refs=["ev-1"],
    )


def test_score_interpretation_scales_by_directness():
    claims_by_id = {"claim-1": _claim("claim-1", 0.8, "high")}

    direct = score_interpretation(
        ["claim-1"], claims_by_id=claims_by_id, directness="direct_statement"
    )
    inferred = score_interpretation(
        ["claim-1"], claims_by_id=claims_by_id, directness="inferred"
    )

    assert direct.score == pytest.approx(0.8 * 1.0)
    assert inferred.score == pytest.approx(0.8 * 0.4)
    assert inferred.score < direct.score


def test_score_interpretation_uses_limiting_claim():
    claims_by_id = {
        "claim-high": _claim("claim-high", 0.9, "high"),
        "claim-low": _claim("claim-low", 0.2, "low"),
    }

    confidence = score_interpretation(
        ["claim-high", "claim-low"],
        claims_by_id=claims_by_id,
        directness="direct_statement",
    )

    assert confidence.score == pytest.approx(0.2)
    assert confidence.band == "low"


def test_score_interpretation_rejects_unknown_claim_id():
    with pytest.raises(ValueError, match="Unknown supporting claim_id"):
        score_interpretation(
            ["no-such-claim"], claims_by_id={}, directness="direct_statement"
        )

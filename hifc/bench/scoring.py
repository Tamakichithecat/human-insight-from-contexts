from __future__ import annotations

from dataclasses import dataclass

from hifc.bench.models import PredictionRecord, ResultRecord

_DECIDED_VERDICTS = {"VALID", "INVALID"}


@dataclass
class BenchMetrics:
    total: int
    decided: int
    precision: float | None
    coverage: float
    calibration: float | None


def score_results(
    results: list[ResultRecord],
    predictions: dict[tuple[str, str], PredictionRecord] | None = None,
) -> BenchMetrics:
    """Compute precision/coverage/calibration (DESIGN.md §7.3).

    UNVERIFIABLE verdicts are excluded from the precision denominator (they are
    still counted in ``total`` for coverage). Calibration compares precision
    within the high- vs low-confidence prediction bands, and is None when there
    are not enough judged predictions in both bands to compute it.

    ``predictions`` is keyed by (case_id, prediction_id) since task/prediction
    ids are only unique within a single case. When supplied, any result whose
    (case_id, prediction_id) has no matching prediction record is excluded
    from every metric (not just calibration): ``hifc bench judge`` already
    refuses to save such verdicts, but this is defense in depth against
    results.jsonl containing untraceable/foreign entries (e.g. hand-edited,
    or written before that guard existed) so they cannot silently corrupt
    precision or coverage. Pass ``predictions=None`` only when the caller has
    already guaranteed every result corresponds to a real prediction.
    """
    known_results = (
        [r for r in results if (r.case_id, r.prediction_id) in predictions]
        if predictions is not None
        else results
    )

    total = len(known_results)
    decided = [r for r in known_results if r.verdict in _DECIDED_VERDICTS]
    precision = _precision(decided)
    coverage = len(decided) / total if total else 0.0

    calibration = None
    if predictions:
        high = [r for r in decided if _band(r, predictions) == "high"]
        low = [r for r in decided if _band(r, predictions) == "low"]
        high_precision = _precision(high)
        low_precision = _precision(low)
        if high_precision is not None and low_precision is not None:
            calibration = high_precision - low_precision

    return BenchMetrics(
        total=total,
        decided=len(decided),
        precision=precision,
        coverage=coverage,
        calibration=calibration,
    )


def _precision(results: list[ResultRecord]) -> float | None:
    if not results:
        return None
    valid = sum(1 for r in results if r.verdict == "VALID")
    return valid / len(results)


def _band(
    result: ResultRecord, predictions: dict[tuple[str, str], PredictionRecord]
) -> str | None:
    prediction = predictions.get((result.case_id, result.prediction_id))
    return prediction.confidence_band if prediction else None

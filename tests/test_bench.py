from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
import yaml

from hifc.bench import (
    BenchLeakError,
    BenchmarkCase,
    BenchRepository,
    PredictionRecord,
    ResultRecord,
    UnknownPredictionError,
    record_judgement,
    run_case,
    score_results,
    verify_no_leak,
    verify_persona_no_leak,
)
from hifc.llm import MockBackend
from hifc.prompts.bench.predict_prompt import PredictedItem
from hifc.storage import DataRepository


def _write_case(tmp_path, **overrides) -> tuple[BenchmarkCase, BenchRepository]:
    fields = {
        "case_id": "case-1",
        "person_id": "person-1",
        "cutoff_date": date(2026, 2, 15),
        "input_source_ids": ["src-blog", "src-interview"],
        "prediction_tasks": [
            {
                "task_id": "t1",
                "prompt": "次の四半期の公的行動を予測せよ。",
                "evaluation_window": "2026-03-01/2026-06-30",
            }
        ],
        **overrides,
    }
    case = BenchmarkCase(**fields)
    bench_repo = BenchRepository(root=tmp_path / "benchmarks")
    cases_dir = bench_repo.root / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    (cases_dir / f"{case.case_id}.yaml").write_text(
        yaml.safe_dump(case.model_dump(mode="json")), encoding="utf-8"
    )
    return case, bench_repo


def _make_repo(tmp_path, sample_sources, sample_evidence, sample_persona) -> DataRepository:
    repo = DataRepository(root=tmp_path / "data")
    for source in sample_sources:
        repo.write_source(source)
    repo.write_evidence("person-1", sample_evidence)
    repo.write_persona(sample_persona)
    return repo


def test_bench_repository_round_trips_case(tmp_path):
    case, bench_repo = _write_case(tmp_path)
    loaded = bench_repo.read_case("case-1")
    assert loaded == case


def test_verify_no_leak_rejects_source_after_cutoff(sample_sources):
    sources_by_id = {source.source_id: source for source in sample_sources}
    case = BenchmarkCase(
        case_id="case-1",
        person_id="person-1",
        cutoff_date=date(2026, 1, 15),
        input_source_ids=["src-blog", "src-interview"],
        prediction_tasks=[
            {"task_id": "t1", "prompt": "予測せよ", "evaluation_window": "2026-02-01/2026-03-01"}
        ],
    )

    with pytest.raises(BenchLeakError, match="after cutoff_date"):
        verify_no_leak(case, sources_by_id)


def test_verify_no_leak_passes_when_all_sources_before_cutoff(sample_sources):
    sources_by_id = {source.source_id: source for source in sample_sources}
    case = BenchmarkCase(
        case_id="case-1",
        person_id="person-1",
        cutoff_date=date(2026, 2, 15),
        input_source_ids=["src-blog", "src-interview"],
        prediction_tasks=[
            {"task_id": "t1", "prompt": "予測せよ", "evaluation_window": "2026-03-01/2026-06-30"}
        ],
    )

    verify_no_leak(case, sources_by_id)  # must not raise


def test_run_case_writes_predictions(tmp_path, sample_sources, sample_evidence, sample_persona):
    repo = _make_repo(tmp_path, sample_sources, sample_evidence, sample_persona)
    case, bench_repo = _write_case(tmp_path)

    predicted = PredictedItem(
        prediction_text="今後も自律的な意思決定を優先する行動を取るだろう。",
        supporting_claim_ids=["claim-1"],
    )
    backend = MockBackend([predicted])

    predictions = run_case(case, repo=repo, bench_repo=bench_repo, backend=backend)

    assert len(predictions) == 1
    assert predictions[0].confidence_band == "medium"
    stored = bench_repo.read_predictions("case-1")
    assert stored["t1"].prediction_text == predicted.prediction_text


def test_run_case_raises_on_leaked_source(
    tmp_path, sample_sources, sample_evidence, sample_persona
):
    repo = _make_repo(tmp_path, sample_sources, sample_evidence, sample_persona)
    case, bench_repo = _write_case(tmp_path, cutoff_date=date(2026, 1, 15))
    backend = MockBackend([])

    with pytest.raises(BenchLeakError):
        run_case(case, repo=repo, bench_repo=bench_repo, backend=backend)


def test_verify_persona_no_leak_rejects_source_manifest_after_cutoff(
    sample_sources, sample_evidence, sample_persona
):
    # src-interview is published 2026-02-01, which is after this cutoff, even
    # though it is *not* one of the case's declared input_source_ids -- the
    # persona's own source_manifest is what must be checked.
    sources_by_id = {source.source_id: source for source in sample_sources}
    evidence_by_id = {item.evidence_id: item for item in sample_evidence}
    case = BenchmarkCase(
        case_id="case-1",
        person_id="person-1",
        cutoff_date=date(2026, 1, 15),
        input_source_ids=["src-blog"],
        prediction_tasks=[
            {"task_id": "t1", "prompt": "予測せよ", "evaluation_window": "2026-02-01/2026-03-01"}
        ],
    )

    verify_no_leak(case, sources_by_id)  # passes: declared input sources are fine

    with pytest.raises(BenchLeakError, match="source_manifest"):
        verify_persona_no_leak(
            case, sample_persona, sources=sources_by_id, evidence=evidence_by_id
        )


def test_run_case_raises_when_latest_persona_postdates_cutoff_even_if_case_inputs_do_not(
    tmp_path, sample_sources, sample_evidence, sample_persona
):
    """Regression test for Reviewer1 finding: `hifc bench run` must not trust
    the case's declared input_source_ids alone -- it must also check whatever
    persona/source/evidence/claim chain is actually used for prediction,
    since the latest persona can be rebuilt with post-cutoff sources
    independently of the case definition."""
    repo = _make_repo(tmp_path, sample_sources, sample_evidence, sample_persona)
    case, bench_repo = _write_case(
        tmp_path, cutoff_date=date(2026, 1, 15), input_source_ids=["src-blog"]
    )
    backend = MockBackend([])

    with pytest.raises(BenchLeakError, match="source_manifest"):
        run_case(case, repo=repo, bench_repo=bench_repo, backend=backend)
    assert not backend.calls, "must refuse before making any LLM call"


def test_score_results_computes_precision_coverage_calibration():
    predictions = {
        ("case-1", "t1"): PredictionRecord(
            case_id="case-1",
            task_id="t1",
            persona_version=1,
            prediction_text="p1",
            supporting_claim_ids=["claim-1"],
            confidence_band="high",
            generated_at=datetime(2026, 4, 1, tzinfo=UTC),
        ),
        ("case-1", "t2"): PredictionRecord(
            case_id="case-1",
            task_id="t2",
            persona_version=1,
            prediction_text="p2",
            supporting_claim_ids=["claim-1"],
            confidence_band="low",
            generated_at=datetime(2026, 4, 1, tzinfo=UTC),
        ),
        ("case-1", "t3"): PredictionRecord(
            case_id="case-1",
            task_id="t3",
            persona_version=1,
            prediction_text="p3",
            supporting_claim_ids=["claim-1"],
            confidence_band="medium",
            generated_at=datetime(2026, 4, 1, tzinfo=UTC),
        ),
    }
    results = [
        ResultRecord(
            case_id="case-1",
            prediction_id="t1",
            verdict="VALID",
            evidence_url="https://example.test/1",
            judge="tester",
            judged_at=datetime(2026, 7, 1, tzinfo=UTC),
        ),
        ResultRecord(
            case_id="case-1",
            prediction_id="t2",
            verdict="INVALID",
            evidence_url="https://example.test/2",
            judge="tester",
            judged_at=datetime(2026, 7, 1, tzinfo=UTC),
        ),
        ResultRecord(
            case_id="case-1",
            prediction_id="t3",
            verdict="UNVERIFIABLE",
            evidence_url="https://example.test/3",
            judge="tester",
            judged_at=datetime(2026, 7, 1, tzinfo=UTC),
        ),
    ]

    metrics = score_results(results, predictions)

    assert metrics.total == 3
    assert metrics.decided == 2
    assert metrics.precision == pytest.approx(0.5)
    assert metrics.coverage == pytest.approx(2 / 3)
    assert metrics.calibration == pytest.approx(1.0 - 0.0)


def test_score_results_excludes_result_with_no_matching_prediction():
    """Regression test for Reviewer1 finding: a judged result whose
    (case_id, prediction_id) has no corresponding prediction record must not
    be counted in any metric -- not total, not decided, not precision, not
    just calibration. This is defense in depth for results.jsonl entries that
    predate/bypass the `hifc bench judge` existence check."""
    predictions = {
        ("case-1", "t1"): PredictionRecord(
            case_id="case-1",
            task_id="t1",
            persona_version=1,
            prediction_text="p1",
            supporting_claim_ids=["claim-1"],
            confidence_band="high",
            generated_at=datetime(2026, 4, 1, tzinfo=UTC),
        ),
    }
    results = [
        ResultRecord(
            case_id="case-1",
            prediction_id="t1",
            verdict="VALID",
            evidence_url="https://example.test/1",
            judge="tester",
            judged_at=datetime(2026, 7, 1, tzinfo=UTC),
        ),
        # Never produced by `hifc bench run` -- must be ignored entirely.
        ResultRecord(
            case_id="case-1",
            prediction_id="t-unknown",
            verdict="VALID",
            evidence_url="https://example.test/fake",
            judge="tester",
            judged_at=datetime(2026, 7, 1, tzinfo=UTC),
        ),
        # Same prediction_id, but under a case that never generated it either.
        ResultRecord(
            case_id="case-2",
            prediction_id="t1",
            verdict="INVALID",
            evidence_url="https://example.test/mismatched-case",
            judge="tester",
            judged_at=datetime(2026, 7, 1, tzinfo=UTC),
        ),
    ]

    metrics = score_results(results, predictions)

    assert metrics.total == 1
    assert metrics.decided == 1
    assert metrics.precision == pytest.approx(1.0)
    assert metrics.coverage == pytest.approx(1.0)


def test_record_judgement_rejects_unknown_case_id(tmp_path):
    bench_repo = BenchRepository(root=tmp_path / "benchmarks")

    with pytest.raises(UnknownPredictionError, match="Unknown case_id"):
        record_judgement(
            "no-such-case",
            "t1",
            verdict="VALID",
            evidence_url="https://example.test/1",
            judge="tester",
            bench_repo=bench_repo,
        )
    assert bench_repo.read_results() == []


def test_record_judgement_rejects_unknown_prediction_id(tmp_path):
    case, bench_repo = _write_case(tmp_path)
    # `hifc bench run` never ran, so no predictions/case-1.jsonl exists yet.

    with pytest.raises(UnknownPredictionError, match="No prediction 't-unknown'"):
        record_judgement(
            case.case_id,
            "t-unknown",
            verdict="VALID",
            evidence_url="https://example.test/1",
            judge="tester",
            bench_repo=bench_repo,
        )
    assert bench_repo.read_results() == []


def test_record_judgement_rejects_prediction_id_from_a_different_case(tmp_path):
    _, bench_repo = _write_case(tmp_path)
    other_case, _ = _write_case(tmp_path, case_id="case-2")
    # case-2 has its own predictions file with task_id "t1"...
    bench_repo.write_predictions(
        other_case.case_id,
        [
            PredictionRecord(
                case_id=other_case.case_id,
                task_id="t1",
                persona_version=1,
                prediction_text="p1",
                supporting_claim_ids=["claim-1"],
                confidence_band="high",
                generated_at=datetime(2026, 4, 1, tzinfo=UTC),
            )
        ],
    )

    # ...but case-1 never generated a "t1" prediction, so judging it there must fail.
    with pytest.raises(UnknownPredictionError, match="No prediction 't1'"):
        record_judgement(
            "case-1",
            "t1",
            verdict="VALID",
            evidence_url="https://example.test/1",
            judge="tester",
            bench_repo=bench_repo,
        )
    assert bench_repo.read_results() == []


def test_record_judgement_succeeds_for_known_prediction(tmp_path):
    case, bench_repo = _write_case(tmp_path)
    bench_repo.write_predictions(
        case.case_id,
        [
            PredictionRecord(
                case_id=case.case_id,
                task_id="t1",
                persona_version=1,
                prediction_text="p1",
                supporting_claim_ids=["claim-1"],
                confidence_band="high",
                generated_at=datetime(2026, 4, 1, tzinfo=UTC),
            )
        ],
    )

    record_judgement(
        case.case_id,
        "t1",
        verdict="VALID",
        evidence_url="https://example.test/1",
        judge="tester",
        bench_repo=bench_repo,
    )

    results = bench_repo.read_results(case.case_id)
    assert len(results) == 1
    assert results[0].prediction_id == "t1"
    assert results[0].verdict == "VALID"

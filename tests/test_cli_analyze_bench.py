from __future__ import annotations

from datetime import date

import yaml
from typer.testing import CliRunner

import hifc.cli.analyze as analyze_cli
import hifc.cli.bench as bench_cli
from hifc.bench import BenchmarkCase
from hifc.cli.app import app
from hifc.llm import MockBackend
from hifc.prompts.analysis.interpret_prompt import InterpretedSegmentItem
from hifc.prompts.analysis.segment_prompt import SegmentationResult, SegmentItem
from hifc.prompts.analysis.synthesize_prompt import OverallSynthesisResult
from hifc.prompts.bench.predict_prompt import PredictedItem
from hifc.storage import DataRepository

runner = CliRunner()


def _seed_persona(tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona):
    monkeypatch.chdir(tmp_path)
    repo = DataRepository()
    for source in sample_sources:
        repo.write_source(source)
    repo.write_evidence("person-1", sample_evidence)
    repo.write_persona(sample_persona)
    return repo


def test_analyze_cli_writes_report(
    tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona
):
    _seed_persona(tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona)

    backend = MockBackend(
        [
            SegmentationResult(segments=[SegmentItem(text="検討します。", locator="paragraph:1")]),
            InterpretedSegmentItem(
                surface_meaning="社内で検討する。",
                inferred_intent="裁量を確保したい可能性がある。",
                supporting_claim_ids=["claim-1"],
                directness="inferred",
                misread_risk="先送りと誤読するリスク。",
            ),
            OverallSynthesisResult(overall_reading="自律性重視の姿勢が見える。"),
        ]
    )
    monkeypatch.setattr(analyze_cli, "backend_from_env", lambda: backend)

    result = runner.invoke(
        app, ["analyze", "person-1", "--input", "-"], input="検討します。"
    )

    assert result.exit_code == 0, result.output
    assert "wrote" in result.output


def test_bench_run_judge_score_round_trip(
    tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona
):
    _seed_persona(tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona)

    case = BenchmarkCase(
        case_id="case-1",
        person_id="person-1",
        cutoff_date=date(2026, 2, 15),
        input_source_ids=["src-blog", "src-interview"],
        prediction_tasks=[
            {"task_id": "t1", "prompt": "予測せよ。", "evaluation_window": "2026-03-01/2026-06-30"}
        ],
    )
    cases_dir = tmp_path / "benchmarks" / "cases"
    cases_dir.mkdir(parents=True)
    (cases_dir / "case-1.yaml").write_text(
        yaml.safe_dump(case.model_dump(mode="json")), encoding="utf-8"
    )

    backend = MockBackend(
        [
            PredictedItem(
                prediction_text="自律的な決定を優先するだろう。",
                supporting_claim_ids=["claim-1"],
            )
        ]
    )
    monkeypatch.setattr(bench_cli, "backend_from_env", lambda: backend)

    run_result = runner.invoke(app, ["bench", "run", "case-1"])
    assert run_result.exit_code == 0, run_result.output
    assert "generated 1 prediction" in run_result.output

    judge_result = runner.invoke(
        app,
        [
            "bench",
            "judge",
            "case-1",
            "t1",
            "--verdict",
            "VALID",
            "--evidence-url",
            "https://example.test/outcome",
            "--judge",
            "tester",
        ],
    )
    assert judge_result.exit_code == 0, judge_result.output

    score_result = runner.invoke(app, ["bench", "score", "case-1"])
    assert score_result.exit_code == 0, score_result.output
    assert "precision: 1.00" in score_result.output
    assert "coverage: 1.00" in score_result.output


def test_bench_judge_rejects_unknown_prediction_and_case(
    tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona
):
    """Regression test for Reviewer1 finding: `hifc bench judge` must refuse to
    save a verdict for a case/prediction_id that `hifc bench run` never
    produced, and such a rejected verdict must not appear in `hifc bench score`."""
    _seed_persona(tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona)

    case = BenchmarkCase(
        case_id="case-1",
        person_id="person-1",
        cutoff_date=date(2026, 2, 15),
        input_source_ids=["src-blog", "src-interview"],
        prediction_tasks=[
            {"task_id": "t1", "prompt": "予測せよ。", "evaluation_window": "2026-03-01/2026-06-30"}
        ],
    )
    cases_dir = tmp_path / "benchmarks" / "cases"
    cases_dir.mkdir(parents=True)
    (cases_dir / "case-1.yaml").write_text(
        yaml.safe_dump(case.model_dump(mode="json")), encoding="utf-8"
    )

    backend = MockBackend(
        [
            PredictedItem(
                prediction_text="自律的な決定を優先するだろう。",
                supporting_claim_ids=["claim-1"],
            )
        ]
    )
    monkeypatch.setattr(bench_cli, "backend_from_env", lambda: backend)

    run_result = runner.invoke(app, ["bench", "run", "case-1"])
    assert run_result.exit_code == 0, run_result.output

    # Unknown task_id under a real case.
    bad_task_result = runner.invoke(
        app,
        [
            "bench",
            "judge",
            "case-1",
            "t-unknown",
            "--verdict",
            "VALID",
            "--evidence-url",
            "https://example.test/fake",
            "--judge",
            "tester",
        ],
    )
    assert bad_task_result.exit_code == 1
    assert "bench judge failed" in bad_task_result.output

    # Unknown case_id entirely.
    bad_case_result = runner.invoke(
        app,
        [
            "bench",
            "judge",
            "no-such-case",
            "t1",
            "--verdict",
            "VALID",
            "--evidence-url",
            "https://example.test/fake",
            "--judge",
            "tester",
        ],
    )
    assert bad_case_result.exit_code == 1
    assert "bench judge failed" in bad_case_result.output

    # Neither bogus verdict should be judged, so no score can be computed yet.
    score_result = runner.invoke(app, ["bench", "score", "case-1"])
    assert score_result.exit_code == 1
    assert "no judged results found" in score_result.output

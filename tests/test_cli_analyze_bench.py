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


def test_analyze_cli_refuses_to_overwrite_conflicting_source_metadata(
    tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona
):
    """Regression test for Developer2's consultation item (commit 57acd2e):
    `hifc analyze` must route meeting-note ingestion through
    hifc.ingest.write_source_safely, the same guard the ingest CLI uses, so
    re-ingesting identical content under different metadata is refused
    instead of silently overwriting the earlier SourceDocument."""
    _seed_persona(tmp_path, monkeypatch, sample_sources, sample_evidence, sample_persona)

    meeting_text = "検討します。"
    note_path = tmp_path / "note.txt"
    note_path.write_text(meeting_text, encoding="utf-8")

    backend = MockBackend(
        [
            SegmentationResult(segments=[SegmentItem(text=meeting_text, locator="paragraph:1")]),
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

    # First ingestion: via file (origin=str(note_path), title="note").
    first = runner.invoke(app, ["analyze", "person-1", "--input", str(note_path)])
    assert first.exit_code == 0, first.output

    sources_after_first = DataRepository().read_sources("person-1")
    original_source = next(
        s for s in sources_after_first.values() if s.raw_text == meeting_text
    )
    assert original_source.origin == str(note_path)

    # Second ingestion: identical raw_text via stdin paste (origin="paste",
    # title=None) -- same content_hash-derived source_id, conflicting metadata.
    second = runner.invoke(app, ["analyze", "person-1", "--input", "-"], input=meeting_text)

    assert second.exit_code == 1
    assert "analyze failed" in second.output

    sources_after_second = DataRepository().read_sources("person-1")
    unchanged_source = next(
        s for s in sources_after_second.values() if s.raw_text == meeting_text
    )
    assert unchanged_source.origin == str(note_path), "original source must not be overwritten"
    assert unchanged_source == original_source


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

from __future__ import annotations

import os
from typing import Annotated

import typer

from hifc.bench import (
    BenchLeakError,
    BenchRepository,
    BenchStorageError,
    UnknownPredictionError,
    Verdict,
    record_judgement,
    run_case,
    score_results,
)
from hifc.llm import backend_from_env
from hifc.storage import DataRepository

app = typer.Typer(
    name="bench", help="Run and score retrospective benchmark cases.", no_args_is_help=True
)


def _repo() -> DataRepository:
    return DataRepository()


def _bench_repo() -> BenchRepository:
    return BenchRepository()


@app.command("run")
def bench_run(case_id: Annotated[str, typer.Argument(help="case_id")]) -> None:
    bench_repo = _bench_repo()
    try:
        case = bench_repo.read_case(case_id)
    except (FileNotFoundError, BenchStorageError) as exc:
        typer.echo(f"bench run failed: {exc}", err=True)
        raise typer.Exit(1) from exc

    backend = backend_from_env()
    try:
        predictions = run_case(case, repo=_repo(), bench_repo=bench_repo, backend=backend)
    except (BenchLeakError, FileNotFoundError) as exc:
        typer.echo(f"bench run failed: {exc}", err=True)
        raise typer.Exit(1) from exc

    typer.echo(f"generated {len(predictions)} prediction(s) for case {case_id}")
    for prediction in predictions:
        typer.echo(
            f"  - {prediction.task_id} [{prediction.confidence_band}]: "
            f"{prediction.prediction_text}"
        )


@app.command("judge")
def bench_judge(
    case_id: Annotated[str, typer.Argument(help="case_id")],
    task_id: Annotated[str, typer.Argument(help="task_id / prediction_id")],
    verdict: Annotated[Verdict, typer.Option("--verdict")],
    evidence_url: Annotated[str, typer.Option("--evidence-url", help="URL backing this verdict")],
    judge: Annotated[str | None, typer.Option("--judge", help="judge name")] = None,
) -> None:
    bench_repo = _bench_repo()
    try:
        record_judgement(
            case_id,
            task_id,
            verdict=verdict,
            evidence_url=evidence_url,
            judge=judge or os.getenv("USER", "human"),
            bench_repo=bench_repo,
        )
    except UnknownPredictionError as exc:
        typer.echo(f"bench judge failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"recorded verdict for {case_id}/{task_id}")


@app.command("score")
def bench_score(
    case_id: Annotated[str | None, typer.Argument(help="case_id (all cases if omitted)")] = None,
) -> None:
    bench_repo = _bench_repo()
    results = bench_repo.read_results(case_id)
    if not results:
        typer.echo("no judged results found")
        raise typer.Exit(1)

    case_ids = {result.case_id for result in results}
    predictions = {
        (cid, task_id): record
        for cid in case_ids
        for task_id, record in bench_repo.read_predictions(cid).items()
    }

    metrics = score_results(results, predictions)
    typer.echo(f"total: {metrics.total}")
    typer.echo(f"decided: {metrics.decided}")
    typer.echo(f"coverage: {metrics.coverage:.2f}")
    precision_text = f"{metrics.precision:.2f}" if metrics.precision is not None else "n/a"
    typer.echo(f"precision: {precision_text}")
    calibration_text = f"{metrics.calibration:.2f}" if metrics.calibration is not None else "n/a"
    typer.echo(f"calibration: {calibration_text}")

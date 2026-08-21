from __future__ import annotations

import os
import sys
from typing import Annotated

import typer

from hifc.analysis import AnalysisError, analyze_meeting_note
from hifc.ingest import (
    IngestError,
    build_source_from_file,
    build_source_from_paste,
    build_source_from_url,
    write_source_safely,
)
from hifc.llm import backend_from_env
from hifc.storage import DataRepository


def _repo() -> DataRepository:
    return DataRepository()


def _ingest_meeting_note(input_value: str, person_id: str):
    """Build (but do not yet persist) a meeting_note SourceDocument from --input.

    Reuses the §4 ingestion paths (file/URL/paste) with source_type=meeting_note,
    per DESIGN.md §6.1.
    """
    if input_value == "-":
        raw_text = sys.stdin.read()
        if not raw_text.strip():
            typer.echo("no text provided on stdin", err=True)
            raise typer.Exit(1)
        return build_source_from_paste(
            person_id=person_id,
            raw_text=raw_text,
            source_type="meeting_note",
            author_perspective="third_party",
        )
    if input_value.startswith("http://") or input_value.startswith("https://"):
        return build_source_from_url(
            input_value,
            person_id=person_id,
            source_type="meeting_note",
            author_perspective="third_party",
        )
    return build_source_from_file(
        input_value,
        person_id=person_id,
        source_type="meeting_note",
        author_perspective="third_party",
    )


def analyze(
    person: Annotated[str, typer.Argument(help="person_id")],
    input_value: Annotated[
        str, typer.Option("--input", help="meeting note file path, URL, or '-' for stdin")
    ],
    persona_version: Annotated[
        int | None, typer.Option("--persona-version", help="persona version (default: latest)")
    ] = None,
) -> None:
    repo = _repo()
    try:
        meeting_source = _ingest_meeting_note(input_value, person)
        write_source_safely(repo, meeting_source)
    except IngestError as exc:
        typer.echo(f"analyze failed: {exc}", err=True)
        raise typer.Exit(1) from exc

    backend = backend_from_env()
    model_id = getattr(backend, "model", None) or os.getenv("HIFC_LLM_BACKEND", "claude")
    try:
        result = analyze_meeting_note(
            person,
            meeting_source,
            repo=repo,
            backend=backend,
            model_id=str(model_id),
            persona_version=persona_version,
        )
    except (AnalysisError, FileNotFoundError) as exc:
        typer.echo(f"analyze failed: {exc}", err=True)
        raise typer.Exit(1) from exc

    typer.echo(f"wrote {result.json_path}")
    typer.echo(f"wrote {result.md_path}")
    if result.report.risk_alerts:
        typer.echo("risk_alerts:")
        for alert in result.report.risk_alerts:
            typer.echo(f"  - {alert}")

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from hifc.ingest import (
    IngestError,
    YoutubeTranscriptUnavailable,
    build_source_from_file,
    build_source_from_paste,
    build_source_from_url,
    build_source_from_youtube,
    load_csv_sources,
    run_folder_ingest,
    write_source_safely,
)
from hifc.schemas.folder_manifest import FolderDiffResult
from hifc.schemas.source import AuthorPerspective, SourceType
from hifc.storage import DataRepository

app = typer.Typer(name="ingest", help="Ingest source documents for a person.", no_args_is_help=True)


def _repo() -> DataRepository:
    return DataRepository()


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        typer.echo(f"invalid --date {value!r}, expected YYYY-MM-DD", err=True)
        raise typer.Exit(1) from exc


@app.command("url")
def ingest_url(
    url: Annotated[str, typer.Argument(help="Article/blog URL to fetch and extract.")],
    person: Annotated[str, typer.Option("--person", help="person_id")],
    source_type: Annotated[SourceType, typer.Option("--type", help="source_type")],
    perspective: Annotated[AuthorPerspective, typer.Option("--perspective")] = "third_party",
    published: Annotated[
        str | None, typer.Option("--date", help="published date (YYYY-MM-DD)")
    ] = None,
) -> None:
    try:
        source = build_source_from_url(
            url,
            person_id=person,
            source_type=source_type,
            author_perspective=perspective,
            published_at=_parse_date(published),
        )
        path = write_source_safely(_repo(), source)
    except IngestError as exc:
        typer.echo(f"ingest failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"wrote {path} (source_id={source.source_id})")


@app.command("file")
def ingest_file(
    path: Annotated[Path, typer.Argument(help=".txt/.md/.pdf file to ingest.")],
    person: Annotated[str, typer.Option("--person")],
    source_type: Annotated[SourceType, typer.Option("--type")],
    perspective: Annotated[AuthorPerspective, typer.Option("--perspective")] = "third_party",
    published: Annotated[str | None, typer.Option("--date")] = None,
) -> None:
    try:
        source = build_source_from_file(
            path,
            person_id=person,
            source_type=source_type,
            author_perspective=perspective,
            published_at=_parse_date(published),
        )
        written = write_source_safely(_repo(), source)
    except IngestError as exc:
        typer.echo(f"ingest failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"wrote {written} (source_id={source.source_id})")


_CSV_HELP = "CSV with columns: text,date,source_type,origin,author_perspective,title."


@app.command("csv")
def ingest_csv(
    path: Annotated[Path, typer.Argument(help=_CSV_HELP)],
    person: Annotated[str, typer.Option("--person")],
    default_type: Annotated[
        SourceType | None, typer.Option("--type", help="default source_type for rows that omit it")
    ] = None,
    default_perspective: Annotated[
        AuthorPerspective | None,
        typer.Option("--perspective", help="default author_perspective for rows that omit it"),
    ] = None,
) -> None:
    repo = _repo()
    try:
        sources = load_csv_sources(
            path,
            person_id=person,
            default_source_type=default_type,
            default_author_perspective=default_perspective,
        )
        for source in sources:
            written = write_source_safely(repo, source)
            typer.echo(f"wrote {written} (source_id={source.source_id})")
    except IngestError as exc:
        typer.echo(f"ingest failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"ingested {len(sources)} row(s) from {path}")


@app.command("paste")
def ingest_paste(
    person: Annotated[str, typer.Option("--person")],
    source_type: Annotated[SourceType, typer.Option("--type")],
    perspective: Annotated[AuthorPerspective, typer.Option("--perspective")],
    published: Annotated[str | None, typer.Option("--date")] = None,
    title: Annotated[str | None, typer.Option("--title")] = None,
    text: Annotated[
        str | None,
        typer.Option("--text", help="text content; omit to read from stdin (YouTube fallback)"),
    ] = None,
) -> None:
    raw_text = text if text is not None else sys.stdin.read()
    if not raw_text.strip():
        typer.echo("no text provided (pass --text or pipe content via stdin)", err=True)
        raise typer.Exit(1)
    try:
        source = build_source_from_paste(
            person_id=person,
            raw_text=raw_text,
            source_type=source_type,
            author_perspective=perspective,
            title=title,
            published_at=_parse_date(published),
        )
        written = write_source_safely(_repo(), source)
    except (ValueError, IngestError) as exc:
        typer.echo(f"ingest failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"wrote {written} (source_id={source.source_id})")


@app.command("youtube")
def ingest_youtube(
    url: Annotated[str, typer.Argument(help="YouTube video URL or video id.")],
    person: Annotated[str, typer.Option("--person")],
    perspective: Annotated[AuthorPerspective, typer.Option("--perspective")] = "first_person",
    published: Annotated[str | None, typer.Option("--date")] = None,
) -> None:
    try:
        source = build_source_from_youtube(
            url,
            person_id=person,
            author_perspective=perspective,
            published_at=_parse_date(published),
        )
    except YoutubeTranscriptUnavailable as exc:
        typer.echo(f"YouTube transcript unavailable: {exc}", err=True)
        typer.echo(
            "fallback: copy the transcript manually and run "
            "`hifc ingest paste --type video_transcript --person ... --text ...`",
            err=True,
        )
        raise typer.Exit(1) from exc
    try:
        written = write_source_safely(_repo(), source)
    except IngestError as exc:
        typer.echo(f"ingest failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"wrote {written} (source_id={source.source_id})")


_DIFF_SECTIONS = (
    ("added", "NEW:", "+"),
    ("changed", "MODIFIED:", "~"),
    ("unchanged", "UNCHANGED:", "-"),
    ("deleted", "DELETED:", "-"),
    ("error", "ERROR:", "!"),
)


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    return f"{size / 1024:.1f} KB"


def _print_diff_sections(diff: FolderDiffResult) -> None:
    by_status: dict[str, list] = {status: [] for status, _, _ in _DIFF_SECTIONS}
    for entry in diff.entries:
        by_status[entry.diff_status].append(entry)

    for status, header, marker in _DIFF_SECTIONS:
        entries = by_status[status]
        if not entries:
            continue
        typer.echo(header)
        for entry in entries:
            if status == "changed":
                typer.echo(f"  {marker} {entry.relative_path} (hash changed)")
            elif status == "deleted":
                typer.echo(
                    f"  {marker} {entry.relative_path} (marked deleted; source data retained)"
                )
            elif status == "error":
                typer.echo(f"  {marker} {entry.relative_path} ({entry.error_msg})")
            else:
                typer.echo(f"  {marker} {entry.relative_path}")


@app.command("folder")
def ingest_folder(
    path: Annotated[
        Path | None,
        typer.Argument(
            help=(
                "User-owned .txt/.md/.pdf directory to scan "
                "(default: data/persons/<person>/raw/). Never pass the "
                "system-owned sources/ directory."
            )
        ),
    ] = None,
    *,
    person: Annotated[str, typer.Option("--person")],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview added/changed/deleted/error only; no writes.")
    ] = False,
) -> None:
    repo = _repo()
    folder_path = path or (repo.person_dir(person) / "raw")

    typer.echo(f"Scanning: {folder_path} (person={person})")
    typer.echo("Comparing against previous manifest...")
    typer.echo("")

    try:
        result = run_folder_ingest(folder_path, person_id=person, dry_run=dry_run, repo=repo)
    except IngestError as exc:
        typer.echo(f"folder ingest failed: {exc}", err=True)
        raise typer.Exit(1) from exc

    _print_diff_sections(result.diff)

    if dry_run:
        if result.diff.counts()["error"] > 0:
            typer.echo("")
            typer.echo(
                "dry-run: file(s) marked ERROR above would still fail without --dry-run."
            )
        return

    added_or_changed = sum(1 for e in result.diff.entries if e.diff_status in ("added", "changed"))
    typer.echo("")
    typer.echo(f"Processing {added_or_changed} file(s) (new/modified)...")
    for item in result.processed:
        typer.echo(
            f"  ✓ {item.relative_path} → {item.source_id} "
            f"({item.detected_type}, {_format_bytes(item.bytes)}, {item.chunks} chunks)"
        )
    for item in result.failed:
        typer.echo(f"  ✗ {item.relative_path} ({item.error_msg})")

    typer.echo("")
    typer.echo(f"Manifest updated: {result.manifest_path}")
    summary = f"{len(result.processed)} succeeded, {len(result.failed)} failed"
    if result.failed:
        summary += " (see manifest for details)"
    summary += f", {len(result.deleted_paths)} marked deleted."
    typer.echo(summary)
    typer.echo(f"Next: run `hifc persona build {person}` to incorporate new sources.")

    if result.had_errors:
        raise typer.Exit(1)

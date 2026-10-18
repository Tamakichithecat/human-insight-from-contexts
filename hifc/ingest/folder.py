from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from hifc.ingest.build import build_source_document
from hifc.ingest.detect import AUTHOR_PERSPECTIVE_DEFAULT, detect_language, detect_source_type
from hifc.ingest.errors import FolderIngestError, IngestError
from hifc.ingest.file_source import _PDF_SUFFIXES, _TEXT_SUFFIXES, extract_pdf_text
from hifc.ingest.folder_manifest_io import (
    compute_diff,
    read_folder_manifest,
    reject_system_sources_folder,
    write_folder_manifest,
)
from hifc.ingest.persist import write_source_safely
from hifc.schemas.folder_manifest import (
    FolderDiffResult,
    FolderManifest,
    FolderManifestEntry,
    FolderManifestStats,
)
from hifc.storage import DataRepository, source_content_hash

_ALLOWED_SUFFIXES = _TEXT_SUFFIXES | _PDF_SUFFIXES


@dataclass
class ProcessedFile:
    relative_path: str
    source_id: str
    detected_type: str
    bytes: int
    chunks: int


@dataclass
class FailedFile:
    relative_path: str
    error_msg: str


@dataclass
class FolderIngestResult:
    diff: FolderDiffResult
    dry_run: bool
    processed: list[ProcessedFile] = field(default_factory=list)
    failed: list[FailedFile] = field(default_factory=list)
    deleted_paths: list[str] = field(default_factory=list)
    manifest: FolderManifest | None = None
    manifest_path: Path | None = None

    @property
    def had_errors(self) -> bool:
        return bool(self.failed) or self.diff.counts()["error"] > 0


def run_folder_ingest(
    path: Path | str,
    *,
    person_id: str,
    dry_run: bool = False,
    repo: DataRepository | None = None,
) -> FolderIngestResult:
    """Batch-ingest a directory of .txt/.md/.pdf files (DESIGN_FOLDER_INGEST.md §4)."""
    repo = repo or DataRepository()
    folder_path = Path(path)

    _reject_parent_traversal(folder_path)
    reject_system_sources_folder(folder_path, person_id=person_id, repository=repo)

    if not dry_run:
        folder_path.mkdir(parents=True, exist_ok=True)

    previous = read_folder_manifest(folder_path)
    _validate_previous_manifest(previous, folder_path=folder_path, person_id=person_id)

    raw_texts: dict[str, str] = {}
    current_files: dict[str, str] = {}
    read_errors: dict[str, str] = {}
    scan_errors: dict[str, str] = {}

    if folder_path.exists():
        file_paths, scan_errors = _walk_files(folder_path)
        read_errors.update(scan_errors)
        for file_path in file_paths:
            relative_path = file_path.relative_to(folder_path).as_posix()
            try:
                raw_text = _read_raw_text(file_path)
                normalized = raw_text.strip()
                if not normalized:
                    raise IngestError(f"{relative_path}: file is empty")
            except IngestError as exc:
                read_errors[relative_path] = str(exc)
                continue
            raw_texts[relative_path] = raw_text
            current_files[relative_path] = source_content_hash(normalized)

    _preserve_unscanned_entries(previous, scan_errors, current_files)
    diff = compute_diff(previous, current_files, read_errors)

    if dry_run:
        return FolderIngestResult(diff=diff, dry_run=True)

    previous_by_path = (
        {entry.relative_path: entry for entry in previous.entries} if previous else {}
    )
    now = datetime.now(UTC)
    # Error entries describe the current scan, not permanent audit tombstones.
    # A recurring error is added again from this run's diff; a recovered or
    # removed path disappears. Active and deleted entries retain their history.
    entries_by_path: dict[str, FolderManifestEntry] = {
        path: entry for path, entry in previous_by_path.items() if entry.status != "error"
    }

    processed: list[ProcessedFile] = []
    failed: list[FailedFile] = []
    deleted_paths: list[str] = []

    for diff_entry in diff.entries:
        rel = diff_entry.relative_path
        existing = previous_by_path.get(rel)

        if diff_entry.diff_status in ("added", "changed"):
            raw_text = raw_texts[rel]
            file_path = folder_path / rel
            try:
                source_type, inferred_from = detect_source_type(rel)
                language = detect_language(raw_text)
                source = build_source_document(
                    person_id=person_id,
                    raw_text=raw_text,
                    source_type=source_type,
                    origin=str(file_path),
                    author_perspective=AUTHOR_PERSPECTIVE_DEFAULT,
                    title=file_path.stem,
                    language=language,
                )
                write_source_safely(repo, source)
            # A batch must preserve partial success: validation, persistence, and
            # other per-file failures are recorded while remaining files continue.
            # Manifest I/O intentionally remains outside this catch and is fatal.
            except Exception as exc:
                failed.append(FailedFile(relative_path=rel, error_msg=str(exc)))
                entries_by_path[rel] = _carry_forward_entry(
                    rel,
                    existing,
                    status="error",
                    content_hash=(
                        existing.content_hash
                        if existing and existing.source_id is not None
                        else diff_entry.current_content_hash
                    ),
                    error_msg=str(exc),
                )
                continue

            byte_count = len(raw_text.encode("utf-8"))
            chunk_count = len(source.chunks)
            entries_by_path[rel] = FolderManifestEntry(
                relative_path=rel,
                status="active",
                content_hash=source.content_hash,
                source_id=source.source_id,
                detected_type=source_type,
                inferred_from=inferred_from,
                bytes=byte_count,
                chunks=chunk_count,
                first_ingested_at=(
                    existing.first_ingested_at if existing and existing.first_ingested_at else now
                ),
                last_ingested_at=now,
            )
            processed.append(
                ProcessedFile(
                    relative_path=rel,
                    source_id=source.source_id,
                    detected_type=source_type,
                    bytes=byte_count,
                    chunks=chunk_count,
                )
            )

        elif diff_entry.diff_status == "unchanged":
            continue

        elif diff_entry.diff_status == "deleted":
            deleted_paths.append(rel)
            deleted_hash = existing.content_hash if existing else diff_entry.previous_content_hash
            entries_by_path[rel] = _carry_forward_entry(
                rel,
                existing,
                status="deleted",
                content_hash=deleted_hash,
                deleted_at=now,
            )

        elif diff_entry.diff_status == "error":
            error_msg = diff_entry.error_msg or "read error"
            failed.append(FailedFile(relative_path=rel, error_msg=error_msg))
            entries_by_path[rel] = _carry_forward_entry(
                rel,
                existing,
                status="error",
                content_hash=diff_entry.previous_content_hash,
                error_msg=diff_entry.error_msg,
            )

    entries = sorted(entries_by_path.values(), key=lambda entry: entry.relative_path)
    manifest = FolderManifest(
        person_id=person_id,
        folder_path=str(folder_path.resolve(strict=False)),
        last_run_at=now,
        entries=entries,
        stats=FolderManifestStats(
            total_active=sum(1 for e in entries if e.status == "active"),
            total_deleted=sum(1 for e in entries if e.status == "deleted"),
            total_error=sum(1 for e in entries if e.status == "error"),
            total_bytes=sum(e.bytes or 0 for e in entries if e.status == "active"),
            total_chunks=sum(e.chunks or 0 for e in entries if e.status == "active"),
        ),
    )
    manifest_path = write_folder_manifest(folder_path, manifest)

    return FolderIngestResult(
        diff=diff,
        dry_run=False,
        processed=processed,
        failed=failed,
        deleted_paths=deleted_paths,
        manifest=manifest,
        manifest_path=manifest_path,
    )


def _carry_forward_entry(
    relative_path: str,
    existing: FolderManifestEntry | None,
    *,
    status: str,
    content_hash: str | None,
    error_msg: str | None = None,
    deleted_at: datetime | None = None,
) -> FolderManifestEntry:
    return FolderManifestEntry(
        relative_path=relative_path,
        status=status,
        content_hash=content_hash,
        source_id=existing.source_id if existing else None,
        detected_type=existing.detected_type if existing else None,
        inferred_from=existing.inferred_from if existing else None,
        bytes=existing.bytes if existing else None,
        chunks=existing.chunks if existing else None,
        first_ingested_at=existing.first_ingested_at if existing else None,
        last_ingested_at=existing.last_ingested_at if existing else None,
        deleted_at=deleted_at,
        error_msg=error_msg,
    )


def _walk_files(folder_path: Path) -> tuple[list[Path], dict[str, str]]:
    files: list[Path] = []
    errors: dict[str, str] = {}

    def record_walk_error(exc: OSError) -> None:
        failed_path = Path(exc.filename) if exc.filename else folder_path
        try:
            relative_path = failed_path.relative_to(folder_path).as_posix()
        except ValueError as path_exc:
            raise FolderIngestError(
                f"Directory scan error escaped folder root {folder_path}: {failed_path}"
            ) from path_exc
        if relative_path == ".":
            raise FolderIngestError(f"Could not scan folder {folder_path}: {exc}") from exc
        errors[relative_path] = f"{relative_path}: could not scan directory: {exc}"

    for dirpath, dirnames, filenames in os.walk(
        folder_path, followlinks=False, onerror=record_walk_error
    ):
        current_dir = Path(dirpath)

        for dirname in list(dirnames):
            path = current_dir / dirname
            if path.is_symlink():
                relative_path = path.relative_to(folder_path).as_posix()
                errors[relative_path] = (
                    f"{relative_path}: symlink directory is not supported; skipped"
                )
                dirnames.remove(dirname)

        for filename in filenames:
            path = current_dir / filename
            if path.is_symlink():
                relative_path = path.relative_to(folder_path).as_posix()
                errors[relative_path] = f"{relative_path}: symlink file is not supported; skipped"
                continue
            if path.suffix.casefold() in _ALLOWED_SUFFIXES:
                files.append(path)

    return sorted(files), errors


def _reject_parent_traversal(folder_path: Path) -> None:
    if ".." in folder_path.parts:
        raise FolderIngestError(
            f"Folder path must not contain parent traversal ('..'): {folder_path}"
        )


def _validate_previous_manifest(
    previous: FolderManifest | None,
    *,
    folder_path: Path,
    person_id: str,
) -> None:
    if previous is None:
        return
    if previous.person_id != person_id:
        raise FolderIngestError(
            "Existing folder manifest belongs to a different person: "
            f"expected {person_id!r}, found {previous.person_id!r}"
        )
    current_folder = folder_path.resolve(strict=False)
    stored_folder = Path(previous.folder_path)
    if stored_folder.is_absolute():
        matches_current = stored_folder.resolve(strict=False) == current_folder
    else:
        if ".." in stored_folder.parts:
            raise FolderIngestError(
                "Existing folder manifest contains unsafe parent traversal in folder_path: "
                f"{previous.folder_path!r}"
            )
        # Legacy manifests did not record their original cwd, so suffix/name
        # matching cannot establish folder identity. Only an exact resolution
        # from the current cwd is safe; a successful run upgrades to absolute.
        matches_current = stored_folder.resolve(strict=False) == current_folder
        if not matches_current:
            raise FolderIngestError(
                "Legacy relative folder_path cannot be verified from the current working "
                f"directory: expected {current_folder}, found {previous.folder_path!r}. "
                "Run once from the original working directory to upgrade the manifest, "
                "or, after verifying the person and folder, remove .folder_manifest.json "
                "and regenerate it."
            )
    if not matches_current:
        raise FolderIngestError(
            "Existing folder manifest belongs to a different folder: "
            f"expected {current_folder}, found {previous.folder_path}"
        )


def _preserve_unscanned_entries(
    previous: FolderManifest | None,
    scan_errors: dict[str, str],
    current_files: dict[str, str],
) -> None:
    """Prevent inaccessible subtrees from being mistaken for deleted files."""
    if previous is None or not scan_errors:
        return
    error_prefixes = tuple(f"{path.rstrip('/')}/" for path in scan_errors)
    for entry in previous.entries:
        if (
            entry.status == "active"
            and entry.content_hash is not None
            and entry.relative_path.startswith(error_prefixes)
        ):
            current_files.setdefault(entry.relative_path, entry.content_hash)


def _read_raw_text(file_path: Path) -> str:
    if file_path.is_symlink():
        raise IngestError(f"{file_path}: symlink file is not supported")
    suffix = file_path.suffix.casefold()
    if suffix in _PDF_SUFFIXES:
        return extract_pdf_text(file_path)
    try:
        return file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise IngestError(f"Could not read {file_path}: {exc}") from exc

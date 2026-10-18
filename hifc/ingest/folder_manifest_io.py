from __future__ import annotations

from pathlib import Path

from hifc.ingest.errors import FolderIngestError
from hifc.schemas.folder_manifest import (
    FolderDiffEntry,
    FolderDiffResult,
    FolderManifest,
)
from hifc.storage import DataRepository

MANIFEST_FILENAME = ".folder_manifest.json"


def read_folder_manifest(folder_path: Path | str) -> FolderManifest | None:
    path = _manifest_path(folder_path)
    if not path.exists():
        return None
    return FolderManifest.model_validate_json(path.read_text(encoding="utf-8"))


def write_folder_manifest(folder_path: Path | str, manifest: FolderManifest) -> Path:
    path = _manifest_path(folder_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return path


def compute_diff(
    previous: FolderManifest | None,
    current_files: dict[str, str],
    read_errors: dict[str, str],
) -> FolderDiffResult:
    previous_hash_by_path = {
        entry.relative_path: entry
        for entry in previous.entries
        if entry.content_hash is not None
    } if previous else {}
    previous_active_by_path = {
        entry.relative_path: entry
        for entry in previous.entries
        if entry.status == "active" and entry.content_hash is not None
    } if previous else {}
    previous_deletion_candidate_paths = {
        entry.relative_path
        for entry in previous.entries
        if entry.status == "active" or (entry.status == "error" and entry.source_id is not None)
    } if previous else set()

    entries: list[FolderDiffEntry] = []
    for relative_path in sorted(current_files):
        current_hash = current_files[relative_path]
        previous_hash = (
            previous_active_by_path[relative_path].content_hash
            if relative_path in previous_active_by_path
            else None
        )
        if previous_hash is None:
            diff_status = "added"
        elif previous_hash == current_hash:
            diff_status = "unchanged"
        else:
            diff_status = "changed"
        entries.append(
            FolderDiffEntry(
                relative_path=relative_path,
                diff_status=diff_status,
                previous_content_hash=previous_hash,
                current_content_hash=current_hash,
            )
        )

    for relative_path in sorted(read_errors):
        previous_hash = (
            previous_hash_by_path[relative_path].content_hash
            if relative_path in previous_hash_by_path
            else None
        )
        entries.append(
            FolderDiffEntry(
                relative_path=relative_path,
                diff_status="error",
                previous_content_hash=previous_hash,
                current_content_hash=None,
                error_msg=read_errors[relative_path],
            )
        )

    current_or_error_paths = set(current_files) | set(read_errors)
    for relative_path in sorted(previous_deletion_candidate_paths - current_or_error_paths):
        previous_entry = previous_hash_by_path.get(relative_path)
        entries.append(
            FolderDiffEntry(
                relative_path=relative_path,
                diff_status="deleted",
                previous_content_hash=previous_entry.content_hash if previous_entry else None,
                current_content_hash=None,
            )
        )

    return FolderDiffResult(entries=sorted(entries, key=lambda entry: entry.relative_path))


def reject_system_sources_folder(
    folder_path: Path | str,
    *,
    person_id: str,
    repository: DataRepository | None = None,
) -> None:
    repository = repository or DataRepository()
    target = Path(folder_path).resolve(strict=False)
    system_sources = (repository.person_dir(person_id) / "sources").resolve(strict=False)
    if target == system_sources:
        raise FolderIngestError(
            "refusing to write .folder_manifest.json into the system-owned sources/ "
            "directory; use raw/ instead"
        )


def _manifest_path(folder_path: Path | str) -> Path:
    root = Path(folder_path)
    path = root / MANIFEST_FILENAME
    _ensure_inside_folder(root, path)
    return path


def _ensure_inside_folder(folder_path: Path, path: Path) -> None:
    root = folder_path.resolve(strict=False)
    resolved = path.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise FolderIngestError(f"Manifest path escapes folder root: {path}") from exc

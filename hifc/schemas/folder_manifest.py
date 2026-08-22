from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import PurePosixPath
from typing import Literal

from pydantic import Field, field_validator, model_validator

from hifc.schemas.common import ContentHash, SafeId, StrictBaseModel
from hifc.schemas.source import SourceType

FolderEntryStatus = Literal["active", "deleted", "error"]
DetectionSource = Literal["filename_hint", "extension", "default"]
DiffStatus = Literal["added", "changed", "deleted", "unchanged", "error"]


class FolderManifestEntry(StrictBaseModel):
    relative_path: str = Field(min_length=1)
    status: FolderEntryStatus
    content_hash: ContentHash | None = None
    source_id: SafeId | None = None
    detected_type: SourceType | None = None
    inferred_from: DetectionSource | None = None
    bytes: int | None = Field(default=None, ge=0)
    chunks: int | None = Field(default=None, ge=0)
    error_msg: str | None = None
    first_ingested_at: datetime | None = None
    last_ingested_at: datetime | None = None
    deleted_at: datetime | None = None

    @field_validator("relative_path")
    @classmethod
    def relative_path_is_safe(cls, value: str) -> str:
        return _validate_relative_path(value)


class FolderManifestStats(StrictBaseModel):
    total_active: int = Field(ge=0)
    total_deleted: int = Field(ge=0)
    total_error: int = Field(ge=0)
    total_bytes: int = Field(ge=0)
    total_chunks: int = Field(ge=0)


class FolderManifest(StrictBaseModel):
    person_id: SafeId
    folder_path: str = Field(min_length=1)
    last_run_at: datetime
    entries: list[FolderManifestEntry]
    stats: FolderManifestStats

    @model_validator(mode="after")
    def relative_paths_are_unique(self) -> FolderManifest:
        seen: set[str] = set()
        duplicates: set[str] = set()
        for entry in self.entries:
            if entry.relative_path in seen:
                duplicates.add(entry.relative_path)
            seen.add(entry.relative_path)
        if duplicates:
            raise ValueError("Folder manifest contains duplicate relative_path values")
        return self


class FolderDiffEntry(StrictBaseModel):
    relative_path: str = Field(min_length=1)
    diff_status: DiffStatus
    previous_content_hash: ContentHash | None = None
    current_content_hash: ContentHash | None = None
    error_msg: str | None = None

    @field_validator("relative_path")
    @classmethod
    def relative_path_is_safe(cls, value: str) -> str:
        return _validate_relative_path(value)


class FolderDiffResult(StrictBaseModel):
    entries: list[FolderDiffEntry]

    def counts(self) -> dict[DiffStatus, int]:
        counts = Counter(entry.diff_status for entry in self.entries)
        return {
            "added": counts["added"],
            "changed": counts["changed"],
            "deleted": counts["deleted"],
            "unchanged": counts["unchanged"],
            "error": counts["error"],
        }


def _validate_relative_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "." in path.parts:
        raise ValueError(f"Unsafe relative_path: {value!r}")
    if path.name == ".folder_manifest.json":
        raise ValueError("relative_path must not reference .folder_manifest.json")
    return value


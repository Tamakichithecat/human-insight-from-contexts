from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from hifc.ingest import (
    AUTHOR_PERSPECTIVE_DEFAULT,
    FolderIngestError,
    compute_diff,
    detect_language,
    detect_source_type,
    read_folder_manifest,
    reject_system_sources_folder,
    write_folder_manifest,
)
from hifc.schemas import (
    FolderDiffResult,
    FolderManifest,
    FolderManifestEntry,
    FolderManifestStats,
)
from hifc.storage import DataRepository

HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64
HASH_D = "d" * 64


def test_compute_diff_classifies_added_changed_deleted_unchanged_and_error():
    previous = _manifest(
        [
            FolderManifestEntry(
                relative_path="unchanged.txt",
                status="active",
                content_hash=HASH_A,
                source_id="src-unchanged",
            ),
            FolderManifestEntry(
                relative_path="changed.md",
                status="active",
                content_hash=HASH_B,
                source_id="src-changed",
            ),
            FolderManifestEntry(
                relative_path="deleted.pdf",
                status="active",
                content_hash=HASH_C,
                source_id="src-deleted",
            ),
            FolderManifestEntry(
                relative_path="failed.pdf",
                status="active",
                content_hash=HASH_D,
                source_id="src-failed",
            ),
        ]
    )

    result = compute_diff(
        previous,
        current_files={
            "added.txt": HASH_A,
            "changed.md": HASH_C,
            "unchanged.txt": HASH_A,
        },
        read_errors={"failed.pdf": "cannot read pdf"},
    )

    by_path = {entry.relative_path: entry for entry in result.entries}
    assert by_path["added.txt"].diff_status == "added"
    assert by_path["added.txt"].previous_content_hash is None
    assert by_path["changed.md"].diff_status == "changed"
    assert by_path["changed.md"].previous_content_hash == HASH_B
    assert by_path["changed.md"].current_content_hash == HASH_C
    assert by_path["deleted.pdf"].diff_status == "deleted"
    assert by_path["deleted.pdf"].current_content_hash is None
    assert by_path["unchanged.txt"].diff_status == "unchanged"
    assert by_path["failed.pdf"].diff_status == "error"
    assert by_path["failed.pdf"].error_msg == "cannot read pdf"
    assert result.counts() == {
        "added": 1,
        "changed": 1,
        "deleted": 1,
        "unchanged": 1,
        "error": 1,
    }


def test_compute_diff_with_no_previous_marks_current_files_added():
    result = compute_diff(None, {"a.txt": HASH_A, "nested/b.md": HASH_B}, {})
    assert result.counts()["added"] == 2
    assert {entry.diff_status for entry in result.entries} == {"added"}


def test_compute_diff_ignores_absent_deleted_and_error_entries_from_previous():
    previous = _manifest(
        [
            FolderManifestEntry(
                relative_path="old-deleted.txt",
                status="deleted",
                content_hash=HASH_A,
                source_id="src-old",
            ),
            FolderManifestEntry(
                relative_path="old-error.txt",
                status="error",
                content_hash=None,
                error_msg="previous failure",
            ),
            FolderManifestEntry(
                relative_path="active-missing.txt",
                status="active",
                content_hash=HASH_B,
                source_id="src-active",
            ),
        ]
    )

    result = compute_diff(previous, {}, {})

    assert [entry.relative_path for entry in result.entries] == ["active-missing.txt"]
    assert result.entries[0].diff_status == "deleted"


def test_compute_diff_treats_reappeared_deleted_or_error_entries_as_added():
    previous = _manifest(
        [
            FolderManifestEntry(
                relative_path="old-deleted.txt",
                status="deleted",
                content_hash=HASH_A,
                source_id="src-old",
            ),
            FolderManifestEntry(
                relative_path="old-error.txt",
                status="error",
                content_hash=HASH_B,
                error_msg="previous failure",
            ),
        ]
    )

    result = compute_diff(
        previous,
        {"old-deleted.txt": HASH_A, "old-error.txt": HASH_B},
        {},
    )

    assert {entry.relative_path: entry.diff_status for entry in result.entries} == {
        "old-deleted.txt": "added",
        "old-error.txt": "added",
    }


def test_folder_manifest_roundtrip(tmp_path):
    manifest = _manifest(
        [
            FolderManifestEntry(
                relative_path="interviews/a.txt",
                status="active",
                content_hash=HASH_A,
                source_id="src-a",
                detected_type="interview",
                inferred_from="filename_hint",
                bytes=123,
                chunks=2,
                first_ingested_at=datetime(2026, 8, 22, tzinfo=UTC),
                last_ingested_at=datetime(2026, 8, 22, tzinfo=UTC),
            )
        ],
        folder_path="raw",
    )

    path = write_folder_manifest(tmp_path / "raw", manifest)
    restored = read_folder_manifest(tmp_path / "raw")

    assert path.name == ".folder_manifest.json"
    assert restored == manifest


def test_read_folder_manifest_returns_none_when_missing(tmp_path):
    assert read_folder_manifest(tmp_path / "raw") is None


def test_folder_manifest_rejects_duplicate_relative_paths():
    payload = _manifest(
        [
            FolderManifestEntry(relative_path="a.txt", status="active", content_hash=HASH_A),
        ]
    ).model_dump()
    payload["entries"].append(payload["entries"][0])

    with pytest.raises(ValidationError, match="duplicate relative_path"):
        FolderManifest.model_validate(payload)


def test_folder_manifest_rejects_unsafe_relative_paths():
    with pytest.raises(ValidationError, match="Unsafe relative_path"):
        FolderManifestEntry(relative_path="../escape.txt", status="active")

    with pytest.raises(ValidationError, match="folder_manifest"):
        FolderManifestEntry(relative_path=".folder_manifest.json", status="active")


def test_folder_diff_result_roundtrip_and_counts():
    result = FolderDiffResult.model_validate_json(
        FolderDiffResult(
            entries=[
                {
                    "relative_path": "a.txt",
                    "diff_status": "added",
                    "current_content_hash": HASH_A,
                }
            ]
        ).model_dump_json()
    )
    assert result.counts()["added"] == 1


def test_reject_system_sources_folder(tmp_path):
    repo = DataRepository(tmp_path / "data")
    sources = repo.person_dir("person-1") / "sources"

    with pytest.raises(FolderIngestError, match="system-owned sources"):
        reject_system_sources_folder(sources, person_id="person-1", repository=repo)


def test_reject_system_sources_folder_allows_raw_folder(tmp_path):
    repo = DataRepository(tmp_path / "data")
    raw = repo.person_dir("person-1") / "raw"

    reject_system_sources_folder(raw, person_id="person-1", repository=repo)


@pytest.mark.parametrize(
    ("filename", "expected_type", "expected_source"),
    [
        ("[interview] talk.txt", "interview", "filename_hint"),
        ("[video] clip.md", "video_transcript", "filename_hint"),
        ("[transcript] clip.md", "video_transcript", "filename_hint"),
        ("[book] excerpt.txt", "book", "filename_hint"),
        ("[news] article.md", "news", "filename_hint"),
        ("[article] article.md", "news", "filename_hint"),
        ("[blog] post.md", "blog", "filename_hint"),
        ("[sns] post.txt", "sns", "filename_hint"),
        ("[meeting_note] notes.txt", "meeting_note", "filename_hint"),
        ("unknown.pdf", "book", "extension"),
        ("unknown.txt", "other", "default"),
    ],
)
def test_detect_source_type(filename, expected_type, expected_source):
    assert detect_source_type(filename) == (expected_type, expected_source)


def test_detect_language_uses_japanese_character_ratio():
    assert detect_language("これは日本語のテキストです。") == "ja"
    assert detect_language("This is English text.") == "en"
    assert detect_language("") == "en"


def test_author_perspective_default_is_third_party():
    assert AUTHOR_PERSPECTIVE_DEFAULT == "third_party"


def _manifest(
    entries: list[FolderManifestEntry],
    *,
    folder_path: str = "data/persons/person-1/raw",
) -> FolderManifest:
    return FolderManifest(
        person_id="person-1",
        folder_path=folder_path,
        last_run_at=datetime(2026, 8, 22, tzinfo=UTC),
        entries=entries,
        stats=FolderManifestStats(
            total_active=sum(1 for entry in entries if entry.status == "active"),
            total_deleted=sum(1 for entry in entries if entry.status == "deleted"),
            total_error=sum(1 for entry in entries if entry.status == "error"),
            total_bytes=sum(entry.bytes or 0 for entry in entries),
            total_chunks=sum(entry.chunks or 0 for entry in entries),
        ),
    )

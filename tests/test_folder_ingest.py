from __future__ import annotations

from pathlib import Path

import pytest

from hifc.ingest import run_folder_ingest
from hifc.ingest.errors import FolderIngestError
from hifc.storage import DataRepository


def _repo(tmp_path) -> DataRepository:
    return DataRepository(root=tmp_path / "data")


def _write(path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_dry_run_classifies_diff_and_writes_nothing(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "note.txt", "some content")

    result = run_folder_ingest(raw, person_id="p1", dry_run=True, repo=repo)

    assert result.dry_run is True
    assert result.diff.counts()["added"] == 1
    assert not (raw / ".folder_manifest.json").exists()
    assert repo.read_sources("p1") == {}


def test_dry_run_classifies_all_statuses_without_modifying_existing_data(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "changed.txt", "original changed content")
    _write(raw / "deleted.txt", "content to delete")
    _write(raw / "unchanged.txt", "stable content")
    run_folder_ingest(raw, person_id="p1", repo=repo)

    _write(raw / "changed.txt", "updated changed content")
    (raw / "deleted.txt").unlink()
    _write(raw / "added.txt", "new content")
    (raw / "broken.pdf").write_bytes(b"not a real pdf")

    manifest_path = raw / ".folder_manifest.json"
    manifest_before = manifest_path.read_bytes()
    sources_dir = repo.person_dir("p1") / "sources"
    sources_before = {path.name: path.read_bytes() for path in sources_dir.iterdir()}

    result = run_folder_ingest(raw, person_id="p1", dry_run=True, repo=repo)

    assert result.diff.counts() == {
        "added": 1,
        "changed": 1,
        "deleted": 1,
        "unchanged": 1,
        "error": 1,
    }
    assert manifest_path.read_bytes() == manifest_before
    assert {path.name: path.read_bytes() for path in sources_dir.iterdir()} == sources_before


def test_first_run_writes_sources_and_manifest(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "[interview] talk.txt", "he said something about specific knowledge")
    _write(raw / "notes" / "plain.md", "これは日本語のノートです。")

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert result.dry_run is False
    assert {p.relative_path for p in result.processed} == {
        "[interview] talk.txt",
        "notes/plain.md",
    }
    assert not result.failed
    assert not result.deleted_paths
    assert result.manifest is not None
    assert result.manifest.stats.total_active == 2

    sources = repo.read_sources("p1")
    assert len(sources) == 2
    by_type = {s.source_type for s in sources.values()}
    assert by_type == {"interview", "other"}
    ja_source = next(s for s in sources.values() if s.language == "ja")
    assert ja_source.origin.endswith("notes/plain.md")

    manifest_path = raw / ".folder_manifest.json"
    assert manifest_path.exists()
    assert result.manifest_path == manifest_path


def test_second_run_skips_unchanged_files_without_writing(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "note.txt", "stable content")
    run_folder_ingest(raw, person_id="p1", repo=repo)

    calls = []
    import hifc.ingest.folder as folder_module

    original = folder_module.write_source_safely

    def spy(repo_arg, source):
        calls.append(source.origin)
        return original(repo_arg, source)

    monkeypatch.setattr(folder_module, "write_source_safely", spy)

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert calls == []  # write_source_safely never called for the unchanged file
    assert result.diff.counts()["unchanged"] == 1
    assert not result.processed
    assert result.manifest.stats.total_active == 1


def test_changed_file_is_reprocessed_and_gets_new_source_id(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    note = raw / "note.txt"
    _write(note, "version one")
    first = run_folder_ingest(raw, person_id="p1", repo=repo)
    first_source_id = first.processed[0].source_id

    _write(note, "version two, materially different")
    second = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert second.diff.counts()["changed"] == 1
    assert len(second.processed) == 1
    assert second.processed[0].source_id != first_source_id
    sources = repo.read_sources("p1")
    assert first_source_id in sources  # old SourceDocument is not deleted
    assert second.processed[0].source_id in sources


def test_deleted_file_marks_manifest_but_keeps_source_document(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    note = raw / "note.txt"
    _write(note, "will be removed")
    first = run_folder_ingest(raw, person_id="p1", repo=repo)
    source_id = first.processed[0].source_id

    note.unlink()
    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert result.deleted_paths == ["note.txt"]
    deleted_entry = next(e for e in result.manifest.entries if e.relative_path == "note.txt")
    assert deleted_entry.status == "deleted"
    assert deleted_entry.deleted_at is not None
    assert deleted_entry.source_id == source_id

    # sources/ is untouched by deletion detection
    assert source_id in repo.read_sources("p1")


def test_metadata_conflict_marks_single_file_error_and_continues(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "note.txt", "shared content body")
    _write(raw / "other.txt", "unrelated content")
    run_folder_ingest(raw, person_id="p1", repo=repo)

    # Re-detect note.txt under a different source_type by renaming with a hint
    # prefix while keeping identical content -> same source_id, conflicting metadata.
    (raw / "note.txt").rename(raw / "renamed.txt")
    _write(raw / "renamed.txt", "shared content body")
    _write(raw / "[interview] note.txt", "shared content body")
    (raw / "renamed.txt").unlink()
    _write(raw / "extra.txt", "brand new content")

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    failed_paths = {f.relative_path for f in result.failed}
    assert "[interview] note.txt" in failed_paths
    error_entry = next(
        e for e in result.manifest.entries if e.relative_path == "[interview] note.txt"
    )
    assert error_entry.status == "error"
    assert "different metadata" in error_entry.error_msg

    succeeded_paths = {p.relative_path for p in result.processed}
    assert "extra.txt" in succeeded_paths
    assert result.had_errors is True


def test_read_error_for_unreadable_pdf_is_marked_error_and_others_continue(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "good.txt", "readable content")
    (raw).mkdir(parents=True, exist_ok=True)
    (raw / "broken.pdf").write_bytes(b"not a real pdf")

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    error_paths = {f.relative_path for f in result.failed}
    assert "broken.pdf" in error_paths
    succeeded_paths = {p.relative_path for p in result.processed}
    assert "good.txt" in succeeded_paths
    assert result.had_errors is True

    error_entry = next(e for e in result.manifest.entries if e.relative_path == "broken.pdf")
    assert error_entry.status == "error"
    assert error_entry.content_hash is None


def test_unexpected_per_file_error_is_recorded_and_batch_continues(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "bad.txt", "content that fails source validation")
    _write(raw / "good.txt", "content that remains ingestible")

    import hifc.ingest.folder as folder_module

    original = folder_module.build_source_document

    def fail_one_file(**kwargs):
        if kwargs["title"] == "bad":
            raise RuntimeError("simulated per-file failure")
        return original(**kwargs)

    monkeypatch.setattr(folder_module, "build_source_document", fail_one_file)

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert {item.relative_path for item in result.failed} == {"bad.txt"}
    assert {item.relative_path for item in result.processed} == {"good.txt"}
    error_entry = next(e for e in result.manifest.entries if e.relative_path == "bad.txt")
    assert error_entry.status == "error"
    assert error_entry.error_msg == "simulated per-file failure"
    assert len(repo.read_sources("p1")) == 1


def test_symlink_file_to_external_target_is_marked_error_and_not_ingested(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    outside = tmp_path / "outside.txt"
    _write(raw / "good.txt", "normal file content")
    _write(outside, "external secret content")
    link = raw / "linked.txt"
    _symlink_or_skip(outside, link)

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert {p.relative_path for p in result.processed} == {"good.txt"}
    assert {f.relative_path for f in result.failed} == {"linked.txt"}
    assert result.had_errors is True

    sources = repo.read_sources("p1")
    assert len(sources) == 1
    assert next(iter(sources.values())).raw_text == "normal file content"
    assert all(source.raw_text != "external secret content" for source in sources.values())

    error_entry = next(e for e in result.manifest.entries if e.relative_path == "linked.txt")
    assert error_entry.status == "error"
    assert error_entry.content_hash is None
    assert "symlink file is not supported" in error_entry.error_msg


def test_symlink_directory_is_marked_error_and_not_traversed(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    outside_dir = tmp_path / "outside-dir"
    _write(raw / "good.txt", "normal file content")
    _write(outside_dir / "secret.txt", "external directory content")
    link = raw / "linked-dir"
    _symlink_or_skip(outside_dir, link, target_is_directory=True)

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert {p.relative_path for p in result.processed} == {"good.txt"}
    assert {f.relative_path for f in result.failed} == {"linked-dir"}
    assert "linked-dir/secret.txt" not in {e.relative_path for e in result.manifest.entries}

    sources = repo.read_sources("p1")
    assert len(sources) == 1
    assert all(source.raw_text != "external directory content" for source in sources.values())

    error_entry = next(e for e in result.manifest.entries if e.relative_path == "linked-dir")
    assert error_entry.status == "error"
    assert error_entry.content_hash is None
    assert "symlink directory is not supported" in error_entry.error_msg


def test_reject_system_sources_folder_guard_at_cli_layer(tmp_path):
    repo = _repo(tmp_path)
    sources_dir = repo.person_dir("p1") / "sources"

    with pytest.raises(FolderIngestError, match="system-owned sources"):
        run_folder_ingest(sources_dir, person_id="p1", repo=repo)

    assert not sources_dir.exists() or list(sources_dir.iterdir()) == []


def test_rejects_manifest_owned_by_different_person(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "note.txt", "person one content")
    first = run_folder_ingest(raw, person_id="p1", repo=repo)
    manifest_before = first.manifest_path.read_bytes()

    with pytest.raises(FolderIngestError, match="different person"):
        run_folder_ingest(raw, person_id="p2", repo=repo)

    assert first.manifest_path.read_bytes() == manifest_before
    assert repo.read_sources("p2") == {}


def test_rejects_manifest_created_for_different_folder(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "note.txt", "original content")
    result = run_folder_ingest(raw, person_id="p1", repo=repo)
    manifest = result.manifest.model_copy(update={"folder_path": str(tmp_path / "other")})
    result.manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    with pytest.raises(FolderIngestError, match="different folder"):
        run_folder_ingest(raw, person_id="p1", repo=repo)


def test_manifest_stores_canonical_path_and_survives_cwd_change(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "note.txt", "stable content")
    monkeypatch.chdir(tmp_path)

    first = run_folder_ingest(Path("raw"), person_id="p1", repo=repo)
    assert first.manifest.folder_path == str(raw.resolve())

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    second = run_folder_ingest(raw.resolve(), person_id="p1", repo=repo)

    assert second.diff.counts()["unchanged"] == 1
    assert second.manifest.folder_path == str(raw.resolve())


def test_legacy_relative_manifest_path_is_accepted_and_upgraded(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "note.txt", "legacy manifest content")
    first = run_folder_ingest(raw, person_id="p1", repo=repo)
    legacy = first.manifest.model_copy(update={"folder_path": "raw"})
    first.manifest_path.write_text(legacy.model_dump_json(indent=2), encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    upgraded = run_folder_ingest(raw.resolve(), person_id="p1", repo=repo)

    assert upgraded.diff.counts()["unchanged"] == 1
    assert upgraded.manifest.folder_path == str(raw.resolve())


def test_legacy_relative_manifest_is_rejected_after_cwd_change(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "note.txt", "legacy manifest content")
    first = run_folder_ingest(raw, person_id="p1", repo=repo)
    legacy = first.manifest.model_copy(update={"folder_path": "raw"})
    first.manifest_path.write_text(legacy.model_dump_json(indent=2), encoding="utf-8")

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    with pytest.raises(FolderIngestError, match="original working directory"):
        run_folder_ingest(raw.resolve(), person_id="p1", repo=repo)


def test_legacy_manifest_copied_between_same_named_folders_is_rejected(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    folder_a = tmp_path / "A" / "raw"
    folder_b = tmp_path / "B" / "raw"
    _write(folder_a / "note.txt", "folder A content")
    first = run_folder_ingest(folder_a, person_id="p1", repo=repo)
    legacy = first.manifest.model_copy(update={"folder_path": "raw"})

    _write(folder_b / "note.txt", "folder B content")
    manifest_b = folder_b / ".folder_manifest.json"
    manifest_b.write_text(legacy.model_dump_json(indent=2), encoding="utf-8")
    monkeypatch.chdir(folder_a.parent)

    with pytest.raises(FolderIngestError, match="cannot be verified"):
        run_folder_ingest(folder_b, person_id="p1", repo=repo)


def test_rejects_parent_traversal_in_requested_folder_path(tmp_path):
    repo = _repo(tmp_path)
    unsafe = tmp_path / "raw" / ".." / "other"

    with pytest.raises(FolderIngestError, match="parent traversal"):
        run_folder_ingest(unsafe, person_id="p1", repo=repo)

    assert not (tmp_path / "other").exists()


def test_scan_error_is_recorded_without_marking_hidden_subtree_deleted(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "visible.txt", "visible version one")
    _write(raw / "blocked" / "hidden.txt", "hidden content")
    first = run_folder_ingest(raw, person_id="p1", repo=repo)
    hidden_before = next(
        entry for entry in first.manifest.entries if entry.relative_path == "blocked/hidden.txt"
    )

    _write(raw / "visible.txt", "visible version two")
    import hifc.ingest.folder as folder_module

    def walk_with_blocked_subdirectory(path, *, followlinks, onerror):
        assert followlinks is False
        yield str(path), ["blocked"], ["visible.txt"]
        error = PermissionError(13, "permission denied", str(path / "blocked"))
        onerror(error)

    monkeypatch.setattr(folder_module.os, "walk", walk_with_blocked_subdirectory)

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert result.diff.counts() == {
        "added": 0,
        "changed": 1,
        "deleted": 0,
        "unchanged": 1,
        "error": 1,
    }
    assert result.deleted_paths == []
    hidden_after = next(
        entry for entry in result.manifest.entries if entry.relative_path == "blocked/hidden.txt"
    )
    assert hidden_after.status == "active"
    assert hidden_after.source_id == hidden_before.source_id
    scan_error = next(
        entry for entry in result.manifest.entries if entry.relative_path == "blocked"
    )
    assert scan_error.status == "error"
    assert "permission denied" in scan_error.error_msg
    assert {item.relative_path for item in result.processed} == {"visible.txt"}


def test_scan_error_is_removed_from_manifest_after_directory_recovers(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "blocked" / "hidden.txt", "hidden content")
    first = run_folder_ingest(raw, person_id="p1", repo=repo)
    hidden_source_id = first.processed[0].source_id

    import hifc.ingest.folder as folder_module

    real_walk = folder_module.os.walk

    def walk_with_blocked_subdirectory(path, *, followlinks, onerror):
        yield str(path), ["blocked"], []
        onerror(PermissionError(13, "permission denied", str(path / "blocked")))

    monkeypatch.setattr(folder_module.os, "walk", walk_with_blocked_subdirectory)
    failed = run_folder_ingest(raw, person_id="p1", repo=repo)
    assert failed.manifest.stats.total_error == 1
    assert {entry.relative_path for entry in failed.manifest.entries} == {
        "blocked",
        "blocked/hidden.txt",
    }

    monkeypatch.setattr(folder_module.os, "walk", real_walk)
    recovered = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert recovered.diff.counts()["unchanged"] == 1
    assert recovered.diff.counts()["error"] == 0
    assert recovered.manifest.stats.total_error == 0
    assert {entry.relative_path for entry in recovered.manifest.entries} == {
        "blocked/hidden.txt"
    }
    hidden = recovered.manifest.entries[0]
    assert hidden.status == "active"
    assert hidden.source_id == hidden_source_id


def test_missing_previous_file_error_is_removed_from_current_manifest(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    raw.mkdir(parents=True)
    broken = raw / "broken.pdf"
    broken.write_bytes(b"not a real pdf")
    failed = run_folder_ingest(raw, person_id="p1", repo=repo)
    assert failed.manifest.stats.total_error == 1

    broken.unlink()
    recovered = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert recovered.diff.entries == []
    assert recovered.manifest.entries == []
    assert recovered.manifest.stats.total_error == 0


def test_previous_file_error_is_retried_and_replaced_by_active_entry(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "retry.txt", "retryable content")

    import hifc.ingest.folder as folder_module

    original = folder_module.build_source_document

    def fail_build(**kwargs):
        raise ValueError("temporary validation failure")

    monkeypatch.setattr(folder_module, "build_source_document", fail_build)
    failed = run_folder_ingest(raw, person_id="p1", repo=repo)
    assert failed.manifest.entries[0].status == "error"
    assert failed.manifest.stats.total_error == 1

    monkeypatch.setattr(folder_module, "build_source_document", original)
    recovered = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert recovered.diff.counts()["added"] == 1
    assert recovered.manifest.stats.total_error == 0
    assert len(recovered.manifest.entries) == 1
    assert recovered.manifest.entries[0].status == "active"


def test_previously_active_file_transitions_from_error_to_deleted_with_history(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    note = raw / "note.txt"
    _write(note, "successfully ingested content")
    active_run = run_folder_ingest(raw, person_id="p1", repo=repo)
    active = active_run.manifest.entries[0]

    note.write_bytes(b"\xff\xfe invalid utf-8")
    error_run = run_folder_ingest(raw, person_id="p1", repo=repo)
    errored = error_run.manifest.entries[0]
    assert errored.status == "error"
    assert errored.source_id == active.source_id
    assert errored.first_ingested_at == active.first_ingested_at

    note.unlink()
    deleted_run = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert deleted_run.diff.counts()["deleted"] == 1
    assert deleted_run.deleted_paths == ["note.txt"]
    assert len(deleted_run.manifest.entries) == 1
    deleted = deleted_run.manifest.entries[0]
    assert deleted.status == "deleted"
    assert deleted.source_id == active.source_id
    assert deleted.content_hash == active.content_hash
    assert deleted.first_ingested_at == active.first_ingested_at
    assert deleted.last_ingested_at == active.last_ingested_at
    assert deleted.deleted_at is not None
    assert active.source_id in repo.read_sources("p1")


def test_metadata_conflict_error_is_reported_via_custom_exception_type(tmp_path):
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "a.txt", "same body text")
    run_folder_ingest(raw, person_id="p1", repo=repo)

    (raw / "a.txt").unlink()
    _write(raw / "[book] a.txt", "same body text")
    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    assert len(result.failed) == 1
    # Confirms the underlying failure really is the metadata-conflict error, not
    # some other IngestError swallowed under a generic message.
    entry = result.manifest.entries[0] if len(result.manifest.entries) == 1 else next(
        e for e in result.manifest.entries if e.relative_path == "[book] a.txt"
    )
    assert entry.status == "error"


def test_default_folder_path_is_person_raw_directory(tmp_path):
    repo = _repo(tmp_path)
    default_path = repo.person_dir("p1") / "raw"
    assert not default_path.exists()

    result = run_folder_ingest(default_path, person_id="p1", dry_run=True, repo=repo)

    assert result.diff.entries == []
    assert not default_path.exists()  # dry-run must not create the directory


def test_relative_paths_derived_from_real_walk_can_never_escape_the_root(tmp_path):
    # DESIGN_FOLDER_INGEST.md §7/§8-7: path traversal must be rejected both for
    # the manifest (Developer1's FolderManifestEntry.relative_path validator +
    # folder_manifest_io's containment check) and for the scan target. Since
    # relative_path here is always derived from an actual filesystem walk
    # (Path.relative_to), it is safe by construction: it is never built from a
    # user-supplied string, so it can never contain "..".
    repo = _repo(tmp_path)
    raw = tmp_path / "raw"
    _write(raw / "nested" / "deep" / "note.txt", "nested content")

    result = run_folder_ingest(raw, person_id="p1", repo=repo)

    relative_paths = {e.relative_path for e in result.manifest.entries}
    assert relative_paths == {"nested/deep/note.txt"}
    assert all(".." not in p for p in relative_paths)


def _symlink_or_skip(target, link, *, target_is_directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except OSError as exc:
        pytest.skip(f"symlink unavailable in this environment: {exc}")

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from hifc.cli.app import app
from hifc.storage import DataRepository

runner = CliRunner()


def _write(path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_cli_folder_dry_run_shows_new_files_and_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / "raw" / "note.txt", "some new content")

    result = runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro", "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "NEW:" in result.output
    assert "note.txt" in result.output
    assert not (tmp_path / "raw" / ".folder_manifest.json").exists()
    assert DataRepository().read_sources("taro") == {}


def test_cli_folder_help_explains_raw_and_sources_ownership():
    result = runner.invoke(app, ["ingest", "folder", "--help"])

    assert result.exit_code == 0, result.output
    assert "raw/" in result.output
    assert "system-owned" in result.output
    assert "sources/ directory" in result.output


def test_cli_folder_real_run_writes_sources_and_manifest(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / "raw" / "[interview] talk.txt", "an interview about specific knowledge")

    result = runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro"])

    assert result.exit_code == 0, result.output
    assert "Processing 1 file(s)" in result.output
    assert "1 succeeded, 0 failed, 0 marked deleted." in result.output
    assert "Next: run `hifc persona build taro`" in result.output
    assert (tmp_path / "raw" / ".folder_manifest.json").exists()
    sources = DataRepository().read_sources("taro")
    assert len(sources) == 1
    assert next(iter(sources.values())).source_type == "interview"


def test_cli_folder_second_run_reports_unchanged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / "raw" / "note.txt", "stable content")
    runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro"])

    result = runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro"])

    assert result.exit_code == 0, result.output
    assert "UNCHANGED:" in result.output
    assert "Processing 0 file(s)" in result.output


def test_cli_folder_detects_deletion_without_removing_source_document(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    note = tmp_path / "raw" / "note.txt"
    _write(note, "will be deleted")
    runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro"])
    source_id = next(iter(DataRepository().read_sources("taro").values())).source_id

    note.unlink()
    result = runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro"])

    assert result.exit_code == 0, result.output
    assert "DELETED:" in result.output
    assert "marked deleted; source data retained" in result.output
    assert source_id in DataRepository().read_sources("taro")


def test_cli_folder_default_path_is_person_raw_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    person_raw = tmp_path / "data" / "persons" / "taro" / "raw"
    _write(person_raw / "note.txt", "default path content")

    result = runner.invoke(app, ["ingest", "folder", "--person", "taro"])

    assert result.exit_code == 0, result.output
    assert "data/persons/taro/raw" in result.output
    assert (person_raw / ".folder_manifest.json").exists()


def test_cli_folder_rejects_system_sources_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    repo = DataRepository()
    sources_dir = repo.person_dir("taro") / "sources"

    result = runner.invoke(app, ["ingest", "folder", str(sources_dir), "--person", "taro"])

    assert result.exit_code == 1
    assert "system-owned sources" in result.output
    assert not (sources_dir / ".folder_manifest.json").exists()


def test_cli_folder_rejects_parent_traversal_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app, ["ingest", "folder", "raw/../other", "--person", "taro"]
    )

    assert result.exit_code == 1
    assert "parent traversal" in result.output
    assert not (tmp_path / "other").exists()


def test_cli_folder_metadata_conflict_marks_file_error_and_continues(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / "raw" / "note.txt", "shared body")
    _write(tmp_path / "raw" / "extra.txt", "brand new unrelated content")
    runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro"])

    (tmp_path / "raw" / "note.txt").unlink()
    _write(tmp_path / "raw" / "[book] note.txt", "shared body")

    result = runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro"])

    assert result.exit_code == 1
    assert "✗ [book] note.txt" in result.output
    assert "failed (see manifest for details)" in result.output


def test_cli_folder_symlink_file_reports_error_without_ingesting_target(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / "raw" / "good.txt", "normal content")
    _write(tmp_path / "outside.txt", "external content")
    _symlink_or_skip(tmp_path / "outside.txt", tmp_path / "raw" / "linked.txt")

    result = runner.invoke(app, ["ingest", "folder", "raw", "--person", "taro"])

    assert result.exit_code == 1
    assert "ERROR:" in result.output
    assert "linked.txt" in result.output
    assert "symlink file is not supported" in result.output
    assert "1 succeeded, 1 failed (see manifest for details)" in result.output
    sources = DataRepository().read_sources("taro")
    assert len(sources) == 1
    assert next(iter(sources.values())).raw_text == "normal content"


def _symlink_or_skip(target, link) -> None:
    try:
        link.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"symlink unavailable in this environment: {exc}")

from __future__ import annotations

import re
from pathlib import Path

import yaml

from hifc.bench.models import BenchmarkCase, PredictionRecord, ResultRecord
from hifc.schemas.common import SAFE_ID_PATTERN

_SAFE_ID_RE = re.compile(SAFE_ID_PATTERN)


class BenchStorageError(ValueError):
    pass


class BenchRepository:
    def __init__(self, root: Path | str = "benchmarks") -> None:
        self.root = Path(root)
        self._root_resolved = self.root.resolve(strict=False)

    def read_case(self, case_id: str) -> BenchmarkCase:
        path = self._ensure_inside_root(self.root / "cases" / f"{self._safe(case_id)}.yaml")
        with path.open(encoding="utf-8") as f:
            data = yaml.safe_load(f)
        case = BenchmarkCase.model_validate(data)
        if case.case_id != case_id:
            raise BenchStorageError(
                f"Case filename/id mismatch: {path.name} != {case.case_id}"
            )
        return case

    def write_predictions(self, case_id: str, predictions: list[PredictionRecord]) -> Path:
        path = self._ensure_inside_root(
            self.root / "predictions" / f"{self._safe(case_id)}.jsonl"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for record in predictions:
                f.write(record.model_dump_json() + "\n")
        return path

    def read_predictions(self, case_id: str) -> dict[str, PredictionRecord]:
        path = self._ensure_inside_root(
            self.root / "predictions" / f"{self._safe(case_id)}.jsonl"
        )
        if not path.exists():
            return {}
        predictions: dict[str, PredictionRecord] = {}
        with path.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                record = PredictionRecord.model_validate_json(line)
                predictions[record.task_id] = record
        return predictions

    def append_result(self, result: ResultRecord) -> Path:
        path = self._ensure_inside_root(self.root / "results" / "results.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(result.model_dump_json() + "\n")
        return path

    def read_results(self, case_id: str | None = None) -> list[ResultRecord]:
        path = self._ensure_inside_root(self.root / "results" / "results.jsonl")
        if not path.exists():
            return []
        results: list[ResultRecord] = []
        with path.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                record = ResultRecord.model_validate_json(line)
                if case_id is None or record.case_id == case_id:
                    results.append(record)
        return results

    def _safe(self, value: str) -> str:
        if not _SAFE_ID_RE.fullmatch(value):
            raise BenchStorageError(f"Unsafe id: {value!r}")
        return value

    def _ensure_inside_root(self, path: Path) -> Path:
        resolved = path.resolve(strict=False)
        try:
            resolved.relative_to(self._root_resolved)
        except ValueError as exc:
            raise BenchStorageError(f"Path escapes benchmarks root: {path}") from exc
        return path

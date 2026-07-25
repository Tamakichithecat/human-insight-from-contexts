from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from hifc.schemas.common import SafeId, StrictBaseModel
from hifc.schemas.persona import ConfidenceBand

Verdict = Literal["VALID", "INVALID", "UNVERIFIABLE"]


class PredictionTask(StrictBaseModel):
    task_id: SafeId
    prompt: str = Field(min_length=1)
    evaluation_window: str = Field(min_length=1)


class BenchmarkCase(StrictBaseModel):
    case_id: SafeId
    person_id: SafeId
    cutoff_date: date
    input_source_ids: list[SafeId] = Field(min_length=1)
    prediction_tasks: list[PredictionTask] = Field(min_length=1)
    judge: Literal["human"] = "human"


class PredictionRecord(StrictBaseModel):
    """One LLM-generated prediction for a case's task, awaiting human judgement."""

    case_id: SafeId
    task_id: SafeId
    persona_version: int = Field(ge=1)
    prediction_text: str = Field(min_length=1)
    supporting_claim_ids: list[SafeId] = Field(min_length=1)
    confidence_band: ConfidenceBand
    generated_at: datetime


class ResultRecord(StrictBaseModel):
    """A human judgement of one prediction (DESIGN.md §7.2)."""

    case_id: SafeId
    prediction_id: SafeId
    verdict: Verdict
    evidence_url: str = Field(min_length=1)
    judge: str = Field(min_length=1)
    judged_at: datetime

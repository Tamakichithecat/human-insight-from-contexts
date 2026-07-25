from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from hifc.bench.models import PredictionTask
from hifc.schemas.persona import Persona

PREDICT_PROMPT_VERSION = "bench-predict-v1"


class PredictedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prediction_text: str = Field(min_length=1)
    supporting_claim_ids: list[str] = Field(min_length=1)

    @field_validator("supporting_claim_ids")
    @classmethod
    def supporting_claim_ids_are_non_empty(cls, value: list[str]) -> list[str]:
        if any(not ref.strip() for ref in value):
            raise ValueError("supporting_claim_ids must not contain blank values")
        return value


def build_predict_prompt(task: PredictionTask, persona: Persona) -> str:
    claims_lines = "\n".join(
        f"- claim_id={claim.claim_id} | theory_tag={claim.theory_tag} | "
        f"confidence={claim.confidence.band} | {claim.statement}"
        for claim in persona.claims()
    )
    return (
        "あなたは、対象人物のペルソナ(理論に基づく claim の集合)のみを根拠として、"
        "将来の公的行動を予測するアナリストです。ペルソナ構築時点より後の情報は"
        "一切知らないものとして予測してください。\n\n"
        "対象人物についての既知の claim 一覧(claim_id は必ずこの一覧から選び、"
        "存在しない claim_id を作らないでください):\n"
        f"{claims_lines}\n\n"
        f"予測課題(評価対象期間: {task.evaluation_window}):\n"
        f"{task.prompt}\n\n"
        "以下を出力してください:\n"
        "- prediction_text: 予測内容(日本語、検証可能な具体性を持たせる)\n"
        "- supporting_claim_ids: この予測の根拠となる claim_id のリスト"
        "(上記一覧に存在するもののみ、1件以上)\n\n"
        "claim に接地できない予測は行わないでください。"
    )

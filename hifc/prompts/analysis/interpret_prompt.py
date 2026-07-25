from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from hifc.prompts.analysis.segment_prompt import SegmentItem
from hifc.prompts.persona.rubrics import dimension_rubric_text
from hifc.schemas.persona import Directness, Persona

INTERPRET_PROMPT_VERSION = "analysis-interpret-v1"


class InterpretedSegmentItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    surface_meaning: str = Field(min_length=1)
    inferred_intent: str = Field(min_length=1)
    supporting_claim_ids: list[str] = Field(min_length=1)
    directness: Directness
    misread_risk: str = Field(min_length=1)

    @field_validator("supporting_claim_ids")
    @classmethod
    def supporting_claim_ids_are_non_empty(cls, value: list[str]) -> list[str]:
        if any(not ref.strip() for ref in value):
            raise ValueError("supporting_claim_ids must not contain blank values")
        return value


def build_interpret_prompt(segment: SegmentItem, persona: Persona) -> str:
    claims = persona.claims()
    claims_lines = "\n".join(
        f"- claim_id={claim.claim_id} | theory_tag={claim.theory_tag} | "
        f"confidence={claim.confidence.band} | {claim.statement}"
        for claim in claims
    )
    return (
        "あなたは、対象人物のペルソナ(理論に基づく claim の集合)を文脈として、"
        "会議メモの1発言・行動単位を解釈するアナリストです。\n\n"
        "解釈にあたっては、特に次の理論的観点(社会的動機・意思決定様式)を"
        "レンズとして用いてください。\n"
        f"{dimension_rubric_text('needs_concerns')}\n\n"
        f"{dimension_rubric_text('decision_making')}\n\n"
        "対象人物についての既知の claim 一覧(claim_id は必ずこの一覧から選び、"
        "存在しない claim_id を作らないでください):\n"
        f"{claims_lines}\n\n"
        "解釈対象の発言・行動:\n"
        f"[{segment.locator}] {segment.text}\n\n"
        "以下を出力してください:\n"
        "- surface_meaning: 表面的な意味(日本語)\n"
        "- inferred_intent: 上記 claim を踏まえた真意の仮説(日本語)\n"
        "- supporting_claim_ids: この解釈の根拠となる claim_id のリスト"
        "(上記一覧に存在するもののみ、1件以上)\n"
        "- directness: この解釈が claim から導かれる直接度。"
        "direct_statement(本人が明言) / observed_behavior(行動から読み取れる) / "
        "third_party(第三者情報を介する) / inferred(間接的な推論) のいずれか\n"
        "- misread_risk: この解釈を読み違えた場合に生じうるリスク(日本語)\n\n"
        "claim に接地できない解釈は行わないでください。"
    )

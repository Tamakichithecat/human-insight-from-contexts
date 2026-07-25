from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

SYNTHESIZE_ANALYSIS_PROMPT_VERSION = "analysis-synthesize-v1"


class NextActionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    interpretation_refs: list[str] = Field(min_length=1)
    verifiable: bool


class OverallSynthesisResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overall_reading: str = Field(min_length=1)
    next_actions: list[NextActionItem] = Field(default_factory=list)
    risk_alerts: list[str] = Field(default_factory=list)


def build_synthesize_prompt(interpretations: list[tuple[str, str, str, str]]) -> str:
    """Build the overall-synthesis prompt.

    ``interpretations`` is a list of
    (interpretation_ref, surface_meaning, inferred_intent, misread_risk) tuples;
    the ref is the stable id the LLM must echo back in ``interpretation_refs``.
    """
    interpretation_lines = "\n".join(
        f"- interpretation_ref={ref} | surface_meaning: {surface_meaning} | "
        f"inferred_intent: {inferred_intent} | misread_risk: {misread_risk}"
        for ref, surface_meaning, inferred_intent, misread_risk in interpretations
    )
    return (
        "あなたは、会議メモの解釈結果一覧をもとに、対象人物についての総合所見と"
        "次に取るべきアクション、注意すべきリスクをまとめるアナリストです。\n\n"
        "解釈結果一覧(interpretation_ref は必ずこの一覧から選び、"
        "存在しない ref を作らないでください):\n"
        f"{interpretation_lines}\n\n"
        "以下を出力してください:\n"
        "- overall_reading: 全体を通じた総合所見(日本語)\n"
        "- next_actions: 推奨されるネクストアクションのリスト。各要素は\n"
        "  - action: 取るべき行動(日本語)\n"
        "  - rationale: どの解釈に基づくかを含む根拠(日本語)\n"
        "  - interpretation_refs: 根拠となる interpretation_ref のリスト(1件以上)\n"
        "  - verifiable: 後日、公開情報で検証可能な予測かどうか\n"
        "- risk_alerts: 見落としてはいけないリスクのリスト(日本語、0件以上)\n\n"
        "根拠のない action や所見を作らないでください。"
    )

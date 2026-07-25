from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from hifc.schemas.source import SourceDocument

SEGMENT_PROMPT_VERSION = "analysis-segment-v1"


class SegmentItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    locator: str = Field(min_length=1)


class SegmentationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segments: list[SegmentItem] = Field(min_length=1)


def build_segment_prompt(meeting_source: SourceDocument) -> str:
    chunk_lines = (
        "\n".join(f"[{chunk.locator}] {chunk.text}" for chunk in meeting_source.chunks)
        or meeting_source.raw_text
    )
    return (
        "あなたは会議メモ・対談記録から、対象人物の発言・行動の単位を切り出すアナリストです。\n"
        f"対象人物 ID: {meeting_source.person_id}\n\n"
        "以下のテキストを、対象人物の発言または行動が1つ含まれる単位に分割してください。\n"
        "各単位には次を含めてください:\n"
        "- text: 原文からの逐語的な引用(意訳・要約は不可)\n"
        "- locator: 引用元のロケータ(下記テキストの [ロケータ] 表記をそのまま使う)\n\n"
        "対象人物以外の発言・単なる場の説明は含めないでください。\n\n"
        "## テキスト(チャンク単位、[ロケータ] 形式)\n"
        f"{chunk_lines}\n"
    )

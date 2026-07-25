# human-insight-from-contexts
Youtube動画、記事、ブログ、SNSなど特定の人物に対する様々な主観・客観コンテクスト情報をもとに、対象者の深層心理まで理解したペルソナを作成する。作成したペルソナに新たなコンテクストをインプットすることで、その人の発言・記述の真意を分析し、受け手が取るべきネクストアクションを導出する

## MVP foundation

このリポジトリは Python 3.12+ / `uv` / pydantic v2 / Typer / pytest / ruff を前提にした CLI アプリケーションとして実装する。

```bash
uv sync --extra dev
uv run hifc --help
uv run pytest
uv run ruff check .
```

`uv` が未導入の環境では、Python 3.12+ の仮想環境に `.[dev]` をインストールして実行できる。

```bash
python -m pip install -e ".[dev]"
hifc --help
pytest
ruff check .
```

## Local LLM CLI assumptions

MVP の LLM 実行は API 直叩きではなくローカル CLI 経由に固定している。実装時点で確認した CLI は次の通り。

- Claude Code: `claude --version` = `2.1.205 (Claude Code)`
- Codex CLI exec: `codex exec --version` = `codex-cli-exec 0.144.5`

`hifc.llm` は `HIFC_LLM_BACKEND=claude|codex` でバックエンドを切り替える。既定は `claude`。

- Claude: `claude --print --output-format json --no-session-persistence --tools "" --json-schema <schema> <prompt>`
- Codex: `codex exec --output-schema <schema-file> --output-last-message <output-file> [--model <model>] [-c model_reasoning_effort="<effort>"] <prompt>`

テストでは実 CLI を呼ばず、`MockBackend` fixture を使う。

## Storage invariants

`SourceDocument.content_hash` と `Persona.source_manifest[].content_hash` は `raw_text` の UTF-8 bytes に対する SHA-256 hex digest とする。Python からは `hifc.storage.source_content_hash(raw_text)` で計算する。storage 層は書込・検証時に hash 不一致、危険な path ID、既存 persona 版の上書きを拒否する。

## W2: ペルソナ構築パイプラインの実地検証

`hifc ingest` の4経路すべてと `hifc persona build` を、モックではなく実際の CLI・実ネットワーク・実 LLM で検証した(`data/persons/naval-ravikant/` に成果物あり)。

- `hifc ingest paste`(sns / interview): 手動貼り付けの公開発言2件
- `hifc ingest url`(other, SSRF guard 経由): `https://en.wikipedia.org/wiki/Naval_Ravikant` を実際に `httpx` + `trafilatura` で取得・抽出
- `hifc ingest youtube`(video_transcript): `https://www.youtube.com/watch?v=SDB2DiXofH4` の字幕を `youtube-transcript-api` 経由で実取得
- `hifc persona build naval-ravikant`(`HIFC_LLM_BACKEND=claude`, 実 `claude` CLI 呼び出し): 上記4ソースから persona-v2 を生成

確認した内容:
- `repo.validate_persona()` で attribution 完全性100%(全 claim の evidence_refs が実在の evidence を参照)
- Persona の5次元すべて(Core Values / Decision-Making / Behavioral Patterns / Needs & Concerns / Communication Style)に claim が生成されること(ソースが2件のみだった検証初期は Communication Style が0件だったが、URL/YouTube ソースを追加することで解消した)
- `information_gaps` が空(ソース数・鮮度ともに十分)

### youtube-transcript-api のバージョン

実地検証で `youtube-transcript-api==0.6.x`(旧固定バージョン)が現在の YouTube キャプション API に対して `xml.etree.ElementTree.ParseError` で全滅することを確認したため、`pyproject.toml` の制約を `>=1.2,<2` に更新した(`YouTubeTranscriptApi().fetch(...)` を使う 1.x の API 形状に追従)。`hifc.ingest.youtube_source.fetch_transcript_entries` の戻り値の形(`list[dict]`)は変えていないため、呼び出し側・テストへの影響はない。

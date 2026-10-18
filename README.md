# human-insight-from-contexts
Youtube動画、記事、ブログ、SNSなど特定の人物に対する様々な主観・客観コンテクスト情報をもとに、対象者の深層心理まで理解したペルソナを作成する。作成したペルソナに新たなコンテクストをインプットすることで、その人の発言・記述の真意を分析し、受け手が取るべきネクストアクションを導出する

## Quick Start

このアプリは Python CLI として動きます。基本の流れは次の通りです。

1. 環境を作る
2. 公開情報を `hifc ingest ...` で取り込む
3. `hifc persona build` でペルソナを作る
4. `hifc analyze` で会議メモを分析する
5. 必要に応じて `hifc bench` で過去検証を行う

### 1. 環境セットアップ

推奨は `uv` です。

```bash
uv sync --extra dev
uv run hifc --help
```

`uv` がない場合は Python 3.12+ の仮想環境を使います。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
hifc --help
```

動作確認:

```bash
hifc doctor
hifc --version
hifc ingest --help
hifc persona --help
hifc analyze --help
hifc bench --help
```

開発・検証用:

```bash
pytest
ruff check .
```

`uv` を使う場合は `uv run pytest`、`uv run ruff check .` でも実行できます。

### 2. LLM CLI の準備

MVP の LLM 実行は API 直叩きではなくローカル CLI 経由です。既定は Claude Code です。

```bash
claude --version
```

ログインが必要な場合は Claude Code のセッションを開き、プロンプト上で `/login` を実行してください。

Codex CLI を使う場合:

```bash
export HIFC_LLM_BACKEND=codex
codex exec --version
```

Claude を使う場合は通常 `HIFC_LLM_BACKEND` を設定しなくて構いません。

```bash
export HIFC_LLM_BACKEND=claude
```

### 3. 公開情報を取り込む

`person_id` はファイルパスにも使われるため、英数字・ハイフン・アンダースコア中心の安全な ID を使ってください。

URL:

```bash
hifc ingest url "https://example.com/article" \
  --person naval-ravikant \
  --type interview \
  --perspective third_party \
  --date 2024-01-01
```

YouTube 字幕:

```bash
hifc ingest youtube "https://www.youtube.com/watch?v=SDB2DiXofH4" \
  --person naval-ravikant \
  --date 2024-01-01
```

テキスト貼り付け:

```bash
hifc ingest paste \
  --person naval-ravikant \
  --type sns \
  --perspective first_person \
  --title "sample quote" \
  --text "Build specific knowledge. Escape competition through authenticity."
```

ファイル:

```bash
hifc ingest file ./notes.md \
  --person naval-ravikant \
  --type blog \
  --perspective third_party
```

CSV:

```bash
hifc ingest csv ./sources.csv --person naval-ravikant
```

フォルダ一括取り込み:

```bash
# 既定では data/persons/naval-ravikant/raw/ を再帰的に走査
hifc ingest folder --person naval-ravikant

# 任意のユーザー管理フォルダを指定
hifc ingest folder ./research/naval --person naval-ravikant

# 差分だけ確認し、sourceやmanifestを書き換えない
hifc ingest folder ./research/naval --person naval-ravikant --dry-run
```

`raw/` はユーザーが `.txt`、`.md`、`.pdf` を置く入力領域です。サブフォルダも再帰的に走査し、結果と差分は入力フォルダ直下の `.folder_manifest.json` に記録します。新規・変更ファイルだけを取り込み、削除済みファイルはmanifest上で論理削除します。

`data/persons/<person_id>/sources/` は正規化済み `SourceDocument` JSONを保存するシステム専有領域です。生ファイルを置いたり、`hifc ingest folder` の対象として直接指定したりしないでください。誤指定した場合、コマンドは書き込み前に拒否します。

CSV 列:

```csv
text,date,source_type,origin,author_perspective,title
"quoted or summarized source text",2024-01-01,interview,https://example.com,first_person,Interview title
```

対応する `source_type`:

```text
blog, interview, news, video_transcript, sns, book, meeting_note, other
```

ペルソナ構築用の公開情報には `meeting_note` を使わないでください。`meeting_note` は `hifc analyze` の入力用で、persona build からは除外されます。

### 4. ペルソナを作る

```bash
hifc persona build naval-ravikant
```

出力:

```text
data/persons/<person_id>/persona/persona-v<N>.json
data/persons/<person_id>/persona/persona-v<N>.md
```

表示:

```bash
hifc persona show naval-ravikant
```

特定 claim の根拠確認:

```bash
hifc persona explain naval-ravikant <claim_id>
```

`claim_id` は `persona show` や JSON 出力で確認できます。

### 5. 会議メモを分析する

ファイル入力:

```bash
hifc analyze naval-ravikant --input ./meeting_notes.txt
```

標準入力:

```bash
cat ./meeting_notes.txt | hifc analyze naval-ravikant --input -
```

URL 入力:

```bash
hifc analyze naval-ravikant --input "https://example.com/meeting-note"
```

出力:

```text
data/persons/<person_id>/analyses/<date>-<slug>.json
data/persons/<person_id>/analyses/<date>-<slug>.md
```

分析結果には、meeting note のセグメント、心理的解釈、推奨 next action、risk alerts、source attribution、confidence が含まれます。

### 6. Benchmark を使う

Benchmark は「過去のある時点までの情報だけで予測を作り、その後の公開情報で人間が妥当性を判定する」ための仕組みです。

ケースファイルを作ります。

```bash
mkdir -p benchmarks/cases
```

`benchmarks/cases/naval-example.yaml`:

```yaml
case_id: naval-example
person_id: naval-ravikant
cutoff_date: 2024-01-01
input_source_ids:
  - src-example
prediction_tasks:
  - task_id: task-growth
    prompt: "What kind of startup advice is this person likely to give?"
    evaluation_window: "2024-01-01 to 2025-01-01"
judge: human
```

実行:

```bash
hifc bench run naval-example
```

人間レビュー結果を登録:

```bash
hifc bench judge naval-example task-growth \
  --verdict VALID \
  --evidence-url "https://example.com/follow-up"
```

集計:

```bash
hifc bench score naval-example
```

`verdict` は `VALID`、`INVALID`、`UNVERIFIABLE` のいずれかです。

## Data Layout

主な生成物は `data/` と `benchmarks/` に保存されます。

```text
data/
  persons/<person_id>/
    raw/                         # user-owned folder ingest input + manifest
    sources/<source_id>.json
    evidence/evidence.jsonl
    evidence/extraction_state.json
    persona/persona-v<N>.json
    persona/persona-v<N>.md
    analyses/<date>-<slug>.json
    analyses/<date>-<slug>.md

benchmarks/
  cases/<case_id>.yaml
  predictions/<case_id>.jsonl
  results/results.jsonl
```

`data/persons/naval-ravikant/` には実地検証済みのサンプル persona が含まれています。最初に触る場合は、これを使って `hifc persona show naval-ravikant` と `hifc analyze naval-ravikant --input ...` から試すのが早いです。

## Troubleshooting

### `uv: command not found`

`uv` が未導入です。`uv` を入れるか、仮想環境方式を使ってください。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
```

### Claude CLI の login / credits エラー

Claude Code のセッションを開き、プロンプト上で `/login` を実行してください。利用 credit や subscription の問題がある場合、実 LLM E2E は失敗します。テスト自体は MockBackend で実行できます。

### YouTube transcript が取得できない

動画に字幕がない、字幕が公開されていない、または YouTube 側の仕様変更が原因です。CLI は fallback として、字幕を手動コピーして `hifc ingest paste --type video_transcript ...` で入れる方法を表示します。

### URL ingest が拒否される

SSRF 防止のため、localhost、private IP、link-local、reserved、CGNAT、NAT64、IPv4 embedded IPv6、proxy 経由などは拒否します。公開 Web ページの URL を使ってください。

### 同じテキストを再取り込みしたら何も変わらない

同一 raw text は同じ `source_id` になります。metadata も同一なら安全な no-op になり、`retrieved_at` も更新しません。metadata が異なる場合は上書きせず conflict として拒否します。

## Development Notes

このリポジトリは Python 3.12+ / `uv` / pydantic v2 / Typer / pytest / ruff を前提にした CLI アプリケーションとして実装しています。

```bash
uv sync --extra dev
uv run pytest
uv run ruff check .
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

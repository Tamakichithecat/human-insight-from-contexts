# DESIGN_FOLDER_INGEST.md — `hifc ingest folder` 追加機能 技術設計書

**Author:** Architect
**Date:** 2026-08-22
**Input:** FEATURE_REQUEST_FOLDER_INGEST.md / FOLDER_INGEST_OPERATIONAL_REQUIREMENTS.md(EndUser Q1–Q5 回答, REQUIREMENTS_READY)
**Base:** DESIGN.md(MVP, UAT_PASS 済み)/ 現行実装(`hifc/ingest/*`, `hifc/storage/repository.py` 等)
**Status:** DESIGN_READY

---

## 0. 設計サマリ

既存の個別 ingest コマンド(`hifc ingest url|file|csv|paste|youtube`)に加え、フォルダ単位でバッチ ingest する `hifc ingest folder <path> --person <id>` を追加する。ユーザーが生ファイル(.txt/.md/.pdf)を自由に配置・整理できるディレクトリを走査し、前回実行時との差分(`added / changed / deleted / unchanged / error`)を計算・表示し、新規/変更ファイルのみを正規化して既存の `sources/` に書き込む。実行結果は監査用マニフェスト(`.folder_manifest.json`)として git 管理可能な形で永続化する。

**この設計での最重要決定は §1 にある**: FEATURE_REQUEST が想定した「`data/persons/<id>/sources/` 自体をユーザーの生ファイル置き場にする」案は、既存実装と**直接衝突し実データを破壊しうる**ため採用しない。代わりに新設ディレクトリ `raw/` をユーザーの生ファイル置き場とし、`sources/` は従来どおり「システム生成の正規化済み JSON 専用」のまま維持する。

既存パイプライン(persona 構築・分析・ベンチマーク)への変更は一切ない。folder ingest は ingest 層に閉じた追加機能であり、evidence 抽出や persona 再構築を自動トリガーしない(既存の `hifc ingest *` との一貫性を維持)。

---

## 1. 重大な設計判断: `sources/` と `raw/` の分離(必読)

### 1.1 問題

FEATURE_REQUEST_FOLDER_INGEST.md の R1/R4 は、ユーザーが生ファイルを置く場所として `data/persons/<person_id>/sources/` を例示し、そこに `.folder_manifest.json` を生成するとしている。

しかし現行実装(`hifc/storage/repository.py`)では **`sources/` は既にシステム専有ディレクトリ**である:

- `DataRepository.write_source()` がシステム生成の `SourceDocument` を `sources/<source_id>.json` として書き込む(`source_id` は content hash 由来)
- `DataRepository.read_sources()` は `sources/*.json` を **すべて** `SourceDocument.model_validate_json()` で読もうとする(§ 実装確認: `hifc/storage/repository.py:52-53`)
- 実データで確認済み: `data/persons/naval-ravikant/sources/` には既に `src-*.json` が5件存在し、稼働中の persona/evidence から参照されている

もし `.folder_manifest.json` を `sources/` 直下に書くと、次回 `read_sources()` 実行時に `SourceDocument.model_validate_json()` が manifest の JSON をパースしようとして **必ず例外で落ちる**。ユーザーの生 txt/md/pdf 自体は拡張子フィルタで無害だが、manifest ファイルは `*.json` グロブに直接ヒットする。これは要件が想定していなかった実装上の衝突であり、Architect として構造的に回避する。

### 1.2 決定

| ディレクトリ | 所有者 | 内容 | 既存動作 |
|---|---|---|---|
| `data/persons/<id>/sources/` | **システム**(不変) | 正規化済み `SourceDocument` JSON(`src-*.json`) | 変更なし。folder ingest からは `write_source_safely()` 経由でのみ書き込む |
| `data/persons/<id>/raw/`(新設) | **ユーザー** | folder ingest の走査対象。生の `.txt/.md/.pdf`(サブフォルダで自由に整理可)+ `.folder_manifest.json` | 新設。git 管理対象 |

`hifc ingest folder <path>` の `<path>` はユーザー指定だが、**既定値は `data/persons/<person_id>/raw/`**(§4 CLI 参照)。CLI ヘルプと README で「`sources/` を直接指定しないこと」を明記する。

**さらに、フェイルセーフとして構造的ガードを実装する**(Developer1 所有): `<path>` を解決した絶対パスが、その `person_id` の `DataRepository.person_dir(person_id) / "sources"` と一致する場合、folder ingest はマニフェスト書き込み前に明確なエラーで中断する(`FolderIngestError: refusing to write .folder_manifest.json into the system-owned sources/ directory; use raw/ instead`)。これにより、ユーザーが誤って `sources/` を対象に指定しても実データは破壊されない。

この分離により、EndUser が要求した「フォルダ構造がペルソナの基盤を可視化する」「git 履歴が監査証跡になる」という本質的な要求は `raw/` ディレクトリと `.folder_manifest.json` によってそのまま満たされる。見た目のパス例(要件文書の `sources/...`)とは異なる点のみユーザーへの申し送り事項とする(§10)。

---

## 2. Manifest schema(Developer1 所有: `hifc/schemas/folder_manifest.py`)

```python
FolderEntryStatus = Literal["active", "deleted", "error"]
DetectionSource = Literal["filename_hint", "extension", "default"]

class FolderManifestEntry(StrictBaseModel):
    relative_path: str = Field(min_length=1)   # raw/ からの相対パス。サブフォルダ含む文字列そのまま(フラット処理のキー)
    status: FolderEntryStatus
    content_hash: ContentHash | None = None    # error 時は None
    source_id: SafeId | None = None            # error/deleted 時は None のことがある(deleted は直近成功時の値を保持)
    detected_type: SourceType | None = None
    inferred_from: DetectionSource | None = None
    bytes: int | None = None
    chunks: int | None = None
    error_msg: str | None = None
    first_ingested_at: datetime | None = None
    last_ingested_at: datetime | None = None
    deleted_at: datetime | None = None

class FolderManifestStats(StrictBaseModel):
    total_active: int = Field(ge=0)
    total_deleted: int = Field(ge=0)
    total_error: int = Field(ge=0)
    total_bytes: int = Field(ge=0)
    total_chunks: int = Field(ge=0)

class FolderManifest(StrictBaseModel):
    person_id: SafeId
    folder_path: str = Field(min_length=1)     # 走査対象パス(相対パス文字列。表示用+監査用)
    last_run_at: datetime
    entries: list[FolderManifestEntry]
    stats: FolderManifestStats
```

- `entries` は `relative_path` をキーとした**一意な**リスト(重複禁止。保存時に検証)。deleted になったエントリも削除せず**残す**(要件 Q5: 論理削除、監査証跡)
- ファイル名: `.folder_manifest.json`(走査対象ディレクトリ直下)。読み書きは新規モジュール `hifc/ingest/folder_manifest_io.py`(Developer1)が担当し、`DataRepository` と同様のパストラバーサル防止(`resolve()` + 走査対象ルート内であることの検証)を独立に実装する(`DataRepository` の `root` 制約とは別スコープ — 走査対象は data root 外にもなり得るため)

---

## 3. Diff / status model

要求された5値 `added / changed / deleted / unchanged / error` は**一時的な計算結果**であり、永続化される `FolderManifestEntry.status`(`active/deleted/error`)とは別のモデルとして扱う(diff は「今回の実行で何が起きたか」、manifest status は「現在の恒常状態」)。

```python
DiffStatus = Literal["added", "changed", "deleted", "unchanged", "error"]

class FolderDiffEntry(BaseModel):
    relative_path: str
    diff_status: DiffStatus
    previous_content_hash: str | None   # 前回マニフェストの値。added なら None
    current_content_hash: str | None    # 現在ファイルの値。deleted なら None
    error_msg: str | None = None        # diff_status == "error" のときのみ

class FolderDiffResult(BaseModel):
    entries: list[FolderDiffEntry]

    def counts(self) -> dict[DiffStatus, int]: ...
```

### 3.1 diff 判定アルゴリズム(Developer1 が純関数として提供、Developer2 が呼び出す)

```python
def compute_diff(
    previous: FolderManifest | None,
    current_files: dict[str, str],   # relative_path -> content_hash(読み取り成功分のみ)
    read_errors: dict[str, str],      # relative_path -> error message(読み取り失敗分)
) -> FolderDiffResult
```

1. `current_files` に存在し、`previous` に同じ `relative_path` がない → `added`
2. `current_files` に存在し、`previous` にあり `content_hash` が一致 → `unchanged`
3. `current_files` に存在し、`previous` にあり `content_hash` が不一致 → `changed`
4. `previous` の `status="active"` エントリのうち、`current_files` にも `read_errors` にも現れない(=ファイルが filesystem から消えた)→ `deleted`
5. `read_errors` に含まれるファイル(読み取り/抽出自体が失敗)→ `error`(`previous_content_hash` は前回値があれば埋める)

**決定論性**: 純粋にファイルシステムの現在状態とマニフェストの前回状態のみから計算する(LLM 不使用)。これは `hifc/scoring/confidence.py` と同じ「コードで決定論的に計算し、単体テストで境界値を固定する」設計方針(DESIGN.md §3)を踏襲する。

---

## 4. CLI flow(Developer2 所有: `hifc/cli/ingest.py` に `folder` サブコマンド追加)

```
hifc ingest folder [<path>] --person <person_id> [--dry-run]
```

- `<path>`(省略可、位置引数): 走査対象ディレクトリ。**省略時の既定値は `data/persons/<person_id>/raw/`**(存在しなければ自動作成)。明示指定も可(要件 R5「rigid naming なし」を尊重しつつ、既定パスで「まず `raw/` に置けばよい」という自明な体験を提供)
- `--person`(必須): person_id
- `--dry-run`: diff計算・表示のみ。`sources/` への書き込み・manifest 更新を一切行わない

### 4.1 実行フロー(共通、dry-run の有無で分岐)

```text
1. path を解決。§1.2 のガード(path が <person>/sources/ と一致するなら即エラー終了)
2. path 配下を再帰的に walk し、.txt/.md/.pdf ファイルを列挙(フラット処理: サブフォルダは無視し relative_path 文字列にのみ反映)
3. 各ファイルについて内容読み取り(.pdf は既存の extract_pdf_text 再利用)。失敗はここで捕捉し read_errors に記録(処理は継続 — partial failure)
4. 前回の .folder_manifest.json を読み込み(存在しなければ previous=None)
5. compute_diff() で FolderDiffResult を得て、コンソールに NEW/MODIFIED/UNCHANGED/DELETED/ERROR を表示
6. --dry-run ならここで終了(exit code 0、ただし error 検出があれば「差分表示のみ、実行時にエラーが出る見込み」の警告を添えて表示。書き込みは一切しない)
7. --dry-run でなければ:
   a. diff_status が added/changed のファイルのみ、source_type/author_perspective/language を自動検出(§5)した上で
      build_source_document() 相当のロジックで SourceDocument を構築し、write_source_safely() で sources/ へ書き込む
   b. write_source_safely() が SourceMetadataConflictError を送出した場合、そのファイルのみ error 扱いにしてマニフェストに記録し、他ファイルの処理は継続する(partial success)
   c. diff_status が unchanged のファイルは再処理しない(write_source_safely すら呼ばない — evidence抽出コスト節約が目的の要件どおり、ingest層でも無駄なI/Oをしない)
   d. diff_status が deleted のファイルは sources/ 側を一切操作しない。manifest 上の該当エントリを status="deleted", deleted_at=now に更新するのみ
   e. diff_status が error のファイルは manifest に status="error", error_msg を記録
   f. 新しい FolderManifest を構築し(active/deleted/error の最新状態を反映)、.folder_manifest.json に書き込む
   g. サマリを表示し、1件以上 error があれば非ゼロ終了コード(typer.Exit(1))。成功分は書き込み済みのまま維持(要件どおり: 失敗しても他の成功を巻き戻さない)
```

### 4.2 出力例

```text
Scanning: data/persons/naval-ravikant/raw/ (person=naval-ravikant)
Comparing against previous manifest...

NEW:
  + 2026-08/recent-interview.txt
MODIFIED:
  ~ book-quotes.txt (hash changed)
UNCHANGED:
  - podcast-excerpt.txt
  - wikipedia-article.md
DELETED:
  - old-interview.txt (marked deleted; source data retained)
ERROR:
  ! corrupted.pdf (PDF parse failed: malformed stream at page 5)

Processing 2 file(s) (new/modified)...
  ✓ 2026-08/recent-interview.txt → src-abc123... (interview, 1.2 KB, 3 chunks)
  ✓ book-quotes.txt → src-def456... (book, 2.1 KB, 5 chunks)

Manifest updated: data/persons/naval-ravikant/raw/.folder_manifest.json
2 succeeded, 1 failed (see manifest for details), 1 marked deleted.
Next: run `hifc persona build naval-ravikant` to incorporate new sources.
```

**persona 自動構築はしない** — 既存の全 ingest コマンド(`url/file/csv/paste/youtube`)と同様、ingest と persona 構築は分離されたままとする(一貫性優先。FEATURE_REQUEST の出力例にあった自動 persona 再構築はこの設計では不採用)。代わりに次に打つべきコマンドを最後の1行で案内する。

---

## 5. Metadata 自動推定(Developer1 所有の純関数、`hifc/ingest/detect.py`)

要件 Q1 に基づく決定論的ルール(LLM 不使用、テスト可能な関数):

```python
def detect_source_type(filename: str) -> tuple[SourceType, DetectionSource]:
    """
    1. filename に `[xxx]` プレフィックスがあれば、以下のヒントマップで解決:
       interview→interview, video/transcript→video_transcript, book→book,
       news/article→news, blog→blog, sns→sns, meeting/meeting_note→meeting_note
       マッチすれば ("filename_hint" とともに返す)
    2. 拡張子が .pdf → ("book", "extension")
    3. それ以外(.txt/.md でヒントなし) → ("other", "default")
    """

def detect_language(text: str) -> str:
    """ひらがな/カタカナ/漢字の含有率が閾値(例: 全文字の5%)以上なら "ja"、それ以外は "en"。
    要件の "language → auto-detect" を満たす最小実装。外部依存(langdetect等)は追加しない。"""

AUTHOR_PERSPECTIVE_DEFAULT: AuthorPerspective = "third_party"  # 要件どおり固定値、ヒントなし
```

- `published_at` は自動抽出しない(要件どおり常に `None` — テキストからの日付抽出は非対応、Non-Requirements)
- これらの関数は `hifc/persona` の理論ルーブリックとは無関係の**純粋なファイル/文字列処理**であり、confidence モデル同様「決定論的・単体テスト可能」を徹底する

---

## 6. Partial failure semantics(横断ルール)

| 失敗の種類 | 扱い |
|---|---|
| ファイル読み取り失敗(PDF 破損等) | diff 段階で `error` 分類。他ファイルの走査・処理は継続 |
| `write_source_safely()` の `SourceMetadataConflictError`(同一 content_hash だが metadata 不一致 — 例: 以前と異なるヒント検出で source_type が変わった) | 当該ファイルのみ manifest に `status="error"` として記録し継続。既存の冪等性ロジック(DESIGN.md 実装済み)をそのまま尊重し、folder ingest 側で上書きしようとしない |
| その他の予期しない例外(pydantic 検証エラー等) | 汎用 `IngestError` として捕捉し当該ファイルのみ error 化。**バッチ全体を止める例外はマニフェスト I/O 自体の失敗(パストラバーサル拒否等)のみ** |
| コマンド終了コード | 1件でも error があれば `exit 1`。ただし成功分の書き込み・manifest 更新は実行済みのまま(ロールバックしない) |

---

## 7. 既存コンポーネントとの統合

| コンポーネント | 統合方法 | 変更要否 |
|---|---|---|
| `SourceDocument` / `build_source_document()` | folder ingest はこれをそのまま利用して SourceDocument を構築(source_type/language を §5 の自動推定関数から供給する点のみ既存 CLI と異なる) | 変更なし |
| `write_source_safely()` | そのまま利用。冪等性(同一内容+同一メタデータは true no-op)・競合検知(`SourceMetadataConflictError`)は既存ロジックを folder ingest が活用する側 | 変更なし |
| `DataRepository`(`sources/`, `initialize_person` 等) | `sources/` への書き込みパスとして従来どおり使用。`raw/` や manifest の read/write は `DataRepository` を経由せず新規モジュールが独立に扱う(§1.2 のガードのみ `DataRepository.person_dir()` を参照) | 変更なし(新規メソッド追加なし) |
| Source attribution(Evidence/Claim の参照整合性) | folder ingest は `sources/` への書き込みのみ行い、evidence 抽出・persona 再構築はトリガーしない。既存の `hifc persona build` フローに一切影響しない | 変更なし |
| Benchmark(cutoff リーク防止) | folder ingest で生成される `SourceDocument.published_at` は既定 `None`(要件どおり)。既存の cutoff 検証ロジックの `published_at` 欠落時の扱いに準拠し、folder ingest 固有の特別扱いはしない | 変更なし |
| 既存 CLI(`ingest url/file/csv/paste/youtube`) | 完全に維持。folder は追加サブコマンドであり置き換えではない(要件 Backward Compatibility) | 変更なし |

---

## 8. 受け入れ条件(Acceptance Criteria)

1. `hifc ingest folder <path> --person <id> --dry-run` は書き込みを一切行わず、`added/changed/deleted/unchanged/error` を正しく分類・表示する
2. `hifc ingest folder <path> --person <id>`(dry-run なし)は新規/変更ファイルのみ `sources/` へ書き込み、`.folder_manifest.json` を更新し、エラーファイルがあっても他ファイルの処理を継続する(partial success)
3. 同一ディレクトリへの2回目の実行で、`unchanged` 判定のファイルは再処理されない(`write_source_safely` すら呼ばれないことをテストで確認)
4. `raw/` からファイルを削除して再実行すると、対応する manifest エントリが `status="deleted"` としてマークされ、`sources/` 配下の該当 `SourceDocument` JSON は**削除されない**
5. `write_source_safely` が `SourceMetadataConflictError` を送出するケース(同一content・異なるメタデータ再検出)で、当該ファイルのみ `error` としてマークされ、バッチ全体は継続する
6. `<path>` が `data/persons/<id>/sources/` と一致する場合、書き込み前に明確なエラーで中断し、`sources/` 配下は一切変更されない(§1.2)
7. マニフェスト・走査対象パスの双方でパストラバーサル(`..` 等)が拒否される
8. 既存の個別 ingest コマンド・`persona build`・`analyze`・`bench` の動作・既存テストに回帰がないこと(全既存テスト green)
9. 新規テスト(diff 計算の5分類・manifest ラウンドトリップ・partial failure・deletion detection・idempotent re-run・§1.2 ガード)が green

---

## 9. 担当分担・着手順序

### フェーズ A(先行、他をブロック)— Developer1

1. `hifc/schemas/folder_manifest.py`: `FolderManifest` / `FolderManifestEntry` / `FolderManifestStats` / `FolderDiffEntry` / `FolderDiffResult`(§2, §3)
2. `hifc/ingest/folder_manifest_io.py`: manifest の read/write(パストラバーサル防止含む)
3. `compute_diff()` 純関数(§3.1)+ 網羅的単体テスト(5分類全パターン、previous=None、previous に active/deleted/error が混在するケース)
4. `hifc/ingest/detect.py`: `detect_source_type()` / `detect_language()` + 単体テスト(§5)
5. §1.2 の構造的ガード関数(`path` が対象 person の `sources/` と一致するかの判定)+ 単体テスト

**完了条件**: 上記全モジュールの単体テスト green。Developer2 が fixture ベースで folder ingest の統合ロジックを組み立てられる状態。→ `DEV_DONE`

### フェーズ B(Developer1 完了後)— Developer2

1. `hifc/ingest/folder.py`: 再帰 walk(フラット処理)、read_errors 収集、diff 実行、added/changed ファイルの build+write、deleted/error のマニフェスト反映、サマリ生成
2. `hifc/cli/ingest.py` に `folder` サブコマンド追加(`--dry-run` 含む、§4.2 の出力フォーマット)
3. 統合テスト: dry-run 出力の分類正しさ、実行後の `sources/` 書き込み内容、2回目実行での unchanged スキップ、削除検知、`SourceMetadataConflictError` の partial failure 処理、§1.2 ガードの CLI レベル動作確認

**完了条件**: §8 の受け入れ条件 1–7 が実テストで green。既存 `hifc ingest *` / `persona` / `analyze` / `bench` の既存テストスイート回帰なし(9)。→ `DEV_DONE`

### Developer3

本機能に直接の実装担当はなし(persona/analysis/bench への変更が無いため)。統合フェーズで既存回帰テスト(analysis/bench 側)が green であることの確認のみ担当。

### マージ順序

`Developer1 → Developer2`(直列、並行作業なし — フェーズ B はフェーズ A のモジュールに直接依存するため)。

---

## 10. 注意点・EndUser への申し送り

1. **パス名の相違(重要、要説明)**: FEATURE_REQUEST の例示パス(`data/persons/naval-ravikant/sources/` にユーザーが生ファイルを置く)は、既存実装の `sources/` ディレクトリ専有(正規化済み JSON 置き場)と直接衝突するため**採用しません**。代わりに新設の `raw/` ディレクトリ(既定パス)を生ファイル置き場とします。「フォルダ構造で持ちデータを可視化し、git 履歴が監査証跡になる」という本質的な要求は `raw/` + `.folder_manifest.json` で満たされます。この点は Requirements/EndUser に一言確認いただくのが望ましいですが、既存データ破壊を避けるための技術的必然のため、設計変更として先に進めます(§1)
2. **persona 自動再構築はしない**: FEATURE_REQUEST の出力例には persona 自動再構築が含まれていましたが、既存の ingest/persona 分離を維持し、次のコマンドを案内するだけに留めます(§4.2)。自動連携は Phase 2 候補として保留
3. **削除はカスケードしない**(要件どおり): `raw/` からファイルを消しても `sources/` の SourceDocument や、それを参照する evidence/persona には一切手を加えません。既存 persona が「今は raw/ にない情報」に基づいていても、再構築するまでそのまま残ります
4. **メタデータ自動推定は保守的**: ヒントがない場合は `source_type="other"` に倒す設計です(過度な推測をしない)。誤判定時はユーザーが個別 `hifc ingest file --type ...` 等で明示的に再取り込みするか、Phase 2 のメタデータ編集機能を待つ運用になります

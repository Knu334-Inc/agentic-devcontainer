---
name: agentic-orchestration
description: Use when running Superpowers design, planning, implementation or independent review with the three-model role split in this DevContainer.
---

# 3 モデルによる Superpowers

Superpowers の手順を置き換える Skill ではない。各工程の実際の Skill を先にロードし、その要求事項・ユーザー承認・TDD・検証・Git の制約を維持する。この Skill は担当モデルと受け渡しだけを規定する。

## 役割

| 工程 | 担当 |
|---|---|
| 要件の聞き取り・判断・進捗・承認 | Antigravity オーケストレーター（既定 Neon） |
| 仕様・設計の起草と修正、実装計画の起草と修正 | Claude Code 設計担当（既定 Opus） |
| 設計・計画・Task の仕様/品質・最終ブランチの独立レビュー | Codex 独立レビュー担当（既定 Astra） |
| プロダクト実装・テスト | SDD の Task ごとに `agentic-role implement`（既定 Codex / Astra / max、Claude 切替可）。Gemini は利用者が明示した場合のみネイティブ実装担当 |

モデルと推論強度は利用者の設定（既定 Neon / high、Opus / medium、Astra / max）に従う。ユーザーが個別に指定した場合だけ、設計・レビュー・実装呼び出しの `--model`・`--effort` で上書きできる。設定されたモデルが利用できなければ未完了とし、別モデルで代替しない。Codexレビューのサンドボックスも利用者設定に従う（既定 danger-full-access、ネイティブ read-only が動く環境では read-only を選択可能）。勝手に変更・失敗時に降格しない。

実装担当のセッションに設計・レビュー担当を兼務させない。同じプロバイダー/モデルを選んでも、それぞれ独立したセッションを使う。ネイティブのサブエージェントへのレビュー委任を求める Skill では、対応するレビュー用テンプレートと判定条件を保持し、下記の Codex レビュー呼び出しに置き換える。設計担当・レビュアーの返答は提案・証拠であって、ユーザー承認ではない。

## 設計／計画

1. brainstorming をロードし、オーケストレーターがユーザーから目的・制約を確定する。設計担当には確定事項、関連ファイル、当該 Skill の要件だけを渡す。
2. `agentic-role design` に設計依頼のプロンプトを標準入力から渡す。設計担当は読み取り専用で Markdown 案を返す。利用者・プロジェクトに別の言語指定がなければ、自然で明確な日本語、一般的な技術用語、略語や専門用語の短い説明を求める。オーケストレーターは返答の不自然な直訳や曖昧な表現を校正し、意味が不明な点は同じ設計セッションに確認する。仕様・制約・期待値・数値・識別子・コマンド・引用ログの内容を推測で変更しない。確認・校正済みの案を指定された spec ファイルへ保存する。
3. 校正後の候補を固定して独立レビュアーに依頼する。指摘があれば同じ設計セッションに修正依頼し、修正版も同じ手順で校正してから候補を更新し、同じレビューセッションで再レビューする。レビュー済み候補を文章だけでも変更する場合は、新しい候補として再レビューする。
4. Superpowers のユーザー設計承認を得た後に writing-plans をロード。同様に設計担当で計画案を作成し、校正・候補固定・独立レビューを経る。計画承認前に実装を開始しない。

例（作業用プロンプト/結果はリポジトリ外の自分の一時ディレクトリに置く。実際のファイル名とセッション ID を使う）:

```bash
agentic-role design < /tmp/design-prompt.md > /tmp/design-result.json
agentic-role design --resume "$DESIGN_SESSION_ID" < /tmp/design-fix.md > /tmp/design-fix.json
```

成功 JSON の `result` と `session_id` を取り出す。コマンドの非ゼロ終了、空の結果、認証切れを成功として扱わない。モデルの自己申告ではなく、起動時のモデル指定（結果の `requested_model` と `requested_effort`）と CLI の報告を確認する。セッション再開で、意図せず別モデルを指定しない。

## 独立レビュー

- 各レビューは対象のベース SHA、候補 SHA（または未コミットなら変更・新規ファイルのハッシュ一覧）、spec/plan/テスト結果を明示し、対象のファイルを固定する。作業中の別コピーや秘密ファイルは渡さない。レビューの間は候補を書き換えない。
- Superpowers の該当レビュー用テンプレートをプロンプトに織り込み、新規のレビュー対象には新規セッションを使う。同じ対象の修正版には前のセッション ID を使う。指摘を一度に網羅するよう指示する。
- 終了コード 0、`verdict=APPROVE`、指摘 0、候補識別子の一致、レビュー前後のハッシュ一致をすべて確認する。終了コード 3 は修正が必要、その他は未完了。レビュー結果から実行コードへの変更は行わない。
- 指摘を反映したら必要なテストを再実行し、新しい候補を固定して再レビューする。既知の制限はユーザーが受け入れたものだけを記録し、その合意を再レビュー依頼に含める。

```bash
agentic-role review --candidate "$CANDIDATE_ID" < /tmp/review-prompt.md > /tmp/review-result.json
agentic-role review --candidate "$NEW_CANDIDATE_ID" --resume "$REVIEW_SESSION_ID" < /tmp/review-fix.md > /tmp/review-fix.json
```

レビュー指摘と確認済みの結果をプロジェクトのレビュー記録に残す。異常終了／上限の場合はセッション ID、次に再開できる時刻、候補を進捗記録に残す。上限まで繰り返し呼ばない。指定モデル以外で勝手に代替しない。

## 実装・完了

- 計画承認後は利用者が別の実行方法を明示しない限り、現在インストールされている `subagent-driven-development` Skill をロードして従う。実際の手順・台帳・Task 抽出・進捗記録・レビュー用テンプレートを読み、既存コミットと突き合わせる。承認済み計画、次の未完了 Task、BASE、再開する場合の実装セッション・担当モデル、必要な報告/レビュー証跡を一意に特定できない場合は推測せず停止して理由を報告する。スクリプト名や台帳形式を固定して独自に作り直さない。
- `AGENTIC_IMPLEMENT_PROVIDER`（既定 codex）の設定または利用者の明示指示に従い実装担当を決める。claude/codex は各 Task の新規実装セッションに SDD の実装指示書・同じ要件・必要な文脈・報告先・禁止事項を渡し、同一 Task の修正時のみ記録済みの正確なセッション UUID で `--resume` する（名前・履歴ファイルパスは不可）。Gemini を明示指定した場合はネイティブの SDD 実装担当を管理する。ネイティブ担当を起動できない場合に黙って別方式へ切り替えない。計画と利用者の並列度/権限の制約を守る。
- `agentic-role implement` は標準入力で実装指示を受け取り、provider/モデル/推論強度/セッションID/BASE/Task（指定時）と実装の状態をJSONで返す。 `--provider`、`--task`、`--base` は任意。BASE は省略しても現在HEADを記録・前後照合する。再開時の正しい担当・Task・BASE はオーケストレーターが現行SDDの記録と照合し、分からなければ停止する。helper自身は計画承認や過去の役割を証明しない。再開時に設定が変わっている場合は記録済みの provider/model/effort を個別指定し、同一性を確認する。失敗・未完了・異常終了を合格にしない。受け取ったIDと実装の報告を台帳/作業資料に記録する。
- 実装は承認された作業ディレクトリ・Task の編集とテストに限定し、実装担当は commit/push/merge しない。オーケストレーターが実際の変更・未追跡ファイル・テスト証跡を確認し、固定候補の差分/ハッシュ・SDDのTask指示書と報告を別セッションの独立レビュアーへ渡す。未コミット候補の場合は BASE→作業ツリーの全差分と新規ファイルを含むレビュー用資料を作る。承認済みのGit操作のみオーケストレーターが行い、現行SDDの台帳に記録する。実装の完了はレビュー承認ではない。
- 仕様レビューと品質レビューを省略せず、指摘があれば現行SDDの修正手順に沿って同じ実装セッションへ依頼する。独立レビュー用のセッションを実装で再利用しない。TDD・テスト・役割・候補固定の制約を維持し、既定 danger-full-access はOSで読取専用/作業範囲を強制するものではないため、役割指示と実証跡の照合を厳守する。

```bash
agentic-role implement < /tmp/approved-task-prompt.md > /tmp/implement-result.json
agentic-role implement --provider claude --task task-1 --base "$BASE" < /tmp/task-prompt.md > /tmp/implement-result.json
agentic-role implement --resume "$IMPLEMENT_SESSION_ID" < /tmp/task-fix.md > /tmp/implement-fix.json
```
- 全体のテスト、全ブランチレビュー、ユーザーの承認を Superpowers とプロジェクトのルール通りに行う。許可されていない push/merge、秘密情報の送信、無関係なファイル変更は行わない。
- 操作権限が必要な場合は、Antigravity の権限ダイアログで当該 helper の実行だけをユーザーに依頼する。オーケストレーター側の sandbox や firewall、利用者の選んだレビュー権限設定を勝手に変更しない。

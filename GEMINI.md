# Antigravity の作業分担

このファイルは Antigravity 用。共通のプロジェクトルールは AGENTS.md を優先する。

Superpowers を使用する設計・実装では、`agentic-orchestration` Skill を読み込み、Superpowers 本体の各 Skill とチェックポイントを使う。モデルの担当だけを次のように分ける。

- Gemini 4 Neon (xhigh): ユーザーとの対話、進捗管理、実装担当の配分、テスト結果の確認、承認管理。
- Claude Opus 5.6 (max): brainstorming / writing-plans の設計・計画案・指摘対応。必ず `agentic-role design` を介する。
- GPT-6.3 Astra (max): 設計、計画、Task ごとの仕様・品質、最終ブランチの独立レビュー。必ず `agentic-role review` を介する。

設計・レビュー担当の CLI が利用できない場合に、Neon 自身や別モデルで代用して合格にしない。上限、認証切れ、権限拒否、タイムアウトは未完了として記録する。秘密情報や認証情報、.env ファイルを読み取ったり出力したりしない。

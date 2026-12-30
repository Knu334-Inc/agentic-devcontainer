# リポジトリ間の認証・設定の共有

同じ Docker ホスト上で、agentic-devcontainer をテンプレートに作った別リポジトリから、同じ認証・グローバル設定を使えるようにする。履歴・会話・ワークスペースの信頼情報は共有しない。

## ボリュームの構成

| データ | ボリューム | 範囲 |
| --- | --- | --- |
| CLI のローカルホーム（Claude / Codex / Antigravity） | `claude-code-config` / `codex-config` / `antigravity-config` | Compose プロジェクト固有。既存の名前を維持 |
| 認証ファイル・グローバル設定・指定のカスタマイズ | `agentic-profile` | 外部固定名。起動前/正常終了後に対象だけ同期 |
| Linux Secret Service の暗号化キーチェーン | `antigravity-keyrings` | 外部固定名。解除用パスワードは保存しない |
| Cross-tool global Skills | `agentic-global-skills` | 外部固定名。 `~/.agents/skills/` のみ |
| シェル履歴・その他の `~/.agents/` | `claude-code-bashhistory` / `codex-agents` | Compose プロジェクト固有 |

各リポジトリに別の Compose プロジェクト名が付くようにする（デフォルトの DevContainer を想定。同じプロジェクト名を別リポジトリに意図的に指定しない）。同じ名前のディレクトリが複数ある場合も Compose プロジェクト名が別か確認する。

外部ボリュームは **Docker ホストで一度だけ** 作成する。

```bash
docker volume create agentic-devcontainer-profile
docker volume create agentic-devcontainer-keyrings
docker volume create agentic-devcontainer-skills
```

`.env.sample` の `AGENTIC_PROFILE_VOLUME`・`AGENTIC_KEYRINGS_VOLUME`・`AGENTIC_SKILLS_VOLUME` を共通にする。同じ Docker ホストでのみ共有される。他ユーザーや信頼できないリポジトリには別の3ボリュームを用意する。外部ボリュームは Compose の `down -v` の削除対象外だが、ボリューム自身の削除や prune は行わない。リポジトリの Git に認証情報や共有データが入ることはない。

## 共有対象の実体

実際の allowlist は [agentic-profile.py](../.devcontainer/agentic-profile.py) にある。新しい・不明なファイルを自動で共有しない。

- **Claude Code:** `~/.claude/.credentials.json`、`settings.json`、ユーザー全体の CLAUDE.md、Skills/agents/commands/rules。会話、チェックポイント、プロジェクト別メモリ、履歴、アカウントとプロジェクト情報が混在する `~/.claude.json`、プロジェクトスコープを含むプラグイン登録状態はローカルに残す。
- **Codex:** `~/.codex/auth.json`、`config.toml` のグローバル部分、ユーザーの AGENTS.md、Skills/prompts/rules。 `projects`（信頼設定）、`sqlite_home`、`log_dir`、`history` の設定はローカルの値を維持。セッション/アーカイブ、SQLite DB、索引、ログを共有しない。
- **Antigravity:** キーチェーン認証と `~/.gemini/antigravity-cli/settings.json` のグローバル部分、`~/.gemini/config/` 内の指定したグローバルカスタマイズ（Superpowers プラグインを含む）を共有する。 `trustedWorkspaces`、プロジェクト一覧、会話DB、brain、最後に開いた会話のキャッシュ、ログはローカル。キーチェーンに接続できない場合の認証ファイルへのフォールバックは共有対象外。

特に各コンテナ内の作業パスは `/workspace` で共通なので、**そのパスへの信頼設定は共有しない**。ユーザーが明示的に設定したグローバル権限・Skills・プラグインは共通になる。信用できる自分のリポジトリだけで利用すること。

## 普段の使い方

1. 最初のリポジトリで DevContainer を再ビルドし、[3モデル構成](three-model-orchestration.md) の手順で認証と Superpowers インストールを行う。既存の認証ファイルは共有側が未初期化であればそのまま取り込む。
2. CLI はこれまで通り `claude`・`codex`・`agy` を実行する。PATH の先頭にある薄い wrapper が、実 CLI の起動前に共有プロファイルを同期し、正常終了後に更新を反映する。CLI の保存方式を変えず、認証ファイルの atomic rename にも対応する。Superpowers の設計/レビュー用 helper も同じ wrapper 経由で動く。
3. 別のリポジトリで同じ外部ボリュームを使って起動する。各CLIの会話はローカルに新規保存され、共有のログイン/グローバル設定を取得する。Antigravity は `agentic-session` でキーチェーンを解除する（アカウントの再ログインとは別）。
4. グローバル設定をCLI外で変更した場合は `agentic-profile sync claude`、`agentic-profile sync codex`、または `agentic-profile sync agy` で明示的に同期できる。正常終了した logout による共有認証ファイルの削除も次回同期で各リポジトリに反映する。

### 同時実行の制限

トークンの更新競合を防ぐため、同じプロバイダーの foreground CLI は共有プロファイルにつき1つずつ。Neon・Opus・Astra のように別プロバイダーは同時利用できる。共有キーチェーンは `agentic-session` 1つずつ（別のリポジトリへ移るときは以前のシェルを終了）。認証の再発行を避けるため、デタッチ型サーバー・バックグラウンドCLIや実バイナリの直接起動を共有モードで併用しない。Antigravity は standalone、Codex は no-daemon を使う。

### 既存データの移行・競合

既存のプロジェクト固有ボリューム名は維持するので、旧会話/DBはそのまま残る。初回同期で共有側とローカル側に異なる認証や設定が既にある場合、どちらも上書きせず停止する。両方を確認してから該当CLIについて片方を明示する。

```bash
# このリポジトリの既存設定を共通設定にする場合（競合項目のみ）
agentic-profile resolve claude --prefer local
# 共通設定をこのリポジトリへ適用する場合（競合項目のみ）
agentic-profile resolve claude --prefer shared
```

競合時に選ばなかった版は、そのリポジトリのローカル CLI ホーム下の `.agentic-profile-conflicts/` に退避される。認証情報も含み得るため、公開・Git 登録しない。異常終了中に認証ファイルが変わった場合も勝手に共有しない。必要なら正しいアカウントで再認証してから明示解決する。

旧 `codex-agents` ボリュームの Skills ディレクトリは新しい外部 Skills ボリュームで覆われるが削除しない。旧プロジェクトの Skills を移す必要がある場合は旧ボリューム名を確認し、停止中に必要な Skills だけを重複確認の上で移す。既に旧プロジェクト専用の Antigravity キーチェーンを作っていた場合も、旧ボリュームは残る。暗号化キーチェーン同士を自動で合成せず、新しい共通キーチェーンで初回だけログインするか、責任を持って選んだ1つの旧キーチェーンから移行する。

既存 Context7 と statusline 初期化は共有設定の取り込み後に実行する。共有プロファイルが競合・使用中の場合でもコンテナ自体は開き、初期化は保留される。競合を解消または他CLIを閉じてから `init-agentic-profile.sh` を再実行する。

## 検証

```bash
~/.local/share/agentic-profile-venv/bin/python -m unittest discover -s tests -v
```

コンテナ外で模擬テストを実行する場合:

```bash
python3 -m venv /tmp/agentic-profile-test
/tmp/agentic-profile-test/bin/pip install tomlkit==0.13.3
PYTHONDONTWRITEBYTECODE=1 /tmp/agentic-profile-test/bin/python -m unittest discover -s tests -v
```

実環境では、2つのリポジトリを別 Compose プロジェクトで起動し、A で各 CLI を認証し、設定を変更して終了→B で認証状態・設定を確認→Bの会話がAに出ないこと、キー/更新・競合時に破損や信頼設定の持ち越しがないことを確認する。実アカウントでの動作確認なしに認証の再利用を保証しない。

参考：[Docker Compose volumes](https://docs.docker.com/reference/compose-file/volumes/)・[Claude Code settings](https://code.claude.com/docs/en/settings)・[Codex config](https://developers.openai.com/ja-JP/docs/config-file/config-reference)・[Antigravity CLI 設定](https://antigravity.google/docs/cli/reference/)。

# 3 モデル構成（Antigravity + Superpowers）

既存の Claude Code と Codex CLI に Antigravity CLI を追加する。3 つとも自分のアカウントでログインして使う。Superpowers 本体はフォークせず、Antigravity の `GEMINI.md` と専用 Skill で分担を指定する。

| 役割 | モデル | CLI |
| --- | --- | --- |
| オーケストレーター・実装管理 | Gemini 4 Neon（既定 high） | agy |
| 設計・実装計画 | Claude Opus 5.6（既定 medium） | claude |
| 独立レビュー | GPT-6.3 Astra（既定 max） | codex |

## 初回セットアップ

1. 最初にホストで [外部共有ボリュームとリポジトリ用領域](shared-agent-profile.md) を用意し、DevContainer を再ビルドする。認証・グローバル設定と、リポジトリ固有の会話を1ボリューム内の異なる領域に保持する。
2. Linux の Secret Service を利用するため、コンテナのターミナルで次を実行する。パスワードはログインキーチェーンの新規作成・解除に使うローカルのパスワード。Google のパスワードではない。空のパスワードやファイルへの平文保存は使わない。

   ```bash
   agentic-session
   ```

   以降の操作は同じ D-Bus セッション（起動された Zsh）で行う。コンテナを再作成してもボリュームは残るが、新しいセッションではキーチェーンの解除が必要。Secret Service の接続や解除に失敗したら先へ進まず、[公式トラブルシューティング](https://antigravity.google/docs/cli/troubleshooting/)を確認する。

3. 各 CLI を認証する。既存の `ANTHROPIC_BASE_URL` / `ANTHROPIC_API_KEY` によるプロキシ認証を使っている場合は、直接のサブスクリプションログインに必要な設定を意識して切り替える。実際の .env は自動編集しない。API キーはこの構成に必須ではない。

   ```bash
   agy login --no-browser
   env -u ANTHROPIC_BASE_URL -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN claude auth login
   codex login
   ```

   ブラウザでの認証はホスト側で行う。Google AI Pro/Ultra 等で Neon が利用可能か、Claude と Codex でも指定モデル・推論レベルが利用可能か確認する。Codex のブラウザ認証が難しい場合は `codex login --device-auth` を利用できる環境で試す。API への自動フォールバックは構成しない。各サービスの利用枠・追加利用料金は契約に従う。

4. Antigravity の公式プラグイン導入手順で Superpowers をインストールする（共有プロファイルごとに初回のみ。既に共有側に存在する場合は不要）。

   ```bash
   agy plugin install https://github.com/obra/superpowers
   agy models
   agentic-neon
   ```

   `/skills` で Superpowers と `agentic-orchestration` が見えることを確認する。専用 Skill は `.agents/skills.json` を通じて `.devcontainer/antigravity-skills/` から読み込むため、Codex の通常の `.agents/skills/` や Claude の `.claude/skills/` へはコピーしない。個別に Claude/Codex で直接作業する既存の手順は継続できる。

5. あとは Neon に「Superpowers を使って機能を設計・実装して」と依頼する。設計案と計画案は Opus、独立レビューは Astra、実装管理とユーザー承認は Neon が担当する。権限ダイアログが出た場合、内容を確認して該当 helper の実行だけを許可する。ネストした CLI が Antigravity の sandbox 内からネットワークや認証情報にアクセスできない場合も、必要なコマンドだけを個別に許可し、firewall や sandbox を一律に無効化しない。

## Remote Control を使う

tmux の **中で** CLI の foreground セッションを起動しておく。tmux のデタッチならターミナル接続が切れてもCLIが生き続ける。コンテナの停止・再作成までは継続できない。

```bash
tmux new -s neon
# ここから tmux の pane 内で実行
agentic-session
agentic-neon --remote-control
```

表示された Remote Control の案内で同じGoogleアカウントから接続する。既存の対話中は `/remote-control` でも接続できる。tmuxをデタッチするときはCtrl+Bの後にD、再接続は `tmux attach -t neon`。D-Busとキーチェーンを保持するため、`agentic-session` の中でデタッチするtmuxを新規起動する順序にしない。

Claude Code 単体でも同様に tmux の中で `claude --remote-control`（既存セッション内では `/remote-control`）を実行でき、foreground の `claude remote-control` サーバーモードも利用できる。公式の claude.ai サブスクリプションログインと直接の Anthropic API 接続が必要。プロキシやAPIキーを設定している場合はRemote Control起動前に外しておく。各CLIは従来のユーザー承認・接続手順に従う。

共有認証の更新競合を防ぐロックはCLIプロセス終了まで保持する。同じプロバイダーのRemote Controlと別呼び出しを同時使用することはできない。Antigravity の常駐デーモン `agy remote-control start` と共有ローカルサーバーは対象外。リモート接続を切ってCLIを正常終了した後は、必要に応じて再開する。接続そのものは各アカウントで実動作を確認する必要がある。

参考: [Antigravity Remote Control](https://antigravity.google/docs/remote-control/?tab=cli)・[Claude Code Remote Control](https://code.claude.com/docs/en/remote-control)

## 推論強度の変更

`.devcontainer/.env` の次の値で既定を変更し、コンテナを再作成すると反映される。

```dotenv
AGENTIC_GEMINI_EFFORT=high
AGENTIC_DESIGN_EFFORT=medium
AGENTIC_REVIEW_EFFORT=max
```

各呼び出しの `--effort` が設定より優先する。Neon は起動後も `/effort` で変更できる。通常の `agy` / `claude` / `codex` を直接起動する場合はそれぞれのCLIの設定に従う。

```bash
agentic-neon --effort xhigh
agentic-role design --effort high < /tmp/design-prompt.md
agentic-role review --effort medium --candidate "$CANDIDATE_ID" < /tmp/review-prompt.md
```

モデルは担当ごとに維持する。各モデルが対応していない推論レベルを選んだ場合はCLIのエラーをそのまま扱い、別レベルに黙ってフォールバックしない。

## CLI helper

`agentic-role design` と `agentic-role review --candidate <ID>` は、依頼プロンプトを標準入力で受け取り、結果の JSON を標準出力に返す。両者ともモデルと指定された推論レベルを明示し、結果JSONに `requested_effort` を記録する。既存の API/proxy 環境変数を子プロセスから除外し、Claude はサブスクリプション認証を確認、Codex は ChatGPT ログインと read-only sandbox を指定する。利用者のグローバル設定・管理ポリシーや契約上の課金設定は別途確認が必要。これは信頼できるローカルリポジトリを対象にした分担であり、同一 OS ユーザーの CLI 間の完全なセキュリティ隔離ではない。

- review の 0 は完全な APPROVE、3 は NEEDS_FIXES、それ以外は BLOCKED/実行失敗。候補 ID や指摘と判定が矛盾すると失敗。
- `--resume <SESSION_ID>` で同じセッションを再開する。ID を控え、別セッションを誤って再開しない。
- 実際の候補・取得元・ハッシュ・テストの同一性確認とユーザー承認は Neon が行う。helper の成功だけでは Superpowers 自体の工程完了ではない。
- ログイン情報、API キー、.env、個人情報をレビュー記録や PR に入れない。

## 検証

```bash
~/.local/share/agentic-profile-venv/bin/python -m unittest discover -s tests -v
```

模擬 CLI によりモデル指定・読取専用・明示 resume・認証拒否・異常終了・矛盾したレビューの拒否を検査する。さらに2つの仮想リポジトリで共有プロファイルの同期・競合・信頼設定と会話の分離も検査する。Docker ビルド後は実際のアカウントで `agy login --status`・`agy models`、通常の Claude/Codex ログイン状態、専用 Skill の発見、短い設計とレビューの試行を確認する。模擬試験は実際のプロバイダー認証や実モデルの応答を保証しない。

## 参考

- [Antigravity CLI インストール・認証](https://antigravity.google/docs/install/)
- [Antigravity カスタマイズ探索](https://antigravity.google/docs/customization-discovery/)
- [Superpowers 公式リポジトリ](https://github.com/obra/superpowers)
- [Claude Code CLI](https://code.claude.com/docs/en/cli-reference)
- [Codex のモデル利用条件](https://help.openai.com/en/articles/20001354-choosing-a-model-in-chatgpt)

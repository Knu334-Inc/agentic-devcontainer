# 3 モデル構成（Antigravity + Superpowers）

既存の Claude Code と Codex CLI に Antigravity CLI を追加する。3 つとも自分のアカウントでログインして使う。Superpowers 本体はフォークせず、Antigravity の `GEMINI.md` と専用 Skill で分担を指定する。

| 役割 | モデル | CLI |
| --- | --- | --- |
| オーケストレーター・実装管理 | 既定 Gemini 4 Neon / high | agy |
| 設計・実装計画 | 既定 Claude Opus 5.6 / medium | claude |
| 独立レビュー | 既定 GPT-6.3 Astra / max | codex |

## 初回セットアップ

1. 最初にホストで [外部共有ボリュームとリポジトリ用領域](shared-agent-profile.md) を用意し、DevContainer を再ビルドする。認証・グローバル設定・会話は1ボリューム内の共通ネイティブCLIホームに保存し、作業フォルダごとのCLI会話分類を使う。
2. Linux の Secret Service を利用するため、Antigravity の起動コマンドを `agentic-session COMMAND [ARG...]` に渡す。パスワードはログインキーチェーンの新規作成・解除に使うローカルのパスワード。Google のパスワードではない。空のパスワードやファイルへの平文保存は使わない。

   引数なしでは使い方を表示して終了する（`--help` でも確認可能）。新しい対話シェルは起動しない。コマンドごとに専用の D-Bus を起動し、Secret Service の login/default collection が実際に解除済みであることを確認してから指定コマンドを実行する。指定コマンドの終了とともに D-Bus セッション・排他ロックも終了し、元のシェルに戻る。コンテナを再作成してもボリュームは残るが、新しいセッションではキーチェーンの解除が必要。接続や解除に失敗したら先へ進まず、[公式トラブルシューティング](https://antigravity.google/docs/cli/troubleshooting/)を確認する。

3. 各 CLI を認証する。Claude/Codex のファイル認証は D-Bus セッションを必要としない。既存の `ANTHROPIC_BASE_URL` / `ANTHROPIC_API_KEY` によるプロキシ認証を使っている場合は、直接のサブスクリプションログインに必要な設定を意識して切り替える。実際の .env は自動編集しない。API キーはこの構成に必須ではない。

   ```bash
   agentic-session agy login --no-browser
   env -u ANTHROPIC_BASE_URL -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN claude auth login
   codex login
   ```

   ブラウザでの認証はホスト側で行う。Google AI Pro/Ultra 等で設定したモデルが利用可能か、Claude と Codex でも指定モデル・推論レベルが利用可能か確認する。Codex のブラウザ認証が難しい場合は `codex login --device-auth` を利用できる環境で試す。API への自動フォールバックは構成しない。各サービスの利用枠・追加利用料金は契約に従う。

4. Antigravity の公式プラグイン導入手順で Superpowers をインストールする（共有プロファイルごとに初回のみ。既に共有側に存在する場合は不要）。

   ```bash
   agentic-session agy plugin install https://github.com/obra/superpowers
   agentic-session agy models
   agentic-session agentic-orchestrator
   ```

   `/skills` で Superpowers と `agentic-orchestration` が見えることを確認する。専用 Skill は `.agents/skills.json` を通じて `.devcontainer/antigravity-skills/` から読み込むため、Codex の通常の `.agents/skills/` や Claude の `.claude/skills/` へはコピーしない。個別に Claude/Codex で直接作業する既存の手順は継続できる。

5. あとはオーケストレーターに「Superpowers を使って機能を設計・実装して」と依頼する。設計案と計画案は Claude Code、独立レビューは Codex、実装管理とユーザー承認は Antigravity が担当する。権限ダイアログが出た場合、内容を確認して該当 helper の実行だけを許可する。ネストした CLI が Antigravity の sandbox 内からネットワークや認証情報にアクセスできない場合も、必要なコマンドだけを個別に許可し、firewall や sandbox を一律に無効化しない。

## Remote Control を使う

tmux の **中で** CLI の foreground セッションを起動しておく。tmux のデタッチならターミナル接続が切れてもCLIが生き続ける。コンテナの停止・再作成までは継続できない。

```bash
tmux new -s neon
# ここから tmux の pane 内で実行
agentic-session agentic-orchestrator --remote-control
```

コンテナのZshでは、同じコマンドを短縮したalias `agentic-rc` も利用できる。

表示された Remote Control の案内で同じGoogleアカウントから接続する。既存の対話中は `/remote-control` でも接続できる。tmuxをデタッチするときはCtrl+Bの後にD、再接続は `tmux attach -t neon`。D-Busとキーチェーンを保持するため、`agentic-session` の中でデタッチするtmuxを新規起動する順序にしない。

Claude Code 単体でも同様に tmux の中で `claude --remote-control`（既存セッション内では `/remote-control`）を実行でき、foreground の `claude remote-control` サーバーモードも利用できる。公式の claude.ai サブスクリプションログインと直接の Anthropic API 接続が必要。プロキシやAPIキーを設定している場合はRemote Control起動前に外しておく。各CLIは従来のユーザー承認・接続手順に従う。

共通CLIホームへ直接保存し、長時間の独自プロバイダーロックは取得しない。Claude/Codex のRemote Controlと別の役割呼び出しは独自ロックでブロックされない。Codex は別のtmux内で `codex remote-control --no-daemon` を実行して foreground の Remote Control サーバーを開始できる。常駐デーモン操作は対象外。Antigravityのキーリングセッションは共通ボリュームにつき1つずつ。ネイティブCLIの同時利用・実際の遠隔接続は実アカウントで確認が必要。通常CLI同士は共有ロックを使い並行できるが、既存設定を失わないよう初期化は稼働中のCLIがある場合に延期する。CLIが稼働中のアカウント切り替えやログアウトは避ける。役割前後の認証ID比較は変更検出であり、同時ログイン切替との完全な原子性を保証する仕組みではない。IDが確認できない場合はBLOCKED。

参考: [Antigravity Remote Control](https://antigravity.google/docs/remote-control/?tab=cli)・[Claude Code Remote Control](https://code.claude.com/docs/en/remote-control)

## モデルと推論強度の変更

`.devcontainer/.env` の次の値で既定を変更し、コンテナを再作成すると反映される。

```dotenv
AGENTIC_GEMINI_MODEL=gemini-4-neon
AGENTIC_DESIGN_MODEL=claude-opus-5-6
AGENTIC_REVIEW_MODEL=gpt-6.3-astra

AGENTIC_GEMINI_EFFORT=high
AGENTIC_DESIGN_EFFORT=medium
AGENTIC_REVIEW_EFFORT=max
```

各呼び出しの `--model`・`--effort` が設定より優先する。新しいモデルが登場したら、そのCLIの正式なモデルIDに変更するだけでスクリプトの編集は不要。旧コマンド `agentic-neon` も互換エイリアスとして残す。Antigravity は起動後も `/model`・`/effort` でそのセッションの変更ができる。通常の `agy` / `claude` / `codex` を直接起動する場合はそれぞれのCLIの設定に従う。

```bash
agentic-session agentic-orchestrator --effort xhigh
agentic-role design --effort high < /tmp/design-prompt.md
agentic-role review --effort medium --candidate "$CANDIDATE_ID" < /tmp/review-prompt.md
```

モデルIDを個別に変更することもできる（`NEW_MODEL_ID` は実際のIDで置き換える）:

```bash
agentic-session agentic-orchestrator --model "$NEW_MODEL_ID" --effort high
agentic-role design --model "$NEW_MODEL_ID" --effort medium < /tmp/design-prompt.md
agentic-role review --model "$NEW_MODEL_ID" --effort max --candidate "$CANDIDATE_ID" < /tmp/review-prompt.md
```

担当CLIと独立レビューの条件は維持する。モデルID・推論強度の利用可能性は各CLIと契約に従う（未発表のモデルの対応を保証しない）。サポートされない指定はCLIのエラーとして扱い、別モデル・別レベルに黙ってフォールバックしない。Claudeのファミリー名（例: sonnet[1m]）を選ぶと、対応する正規モデルIDの応答を確認する。特定バージョンを固定する場合は正式なモデルIDを指定する。再開時は前回記録したモデルIDを確認する。

## CLI helper

`agentic-role design` と `agentic-role review --candidate <ID>` は、依頼プロンプトを標準入力で受け取り、結果の JSON を標準出力に返す。両者ともモデルと指定された推論レベルを明示し、結果JSONに `requested_model` と `requested_effort` を記録する。既存の API/proxy 環境変数と Claude の推論強度を上書きする環境変数を子プロセスから除外する。推論強度は要求値であり、各契約・管理者制約による実際の上限を保証するものではない。Claude は実行前後にネイティブホームのサブスクリプション認証を確認し、専用の safe-mode と空の設定ソース・MCP設定、読取専用ツールで実行する。設計者の役割は system prompt に追加し、プロバイダーが出す主会話のモデルIDを確認できたときだけ `actual_model` を含む成功JSONを返す。モデルの利用不可による自動代替を無効にし、別モデルでの応答やモデル証跡の欠落は未完了とする。Codex はユーザー設定と既存の実行許可ルールを読み込まない起動オプションを使用し、プロジェクトを未信頼、hooks/plugins/apps/複数エージェントを無効にし、利用者設定のサンドボックスを明示する。既定の `danger-full-access` はDocker内の名前空間作成制限でbubblewrapを起動できない環境に合わせたもので、レビュアーの書込み禁止は役割指示と候補ハッシュ前後照合による運用上の制約であり、OSによるリポジトリ読取専用化ではない。ネイティブsandboxが利用できる環境では `.env` に `AGENTIC_REVIEW_SANDBOX=read-only` または個別に `agentic-role review --sandbox read-only ...` を指定する。選択モードを `requested_sandbox` に記録し、失敗時は自動で降格しない。既存のDocker firewall・権限を緩めず、信頼できるリポジトリでのみ利用する。専用レビューは実行前後に file 形式の ChatGPT ログインを非破壊確認し、API認証や file 以外の認証ストア（auto・keyring を含む）なら起動せず BLOCKED とする（既存認証をログアウトしない）。専用ヘルパーはインストール済みの直接共有ホーム用ラッパーを絶対パスで起動する。通常の直接 CLI 起動は従来の設定に従う。`agentic-orchestrator` は Gemini API キーを渡さず、Googleアカウントの経路を明示する（Cloudプロジェクト設定を検出したら停止）。管理者の設定が存在するローカル環境では専用設計/レビューヘルパーは起動せず、組織ポリシーに沿った別手順の確認が必要。契約上の課金設定・遠隔管理ポリシーは別途確認する。これは信頼できるローカルリポジトリを対象にした分担であり、同一 OS ユーザーの CLI 間の完全なセキュリティ隔離ではない。

- review の 0 は完全な APPROVE、3 は NEEDS_FIXES、それ以外は BLOCKED/実行失敗。候補 ID や指摘と判定が矛盾すると失敗。
- `--resume <SESSION_ID>` で同じセッションを再開する。ID を控え、別セッションを誤って再開しない。
- 実際の候補・取得元・ハッシュ・テストの同一性確認とユーザー承認はオーケストレーターが行う。helper の成功だけでは Superpowers 自体の工程完了ではない。
- ログイン情報、API キー、.env、個人情報をレビュー記録や PR に入れない。

## 検証

```bash
~/.local/share/agentic-profile-venv/bin/python -m unittest discover -s tests -v
```

模擬 CLI によりモデル指定・読取専用・明示 resume・認証拒否・異常終了・矛盾したレビューの拒否を検査する。さらに2つの仮想リポジトリで共有ホーム・作業パスの衝突防止・旧データの移行・ネイティブCLI呼び出しを検査する。Docker ビルド後は実際のアカウントで `agentic-session agy login --status`・`agentic-session agy models`、通常の Claude/Codex ログイン状態、専用 Skill の発見、短い設計とレビューの試行を確認する。模擬試験は実際のプロバイダー認証や実モデルの応答を保証しない。

## 参考

- [Antigravity CLI インストール・認証](https://antigravity.google/docs/install/)
- [Antigravity カスタマイズ探索](https://antigravity.google/docs/customization-discovery/)
- [Superpowers 公式リポジトリ](https://github.com/obra/superpowers)
- [Claude Code CLI](https://code.claude.com/docs/en/cli-reference)
- [Codex のモデル利用条件](https://help.openai.com/en/articles/20001354-choosing-a-model-in-chatgpt)


## SDD の実装担当を選ぶ

Gemini は設計・計画承認後、現在の Superpowers の SDD 手順（Subagent-Driven Development）に従って Task を分け、実装担当と独立レビューを管理する。既定は Codex (GPT-6.3 Astra / max)。 `AGENTIC_IMPLEMENT_PROVIDER=claude` で Claude (Opus 5.6 / medium) に変更できる。明示的に Gemini を指定した場合はネイティブ SDD の実装担当を使う。提供済みの既存設計/レビュー設定とは独立し、`AGENTIC_CODEX_IMPLEMENT_MODEL` / `AGENTIC_CODEX_IMPLEMENT_EFFORT`、`AGENTIC_CLAUDE_IMPLEMENT_MODEL` / `AGENTIC_CLAUDE_IMPLEMENT_EFFORT` でそれぞれ設定する。個別の `--provider` / `--model` / `--effort` が優先される。

```bash
agentic-role implement < /tmp/task-prompt.md
agentic-role implement --provider claude --task task-1 --base "$BASE" < /tmp/task-prompt.md
agentic-role implement --resume "$IMPLEMENT_SESSION_ID" < /tmp/task-fix.md
```

実装指示書、進捗・承認、BASE、同じ Task/provider/model/effort のセッション再開、レビュー用資料はオーケストレーターが現行 SDD の記録を参照して管理する。必要な情報が一意に特定できない場合は実装せず停止する。helper は `--task` / `--base` が省略されても現在HEADを記録して前後照合する。明示 BASE は SHA と現在HEADの一致確認用（自動fetch/pullはしない）。resume は正確なセッション UUID のみ許可し、CLI が返したセッションIDが指定された UUID と異なる場合は未完了。Codex の実装は再開時も検査した現在作業ディレクトリを明示する。途中でJSONL出力が途切れても確実な開始IDだけを復旧用に表示し、成功判定には使わない。helper は過去の台帳形式や承認そのものを独自に判定しない。設定が変わった場合も、再開時は記録済みの provider/model/effort を明示する。返す `status` は DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED（終了コード 0 / 3 / 4 / 1）。DONE も独立レビューのAPPROVEではない。

Claude の実装はツールを Read/Grep/Glob/Edit/Write/Bash に限定し、実モデル識別、購読/アカウント検査を維持する。Codex はJSON出力、明示モデル・推論強度、ChatGPT fileログインを検査（実モデルIDは出力されないため要求値のみ）。両者は専用の非対話・書込み可能な設定を使用し、CLIのネストした実装/レビュー委任を行わない。Claudeのpermission modeはbypassPermissions、Codexはdanger-full-access。これは信頼できるDevContainerでの利用を前提とし、ファイル単位のOS強制ではない。CLI設定隔離と既存のDocker・firewallは維持し、実装担当のcommit/push/merge・無関係な変更・秘密情報の読取りは禁止の役割指示を与える。HEAD/ブランチ変化は拒否し、途中変更を勝手にロールバックしない。実装後はGeminiが実証跡と候補を固定し、別セッションで独立レビューする。

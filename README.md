# agentic-devcontainer

Claude Code / Codex CLI / Antigravity CLI プロジェクト向けDevContainerテンプレート。

デフォルトで[Context7](https://context7.com/)・[Playwright CLI](https://playwright.dev/)をセットアップする。  
Claude Code・Codex CLI 両方から Context7 を利用可能。

Antigravity から Superpowers を使い、既定では Gemini 4 Neon / high で進行、Claude Opus 5.6 / medium で設計、GPT-6.3 Astra / max で独立レビューするオプション構成も利用可能。担当モデルと推論強度は .env や個別起動の引数で変えられる。初回認証と使い方は [3 モデル構成](docs/three-model-orchestration.md) を参照。

同じDockerホストの信頼できるリポジトリ間で各CLIのホームを直接共有し、固有の作業パスで純正CLIの会話を分類する（物理的な隔離ではない）。全リポジトリで固定ボリューム1個を使い、Playwright のブラウザ本体とPlaywright自身のキャッシュ管理情報も共有キャッシュに保持する。再ビルド時にCLI最新版を1回取得し、同じインストール済み実体を開発/取得用に使用する（固定版の指定も可能）。各リポジトリの初回のみ [外部ボリュームと共有ホームの準備手順](docs/shared-agent-profile.md) を実行する。

## 前提要件

- [Docker](https://www.docker.com/ja-jp/) がインストール済みであること（Engine / Compose ともに volume subpath 対応が必要）
- VS Code に [Dev Container拡張機能](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers)がインストール済みであること

## 要修正箇所

- **CLAUDE.md** — プロジェクト概要を記載する必要あり。`AGENTS.md` はこのファイルへのシンボリックリンクのため、Codex CLI も同じ内容を参照する。
- **.devcontainer/.env.sample** — .envにコピーの上、`GH_TOKEN`・`GIT_USER_EMAIL`・`GIT_USER_NAME` と一意の `AGENTIC_PROJECT_ID` を設定する必要あり（`CONTEXT7_API_KEY` はContext7を利用する場合、`ANTHROPIC_BASE_URL` / `ANTHROPIC_API_KEY` はClaudeのプロキシ/APIを明示的に利用する場合のみ設定。サブスクリプションによるCLI認証にAPIキーは不要）。
- **.devcontainer/init-firewall.sh** — 起動時は権限のない名前空間維持用コンテナに、ワンショットの firewall が `NET_ADMIN` と `NET_RAW` のみで同じネットワーク名前空間のルールを設定して終了する。適用成功後に開発コンテナを起動し、開発側から `NET_ADMIN` / `NET_RAW` を外す。IPv4の許可範囲は従来どおり、IPv6外向きは遮断（loopbackのみ）。失敗時は開発コンテナを起動しない。DockerのNAT/DNSルールには触れない。
許可ドメインを追加する場合は`# Resolve and add other allowed domains`セクションにドメイン追加する。  
デフォルトでは`Github` `Google` `Anthropic API` `VSCode関連` `NPMレジストリ` `Context7` `OpenAI API`を許可。Claude の認証・更新用ドメインも既存の Anthropic API と Google IP 範囲で許可されることを確認した（IPv4の現時点のDNS照合。将来IPが変わる場合は必要に応じて再確認）。
- **.devcontainer/devcontainer.json** — DevContainer内で使用したいVS Code拡張機能がある場合は`customizations.vscode.extensions`に拡張機能の識別子を追加する。

## 使用方法

1. Github WebUIから新規リポジトリを作成する。
2. 本リポジトリをベアクローンする。
```bash
git clone --bare https://github.com/Knu334/ClaudeCodeDevContainer.git
```
3. クローンしたディレクトリに移動する。
```bash
cd ClaudeCodeDevContainer.git
```
4. 新規リポジトリにテンプレート内容を反映する。
```bash
git push --mirror <新規リポジトリのGithubリンク>
```
5. ローカルのテンプレートリポジトリディレクトリを削除する。
```bash
cd ..
rm -rf ClaudeCodeDevContainer.git
```
6. 新規リポジトリをクローンする。
```bash
git clone <新規リポジトリのGithubリンク>
```
7. 新しいリポジトリで `.env` を設定し、ホストで `bash .devcontainer/init-agentic-storage.sh` を実行してから VS Codeで開く。既定IDはフォルダ名の小文字、必要なら引数で一意のIDを指定。成功後にstorage設定が .env に自動反映される。
8. コンテナーで現在のフォルダを開く を実行する。
9. ターミナルを開くと Claude Code・Codex CLI・Antigravity CLI が使用可能となる。各CLIの認証は利用者が行う。

## テンプレートの更新取り込み方法

1. テンプレートを導入したローカルリポジトリに移動する。
2. テンプレートリポジトリをリモートに追加する。
```bash
git remote add template https://github.com/Knu334/ClaudeCodeDevContainer.git
```
3. フェッチする。
```bash
git fetch --all
```
4. テンプレートの変更をマージする。
```
git merge template/main
```
5. 競合が発生した場合は解消する。
6. リモートリポジトリにプッシュする。
```bash
git push
```

# リポジトリ間のCLIホーム共有

固定の外部ボリューム **1個** を信頼できる自分のリポジトリで共有する。CLIが認証・設定・会話を直接更新し、独自のコピー同期は行わない。作業パスをリポジトリ別にして、純正CLIの会話一覧・再開機能を利用する。会話の物理的なアクセス隔離ではない。他のプロジェクトの会話を明示検索したり、共通ホームのデータを読んだりできるので、信頼できないプロジェクトや別ユーザーには別ボリュームが必要。

## ボリューム構成

| ボリューム内のサブパス | コンテナ内 | 用途 |
| --- | --- | --- |
| `shared/homes/claude` | `~/.claude` | Claude設定・認証・全会話 |
| `shared/homes/codex` | `~/.codex` | Codex設定・認証・全会話 |
| `shared/homes/agy` | `~/.gemini` | Antigravity設定・全会話 |
| `shared/homes/agents` | `~/.agents` | 共通カスタマイズ |
| `shared/skills` | `~/.agents/skills` | 既存共通Skillを維持 |
| `shared/locks` | `~/.agentic-profile` | キーリング・短い初期化用ロックのみ |
| `shared/keyrings` | `~/.local/share/keyrings` | 暗号化キーリング |
| `shared/playwright-browsers` | `~/.cache/agentic-playwright` | Chromium等の共通キャッシュ |
| `projects/<ID>/commandhistory` | `/commandhistory` | シェル履歴のみプロジェクト別 |

古い `shared/profile` と `projects/<ID>/{claude,codex,agy,agents}` は新コンテナにはマウントしない。削除も変更もしない。ボリューム全体は開発コンテナへマウントしない。

## 新規リポジトリの初回準備

ホストのリポジトリルートから実行する。volume subpath対応の Docker Engine / Compose が必要。

```bash
bash .devcontainer/init-agentic-storage.sh
# 保存用IDを明示する場合
# bash .devcontainer/init-agentic-storage.sh redpower
```

IDの既定は実フォルダ名の小文字。作業パスには元のフォルダ名を大文字小文字も含めて使う（例: RedPower → `/workspaces/RedPower`）。VS CodeのlocalWorkspaceFolderBasenameとComposeの作業フォルダを一致させるため、フォルダ名は英数字・ハイフン・アンダースコア（先頭英数字）に限定する。異なるリポジトリに同じ名前・IDを使わない。名前の大小文字とハイフン/アンダースコアによる衝突、同一IDの別保存パスも拒否する。フォルダを移動・改名する場合は旧会話のパスが変わるため事前にバックアップして移行を検討する。

DevContainerのホストinitializeCommandでも同じ初期化を毎回実行し、開いたフォルダ名・登録ID・環境変数を再確認する。異なる名前のシンボリックリンク経由で開く場合は拒否し、実体のフォルダを開く。Docker Composeを直接操作するときも先に同じ初期化を実行し、`--env-file .devcontainer/.env` を指定する。空のstorage環境変数のexport、`COMPOSE_ENV_FILES` / `COMPOSE_DISABLE_ENV_FILE` による環境ファイルの上書きは拒否する。

初期化成功時に `.devcontainer/.env` の保存領域5設定だけが自動更新される。未作成ならサンプルから作る。その他の設定・コメントを保持し、曖昧/重複した値・シンボリックリンク・同時編集・既存IDや所有者との衝突は拒否する。新しい領域だけを追加し、毎回所有者と0700のディレクトリ権限を検証する。

```dotenv
AGENTIC_STORAGE_VOLUME=agentic-devcontainer-state
AGENTIC_PROJECT_ID=redpower
AGENTIC_STORAGE_UID=1000
AGENTIC_STORAGE_GID=1000
AGENTIC_WORKSPACE_BASENAME=RedPower
```

同じボリュームを使う場合は同じ UID/GID を使う。別プロジェクトで名前付きボリュームは増えない。ボリュームは外部ボリュームであり、意図しない削除・pruneを避ける。保存領域準備のロックが残った場合は実行中の初期化がないことを確認した上で該当ロックディレクトリだけを削除する。

## 旧コピー同期方式からの移行

1. すべての関連CLIとDevContainerを正常終了し、同じボリュームを使うコンテナを停止する。旧版と新版を同時に使わない（異なるキーリングロックを使うため、混在起動の安全性は保証しない）。必要ならボリュームをバックアップする。
2. 更新済みテンプレートを取り込んだリポジトリルートから次を一度実行する。

```bash
bash .devcontainer/init-agentic-storage.sh --migrate
```

旧共有プロファイルまたは旧プロジェクト専用ホームがあると通常の初期化は停止して上のコマンドを案内する。移行コマンドは使用中のコンテナがあれば拒否し、旧共有領域のportable allowlistだけ（認証、グローバル設定、Skill等）を新しい空の共有ホームへ一度だけコピーする。旧プロジェクトに残った認証・SQLite・会話・信頼情報は混ぜない。例外としてClaudeの移行では旧共有のOAuth資格情報に含まれるaccountUuidとorganizationUuidを、移行元プロジェクトの `.claude.json` 内の `oauthAccount` と照合する。両方一致しメール情報も存在する場合だけ、本人識別に必要な項目（accountUuid、organizationUuid、emailAddress、取得済みならorganizationName）を新しい `.claude.json` に作成する。旧プロジェクトの信頼・MCP・履歴などは取り込まない。不一致・欠落・不正JSON・シンボリックリンク等の場合は旧資格情報を保持したまま、新ホームへのClaude資格情報コピーを取り消し、初回の `claude auth login` を案内する。通常の初期化はBusyBoxのまま、明示的移行時だけ開発イメージと同じNodeベースをJSON処理に使用する。既に共有ホームがあれば再コピーしない。移行するallowlist内のシンボリックリンク・特殊ファイルは停止する。エラー時は旧データをそのまま残す。既存のキーリング・共通Skill・ブラウザキャッシュは引き続き使用する。

3. 再ビルドして、実際の作業パスと認証状態を確認する。認証情報が旧共有領域に正常同期されていなかった場合は、新共有ホームでログインを行う。 すでに直接共有方式に移行済みでClaudeのログイン状態が有効でもemail/userId/accountIdが未取得の場合は `claude auth login` で本人情報を再生成する。新しいホームは上書きしない。Antigravityも認証が引き継がれなければ `agentic-session agy login --no-browser` でキーリングを解除してログインする。旧版の `agentic-profile sync` / `resolve` は不要で、新版では実行しない。
4. 他のリポジトリでは通常の初期化を実行して同じ共有ホームを利用する。

### 旧会話の扱い

従来、どのリポジトリも `/workspace` だったため、旧会話DBを単純に合成すると別リポジトリの会話や信頼を誤って結び付ける。旧プロジェクト専用ホームをそのまま保持し、今回の移行では会話を自動合成・内部DB書換えしない。過去の会話を開く必要がある場合は、新構成の全CLI・コンテナを止め、保存している旧版設定（PR #21 の直接共有化直前の `bb992ed`）で対象プロジェクトを一時的に起動する。認証は新共有ホームで更新された可能性があるため、必要なら旧環境で再ログインする。旧版を使ったあと新旧の認証が独立して更新された状態で相互コピーしない。旧ホームはバックアップとして残し、必要な情報をユーザーが明示的に新会話へ引き継ぐ。旧セッションを新パスで直接再開できる保証はしない。

さらに以前の個別Dockerボリュームも削除しない。必要な旧履歴は元の設定で開くか、安全にバックアップして扱う。複数の認証・会話DBを自動で合成しない。

## 普段の使い方・同時利用

各CLIは共通ホームに直接保存するため、起動時/終了時のコピー同期やプロバイダーごとの長時間ロックはない。認証・設定・会話の更新はCLIのネイティブ実装に任せる。会話は通常の作業パスで選択する（Claude/Codexの resume、Antigravity の `agy -c`（現在workspaceの最新会話））。Antigravityの一覧を作業パス別に表示するには `/config` → Conversation Picker Grouping → grouped を選ぶ（既定のflat一覧では全件が見える）。Antigravityの明示的プロジェクト、Codexの全セッション表示などは純正機能を利用できる。別プロジェクトの会話も明示表示できるので注意する。

同じリポジトリ内でAntigravityのオーケストレーターとClaude/Codexのforeground Remote Control、および別のdesign/review起動を独自ロックで拒否しない。別コンテナのネイティブファイル/DB同時更新、アカウント・Remote Controlの実通信は実環境で確認する。ログイン/ログアウト・グローバル設定変更は稼働中の他CLIに影響し得るので、役割処理中は変更しない。CLIのデタッチ型サーバーは共有ランタイムの衝突を避けるため引き続き対象外。tmuxの端末デタッチは可能。

GNOME Keyring は別個のD-Busデーモンによる同じ暗号化ファイルへの同時書き込みを避けるため、共有ボリュームにつき一つの `agentic-session COMMAND [ARG...]` を維持する。例えば `agentic-session agentic-orchestrator --remote-control` と起動する。コマンドの実行中だけ専用D-Busと排他ロックを保持し、コマンド終了後は元のシェルに戻る。引数なしの対話シェル起動は行わない。別リポジトリでAntigravityを起動する際は先に稼働中のコマンドを終了する。Claude/Codexのfile認証と役割呼び出しはこのプロバイダーロックに依存しない。

不足Skill・Context7・statusline・Antigravityテーマの初期化だけを排他にする。通常CLIは同じ共有ロックを取得しながら並行利用できる。CLIが稼働中なら初期化を延期するので設定の読取り・書換えが重ならない。既存の設定を上書きしない。初期化を保留した場合は他CLIの設定変更を終えてから `init-agentic-profile.sh` を再実行する。

Antigravity CLI 1.6.1以降向けの `Terminal readable` は、ターミナルの配色を使ったまま補助文字（dimFg/mutedFg）を明るくするテーマ。共有ホームの `~/.gemini/antigravity-cli/themes/terminal-readable.json` に未作成時のみ用意し、`settings.json` の `colorScheme` が未指定でテーマが標準の内容なら初期値にする。既に選択しているテーマや同名ファイルの内容は変更しない。異常な設定やシンボリックリンクなど、安全に初期設定できない場合はテーマだけ警告してスキップし、他の初期化は続ける。切替はCLI内の `/theme` から行える。[公式のテーマ設定](https://antigravity.google/docs/themes/?tab=cli)。

### Playwright のブラウザキャッシュ

ブラウザのバージョン別実行ファイルとPlaywright自身のキャッシュ管理情報を固定ボリュームの `shared/playwright-browsers/linux-<arch>/` に共有する。旧PR構成で既に準備済みのプロジェクトは、新しい設定で再ビルドする前にホストで同じIDの `init-agentic-storage.sh` を再実行して新しい領域を作る。

開発コンテナの外で、Composeの一時サービス `playwright-cache-init` が同じCLI版の `playwright-cli install-browser chromium` を実行する。取得用の小さなイメージだけビルドキャッシュを無効にし、再ビルド時に npm の latest を取得する。開発用イメージは Compose の `additional_contexts` で取得用イメージからインストール済みCLIと依存をコピーするので、npmのlatestを二重解決しない。既定は `PLAYWRIGHT_CLI_VERSION=latest`（固定版にしたい場合は `.env` で0.1.27等を指定）。既に0.1.27を明示設定していた場合はlatestへ変更する。通常の起動・再接続だけでは更新せず、VS CodeのRebuild Containerまたは全サービスの `docker compose -f .devcontainer/docker-compose.yml build` で更新する。個別に取得サービスだけを再ビルドせず、両者を一緒に更新する。Composeのservice build context対応が必要。既存ブラウザは再取得せず、新しい改訂版が必要な場合だけ取得する。アーキテクチャごとにインストールを直列化し、`PLAYWRIGHT_SKIP_BROWSER_GC=1` で別プロジェクトが使う旧版を保持する。不要版の手動削除は利用中のコンテナがないことを確認した後に行う。

取得専用コンテナは別ネットワーク、読み取り専用ルート、全capability削除で起動し、共通ブラウザキャッシュ以外のボリューム・リポジトリ・認証はマウントしない。ダウンロード中は開発コンテナがまだ起動しておらず、開発側のfirewallにCDN許可を追加したり設定を遅らせたりしない。取得に失敗した場合もComposeの任意依存設定により警告付きで開発コンテナを起動できる。ログは `docker compose -f .devcontainer/docker-compose.yml logs playwright-cache-init` で確認し、必要に応じて同じサービスを再実行する。

Playwright のregistry管理用 `.links` やDashboard/Inspector UIの設定（`.settings`）も同じキャッシュに保存され得る。通常の閲覧ページのログイン Cookie、永続ブラウザプロファイル、ページ履歴、テスト結果は共有キャッシュの対象外。従来どおり動作に必要なOSライブラリは開発用 Docker イメージに入れる（取得用イメージと同じCLIに依存するPlaywright版で install-deps）。初期化は未設定時のみ `~/.playwright/cli.config.json` に bundled Chromium を既定として設定する。既存のユーザー設定は上書きしない。

## 検証

```bash
~/.local/share/agentic-profile-venv/bin/python -m unittest discover -s tests -v
```

コンテナ外では Python と `tomlkit==0.13.3` を一時環境に用意する。2リポジトリのCompose設定・実起動、異なる作業パス、認証の再利用、各CLIの通常の履歴分類・信頼、同じCLIのforeground Remote Control中の役割呼び出し、トークン更新、ログアウトの影響を実アカウントで確認する。模擬テストは実アカウントやネイティブCLIの競合の安全性を保証しない。

参考：[Docker Compose volumes](https://docs.docker.com/reference/compose-file/volumes/)・[Claude Code settings](https://code.claude.com/docs/en/settings)・[Codex config](https://developers.openai.com/ja-JP/docs/config-file/config-reference)・[Antigravity CLI 会話](https://antigravity.google/docs/cli/conversations/)。

### ファイアウォールの起動と権限分離

`network-owner` はネットワーク名前空間維持だけを担当する非root・全capabilityなしの軽量コンテナ。認証・ソース・ボリュームを渡さない。ワンショットの `firewall` は同じ名前空間に入り、root + `NET_ADMIN` / `NET_RAW` のみでルールを適用して終了する。iptables の ipset 照会は raw socket を開くため、NET_RAW はこのワンショットに限り必要。IPv4の既存許可リストを維持し、IPv6は外向き拒否・loopbackのみ。Docker用NAT/mangleルールには触れない。初期設定のメタデータ取得に限定した一時HTTPS許可は適用完了前に取り除く。

開発コンテナは `firewall` が終了コード0で完了したときだけ起動する（Playwright取得の失敗許容とは別）。開発側には `NET_ADMIN` / `NET_RAW` を付与せず、以前のfirewall sudo設定も廃止。起動時とVS CodeのpostStartの両方で、ループバックの正常送信と専用アドレス（127.254.254.253）へのDROP、capabilityの不在を確認する。未適用・異常終了・別名前空間ならGitやAI初期化を進めない。プローブは共有ファイルでなくカーネルを確認するが、完全な外部ネットワーク隔離を証明するものではない。

通常の更新はVS CodeのRebuild Containerで行えるが、全サービスの再作成を保証するものではない。名前空間の復旧・設定変更や確実な全再作成が必要な場合は、対象プロジェクトのComposeで明示的に `up -d --build --force-recreate` を実行する。`network-owner` 単独の再作成や停止は避ける。正常時は network-owner と devcontainer が常駐し、firewall は Exited (0)。エラー時は `docker compose -f .devcontainer/docker-compose.yml logs firewall` を確認。ホスト側Docker管理者は名前空間の設定を変更でき、イメージビルド中の通信やDNS/許可済み公開先が中継する通信は、この実行時ポリシーの対象外。

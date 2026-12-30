# リポジトリ間の認証・設定の共有

同じ Docker ホスト上で、agentic-devcontainer をテンプレートに作った別リポジトリから、同じ認証・グローバル設定を使えるようにする。履歴・会話・ワークスペースの信頼情報は共有しない。

## ボリュームの構成

Docker ホストごと（信頼境界ごと）に固定名の外部ボリューム **1個** だけを用意する。以下の各サブディレクトリを Compose の `volume.subpath` で個別にマウントする。ボリュームのルートや他リポジトリの領域は通常の DevContainer にはマウントしない。

| 実体 | マウント先 | 範囲 |
| --- | --- | --- |
| `shared/profile` | `~/.agentic-profile` | 同期対象の認証・設定 |
| `shared/keyrings` | `~/.local/share/keyrings` | 暗号化キーチェーン |
| `shared/skills` | `~/.agents/skills` | 共通 Skills |
| `shared/playwright-browsers` | `~/.cache/agentic-playwright` | Chromium等のバージョン別のブラウザ本体（CPUアーキテクチャ別） |
| `projects/<ID>/claude` | `~/.claude` | リポジトリ固有 |
| `projects/<ID>/codex` | `~/.codex` | リポジトリ固有 |
| `projects/<ID>/agy` | `~/.gemini` | リポジトリ固有 |
| `projects/<ID>/agents` | `~/.agents` | 共通 Skills 以外は固有 |
| `projects/<ID>/commandhistory` | `/commandhistory` | シェル履歴は固有 |

### 新規リポジトリの初回準備

Docker Engine と Compose は volume subpath をサポートする版が必要（Compose v5.8.1 の設定解釈を検証済み。[Compose 仕様](https://docs.docker.com/reference/compose-file/services/#volumes)）。開くリポジトリのルートで次を実行する。引数なしならリポジトリのフォルダ名を小文字にしたIDを使う（例: RedPower → redpower）。既存の .env に有効なIDがあれば保存済み履歴を保持するため優先する。フォルダ名がIDに使えないか、異なるリポジトリで小文字化した名前が同じ場合は、引数で別の一意なIDを指定する。

```bash
bash .devcontainer/init-agentic-storage.sh
# IDを明示する場合
# bash .devcontainer/init-agentic-storage.sh redpower
```

このコマンドは共通ボリュームを作成し、対象リポジトリのサブディレクトリと必要な共通領域を準備する。同じコマンドを再実行してもデータは上書きしない。作成時の UID/GID は node の標準値 1000:1000。Linux で DevContainer の node UID/GID を変更する場合は `AGENTIC_STORAGE_UID` と `AGENTIC_STORAGE_GID` を実際の値に合わせる。同じ共有ボリュームでは同じ UID/GID を使う。ホスト初期準備の環境変数に加え、`.env` の `AGENTIC_STORAGE_UID` / `AGENTIC_STORAGE_GID` も同じ値にする（ブラウザ取得用コンテナの実行ユーザーにも使用）。既存領域の所有者やモードが異なる場合は自動変更せず失敗する。

初期化成功後に、storageの設定を `.devcontainer/.env` へ自動反映する。ファイルが無い場合は .env.sample をもとに作成し、既存の認証・コメント・その他の設定は維持する。UID/GIDも実際に準備した値を記録する。既存の非空のID・ボリューム・UID/GIDと引数や環境変数が衝突したら、別の保存領域へ切り替えないよう失敗する。初期化済みでもディレクトリと所有者・モードは毎回検査し、不足分だけ作る。重複・非リテラルなstorage設定、同一行の複数代入など曖昧な構文、シンボリックリンクの.envは拒否し、既存ファイルの同時編集を検出した場合も上書きしない。

```dotenv
AGENTIC_STORAGE_VOLUME=agentic-devcontainer-state
AGENTIC_PROJECT_ID=redpower
AGENTIC_STORAGE_UID=1000
AGENTIC_STORAGE_GID=1000
```

`.env.agentic-storage.lock` が残った場合は初期化が実行中でないことを確認してからロックディレクトリだけを削除し、再実行する。途中の一時領域はGitから除外される。

別のリポジトリでは異なるID（小文字英数字、ハイフン、アンダースコア）を指定する。クローン先や Compose プロジェクト名が変わっても、同じ履歴を使うならIDを変えない。新しいリポジトリに以前のIDを流用しない。異なるIDを使えば、同じDockerホストで新規に作られる名前付きボリュームは増えない。

外部ボリュームなので `docker compose down -v` では削除されない。信頼できないリポジトリや別ユーザー/アカウントは別のボリューム名を使う。同一ボリュームはバックアップ・復元・削除の単位でもあるため、ボリューム自身の削除や prune は行わない。秘密情報を Git に登録しない。

## 共有対象の実体

実際の allowlist は [agentic-profile.py](../.devcontainer/agentic-profile.py) にある。新しい・不明なファイルを自動で共有しない。

- **Claude Code:** `~/.claude/.credentials.json`、`settings.json`、ユーザー全体の CLAUDE.md、Skills/agents/commands/rules。会話、チェックポイント、プロジェクト別メモリ、履歴、アカウントとプロジェクト情報が混在する `~/.claude.json`、プロジェクトスコープを含むプラグイン登録状態はローカルに残す。
- **Codex:** `~/.codex/auth.json`、`config.toml` のグローバル部分、ユーザーの AGENTS.md、Skills/prompts/rules。 `projects`（信頼設定）、`hooks.state`（hook のプロジェクト信頼記録）、`sqlite_home`、`log_dir`、`history` の設定はローカルの値を維持。セッション/アーカイブ、SQLite DB、索引、ログを共有しない。
- **Antigravity:** キーチェーン認証と `~/.gemini/antigravity-cli/settings.json` のグローバル部分、`~/.gemini/config/` 内の指定したグローバルカスタマイズ（Superpowers プラグインを含む）を共有する。 `trustedWorkspaces`、プロジェクト一覧、会話DB、brain、最後に開いた会話のキャッシュ、ログはローカル。キーチェーンに接続できない場合の認証ファイルへのフォールバックは共有対象外。

特に各コンテナ内の作業パスは `/workspace` で共通なので、**そのパスへの信頼設定は共有しない**。ユーザーが明示的に設定したグローバル権限・Skills・プラグインは共通になる。信用できる自分のリポジトリだけで利用すること。

## 普段の使い方

1. 最初のリポジトリで DevContainer を再ビルドし、[3モデル構成](three-model-orchestration.md) の手順で認証と Superpowers インストールを行う。既存の認証ファイルは共有側が未初期化であればそのまま取り込む。
2. CLI はこれまで通り `claude`・`codex`・`agy` を実行する。PATH の先頭にある薄い wrapper が、実 CLI の起動前に共有プロファイルを同期し、正常終了後に更新を反映する。CLI の保存方式を変えず、認証ファイルの atomic rename にも対応する。Superpowers の設計/レビュー用 helper も同じ wrapper 経由で動く。
3. 別のリポジトリで同じ外部ボリューム名を使い、異なるプロジェクトIDを準備して起動する。各CLIの会話はローカルに新規保存され、共有のログイン/グローバル設定を取得する。Antigravity は `agentic-session` でキーチェーンを解除する（アカウントの再ログインとは別）。
4. グローバル設定をCLI外で変更した場合は `agentic-profile sync claude`、`agentic-profile sync codex`、または `agentic-profile sync agy` で明示的に同期できる。正常終了した logout による共有認証ファイルの削除も次回同期で各リポジトリに反映する。共有側は過去に初期化した項目を記録するため、未移行のリポジトリに古い認証が残っていても、ログアウト済みの共有側へ自動復活させない。旧構成で作成したreceiptにより競合が出た場合も、明示選択が必要。

### 同時実行の制限

トークンの更新競合を防ぐため、同じプロバイダーの foreground CLI は共有プロファイルにつき1つずつ。Antigravity・Claude Code・Codex のように別CLIは同時利用できる。共有キーチェーンは `agentic-session` 1つずつ（別のリポジトリへ移るときは以前のシェルを終了）。認証の再発行を避けるため、デタッチ型サーバー・バックグラウンドCLIや実バイナリの直接起動を共有モードで併用しない。Antigravity は会話開始時に standalone、Codex は no-daemon を使う。CLIの明示的な常駐デーモン起動や対話内のバックグラウンド化（例: Claude の /bg、/detach）は共有モードの対象外。tmuxによる端末のデタッチは引き続き利用できる。Claude/Antigravity の foreground Remote Control は tmux 内で利用可能。親プロセスが生きている間に同じCLIを別途起動することはできないため、例えば Claude の Remote Control が動いている間は オーケストレーターから別の Claude 設計呼び出しができない。詳しくは [起動手順](three-model-orchestration.md#remote-control-を使う) を参照。

### Playwright のブラウザキャッシュ

ブラウザのバージョン別実行ファイルとPlaywright自身のキャッシュ管理情報を固定ボリュームの `shared/playwright-browsers/linux-<arch>/` に共有する。旧PR構成で既に準備済みのプロジェクトは、新しい設定で再ビルドする前にホストで同じIDの `init-agentic-storage.sh` を再実行して新しい領域を作る。

開発コンテナの外で、Composeの一時サービス `playwright-cache-init` が同じCLI版の `playwright-cli install-browser chromium` を実行する。取得用の小さなイメージだけビルドキャッシュを無効にし、再ビルド時に npm の latest を取得する。開発用イメージは Compose の `additional_contexts` で取得用イメージからインストール済みCLIと依存をコピーするので、npmのlatestを二重解決しない。既定は `PLAYWRIGHT_CLI_VERSION=latest`（固定版にしたい場合は `.env` で0.1.27等を指定）。既に0.1.27を明示設定していた場合はlatestへ変更する。通常の起動・再接続だけでは更新せず、VS CodeのRebuild Containerまたは全サービスの `docker compose -f .devcontainer/docker-compose.yml build` で更新する。個別に取得サービスだけを再ビルドせず、両者を一緒に更新する。Composeのservice build context対応が必要。既存ブラウザは再取得せず、新しい改訂版が必要な場合だけ取得する。アーキテクチャごとにインストールを直列化し、`PLAYWRIGHT_SKIP_BROWSER_GC=1` で別プロジェクトが使う旧版を保持する。不要版の手動削除は利用中のコンテナがないことを確認した後に行う。

取得専用コンテナは別ネットワーク、読み取り専用ルート、全capability削除で起動し、共通ブラウザキャッシュ以外のボリューム・リポジトリ・認証はマウントしない。ダウンロード中は開発コンテナがまだ起動しておらず、開発側のfirewallにCDN許可を追加したり設定を遅らせたりしない。取得に失敗した場合もComposeの任意依存設定により警告付きで開発コンテナを起動できる。ログは `docker compose -f .devcontainer/docker-compose.yml logs playwright-cache-init` で確認し、必要に応じて同じサービスを再実行する。

Playwright のregistry管理用 `.links` やDashboard/Inspector UIの設定（`.settings`）も同じキャッシュに保存され得る。通常の閲覧ページのログイン Cookie、永続ブラウザプロファイル、ページ履歴、テスト結果は共有キャッシュの対象外。従来どおり動作に必要なOSライブラリは開発用 Docker イメージに入れる（取得用イメージと同じCLIに依存するPlaywright版で install-deps）。初期化は未設定時のみ `~/.playwright/cli.config.json` に bundled Chromium を既定として設定する。既存のユーザー設定は上書きしない。

### 既存データの移行・競合

旧ボリュームは自動削除されない。次の移行手順を先に実施する。初回同期で共有側とローカル側に異なる認証や設定が既にある場合、どちらも上書きせず停止する。 Antigravity が初回に作る0バイトのローカルMCP設定（以前に有効な設定の記録がない場合のみ）は未設定扱いとし共有しない。共有側の不正JSONや、以前に有効だったローカル設定の空ファイル化、その他の不正JSONは拒否する。両方を確認してから該当CLIについて片方を明示する。

```bash
# このリポジトリの既存設定を共通設定にする場合（競合項目のみ）
agentic-profile resolve claude --prefer local
# 共通設定をこのリポジトリへ適用する場合（競合項目のみ）
agentic-profile resolve claude --prefer shared
```

競合時に選ばなかった版は、そのリポジトリのローカル CLI ホーム下の `.agentic-profile-conflicts/` に退避される。認証情報も含み得るため、公開・Git 登録しない。異常終了中に認証ファイルが変わった場合も勝手に共有しない。必要なら正しいアカウントで再認証してから明示解決する。

### 旧ボリュームから移す

既存の全 DevContainer と CLI を停止し、旧ボリュームをバックアップしてから、新しい構成で初回起動する **前** に実行する。未移行の旧ボリュームを削除しない。

| 旧ボリューム（実名は `docker volume ls` で確認） | 新しいサブディレクトリ |
| --- | --- |
| `<compose>_claude-code-config` | `projects/<ID>/claude` |
| `<compose>_codex-config` | `projects/<ID>/codex` |
| `<compose>_antigravity-config` | `projects/<ID>/agy` |
| `<compose>_codex-agents` | `projects/<ID>/agents` |
| `<compose>_claude-code-bashhistory` | `projects/<ID>/commandhistory` |
| `agentic-devcontainer-profile`（旧PR構成で使用した場合） | `shared/profile` |
| `agentic-devcontainer-keyrings` | `shared/keyrings` |
| `agentic-devcontainer-skills` | `shared/skills` |

1. 上の初回準備コマンドで移行先を作る。
2. 下の例をペアごとに実行する。旧ボリュームは読み取り専用、新しい領域が空でない場合はコピーせず停止する。旧データが存在する場合だけコピーする。コピー先のルートの所有者と0700権限は維持する。コピーが途中で失敗した場合は旧データを残したまま、新領域の部分コピーを確認する。

```bash
OLD=redpower_claude-code-config
NEW=agentic-devcontainer-state
DEST=projects/redpower/claude
docker volume inspect "$OLD" "$NEW" >/dev/null && \
docker run --rm --network none \
  --mount "type=volume,src=$OLD,dst=/old,readonly,volume-nocopy" \
  --mount "type=volume,src=$NEW,dst=/new,volume-subpath=$DEST,volume-nocopy" \
  busybox:1.37 sh -ec '
    [ -z "$(ls -A /new)" ] || { echo "Destination not empty" >&2; exit 1; }
    owner=$(stat -c "%u:%g" /new)
    mode=$(stat -c "%a" /new)
    restore_root() { chown "$owner" /new && chmod "$mode" /new; }
    trap restore_root EXIT
    cp -a /old/. /new/
    restore_root
    diff -r /old /new
  '
```

3. 共有 Skills を旧プロジェクトの `codex-agents/skills` から移す必要がある場合は、別途内容を確認して必要なものだけを移す。新しい `~/.agents/skills` は共有領域で覆われる。`shared/keyrings` へは選んだ1個の旧キーチェーンのみ移す（プロジェクト専用キーチェーンの場合も同じ）。異なる旧認証・キーチェーンを自動合成しない。移行先の所有者・権限が揃わない場合は初回準備コマンドが失敗するので、内容を確認してから修正する。
4. 新構成で認証・過去の会話・設定・信頼情報を確認する。移行済みの旧ボリュームだけを、バックアップを確保した上で手動削除できる。別のリポジトリが使うものは消さない。

Playwright のグローバルSkill、Context7 と statusline 初期化は共有設定の取り込み後に、Claude/Codex/共有Skill のロックを保持して実行する。不足しているSkillだけを `--global --skills` で追加し、statusLine は未設定の場合だけ既定を設定する。共有プロファイルが競合・使用中の場合でもコンテナ自体は開き、初期化は保留される。競合を解消または他CLIを閉じてから `init-agentic-profile.sh` を再実行する。途中で初期化に失敗した場合、変更はローカルのまま残し、次回は競合の明示解決が必要な場合がある。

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

### ファイアウォールの起動と権限分離

`network-owner` はネットワーク名前空間維持だけを担当する非root・全capabilityなしの軽量コンテナ。認証・ソース・ボリュームを渡さない。ワンショットの `firewall` は同じ名前空間に入り、root + `NET_ADMIN` / `NET_RAW` のみでルールを適用して終了する。iptables の ipset 照会は raw socket を開くため、NET_RAW はこのワンショットに限り必要。IPv4の既存許可リストを維持し、IPv6は外向き拒否・loopbackのみ。Docker用NAT/mangleルールには触れない。初期設定のメタデータ取得に限定した一時HTTPS許可は適用完了前に取り除く。

開発コンテナは `firewall` が終了コード0で完了したときだけ起動する（Playwright取得の失敗許容とは別）。開発側には `NET_ADMIN` / `NET_RAW` を付与せず、以前のfirewall sudo設定も廃止。起動時とVS CodeのpostStartの両方で、ループバックの正常送信と専用アドレス（127.254.254.253）へのDROP、capabilityの不在を確認する。未適用・異常終了・別名前空間ならGitやAI初期化を進めない。プローブは共有ファイルでなくカーネルを確認するが、完全な外部ネットワーク隔離を証明するものではない。

通常の更新はVS CodeのRebuild Containerで行えるが、全サービスの再作成を保証するものではない。名前空間の復旧・設定変更や確実な全再作成が必要な場合は、対象プロジェクトのComposeで明示的に `up -d --build --force-recreate` を実行する。`network-owner` 単独の再作成や停止は避ける。正常時は network-owner と devcontainer が常駐し、firewall は Exited (0)。エラー時は `docker compose -f .devcontainer/docker-compose.yml logs firewall` を確認。ホスト側Docker管理者は名前空間の設定を変更でき、イメージビルド中の通信やDNS/許可済み公開先が中継する通信は、この実行時ポリシーの対象外。

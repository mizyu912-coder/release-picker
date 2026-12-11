# リリースピッカー

登録した企業のプレスリリースを、登録した人それぞれに Slack の DM で届ける社内ツールです。
サーバーは持たず、GitHub Actions(毎時の収集)・Supabase(保存と登録受付)・Slack(通知と登録コマンド)の無料枠で動きます。

- フェーズ1: PR TIMES の企業別RSS
- フェーズ2: @Press の全体RSS(企業名で照合)
- フェーズ3: 企業公式サイトのニュース・IRページ(RSS があればRSS、無ければリンクの増減で判定)
- Business Wire は GitHub Actions からサイトに接続できず、公開RSSも停止されているため見送り

## 使い方(利用者向け)

Slack で次のコマンドを打ちます。返信は本人にだけ見えます。

| コマンド | 内容 |
| --- | --- |
| `/release add 企業名` | 企業を登録。候補が複数あれば番号つきで表示 |
| `/release add id:12` | 候補の番号で登録 |
| `/release add <PR TIMESの企業ページURL>` | 一覧に無い企業を URL で登録 |
| `/release new 企業名` | 一覧に無い企業を企業名だけで登録(@Press などは企業名で照合) |
| `/release alias id:12 英語名など` | 別名を追加。外資の英語表記・旧社名・ブランド名など |
| `/release site id:12 <ニュース一覧のURL>` | 企業の公式サイトのニュース・IRページを監視に追加 |
| `/release unsite id:12 <URL>` | 公式サイトの監視をやめる |
| `/release remove 企業名` | 登録を解除 |
| `/release list` | 登録中の企業を表示 |

登録した時刻より後に出たリリースだけが、毎時の取得のあとに DM で届きます。
公式サイトは、登録後の最初の取得でいまの掲載内容を記録し、それ以降に増えた記事を届けます。JavaScript で一覧を表示するサイトや、自動取得を断っているサイト(robots.txt・アクセス拒否)は監視できません。`/release list` に ⚠️ で表示されます。
企業名は「株式会社」の有無・全角半角・中黒などの違いを吸収して照合します。同じリリースが複数の情報源に出た場合は1通だけ届きます。

## しくみ

```
PR TIMES RSS ──毎時──▶ GitHub Actions (picker/collect.py) ◀──▶ Supabase (Postgres)
                                │                                   ▲
                                └──DM──▶ Slack ──/release──▶ Edge Function (slack-command)
```

- `picker/collect.py`: 全体RSSで企業一覧を育て、登録企業の企業別RSSを読み、未送信の新着を DM。90日より古い記事は削除
- `supabase/functions/slack-command`: `/release` コマンドの受け口(Slack の署名を検証)
- `supabase/migrations/0001_init.sql`: テーブル定義
- 同じ記事は URL で重複排除し、送信済みは `deliveries` に記録して二重送信を防ぐ。送信に失敗した分は次回に再送

## セットアップ

### 1. Supabase

1. https://supabase.com で無料プロジェクトを作る(リージョンは Tokyo)
2. SQL Editor に `supabase/migrations/` の SQL を番号順に貼って実行(`0001_init.sql`、`0002_grant_service_role.sql`、`0003_name_matching.sql`、`0004_company_sites.sql`)
3. Project Settings → Database → Connection string で **Session pooler** の URI を控える(GitHub Actions は IPv6 の直接接続に繋がらないため)。これが `DATABASE_URL`
4. Edge Functions → Secrets に `SLACK_SIGNING_SECRET`(手順2-4 で控える Signing Secret)を登録
5. https://supabase.com/dashboard/account/tokens でアクセストークンを発行し、GitHub Secrets の `SUPABASE_ACCESS_TOKEN` に登録。
   以後 `deploy-function` ワークフローが Edge Function をデプロイする(main への push 時、または手動実行)

### 2. Slack アプリ

1. https://api.slack.com/apps → Create New App → From a manifest
2. `slack/manifest.yaml` の内容を貼り付け
3. Install to Workspace(ワークスペースでアプリ承認が必要な場合は管理者の承認待ちになる)
4. 控えるもの: OAuth & Permissions の **Bot User OAuth Token**(`xoxb-...`)、Basic Information の **Signing Secret**

### 3. GitHub

1. このリポジトリを公開(Public)で作る(公開なら Actions は無料・無制限)
2. Settings → Secrets and variables → Actions に登録:
   - `DATABASE_URL`: 手順1-3 の接続文字列
   - `SLACK_BOT_TOKEN`: 手順2-4 の `xoxb-...`
   - `SUPABASE_ACCESS_TOKEN`: 手順1-5 のトークン
3. Actions タブで `deploy-function` と `collect` を一度ずつ手動実行して動作確認

秘密情報はすべて GitHub Secrets と Supabase Secrets に置き、コードには含めません。

### 4. 毎時の起動(Supabase から)

GitHub Actions の定期実行(schedule)は混雑時に間引かれ、1日に数回しか動かないことがあります。そこで Supabase の pg_cron から毎時 `collect` を起動します。

1. GitHub → 右上アイコン → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token
   - Repository access: Only select repositories → `release-picker`
   - Permissions → Repository permissions → **Actions: Read and write**(ほかは不要)
   - 有効期限は最長(1年)。期限が切れると毎時の起動が止まるので、更新日を控えておく
2. Supabase の SQL Editor で、トークンを Vault に登録(トークンは自分で貼り付け、チャット等には送らない):
   `select vault.create_secret('ここにトークン', 'github_dispatch_token');`
3. 同じく SQL Editor で `supabase/manual/hourly_trigger.sql` を実行
4. 1時間ほど後に Actions タブで `collect` が `workflow_dispatch` で動いていれば完了

GitHub 側の schedule も3時間ごとの予備として残しています。重なっても二重送信はしません。

## 開発

```
pip install -r requirements.txt -r requirements-dev.txt
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/postgres pytest -q   # DB を使うテストは URL が無ければスキップ
node --experimental-strip-types --test tests/ts/logic.test.ts
```

`SLACK_BOT_TOKEN` を設定せずに `python -m picker.collect` を実行すると、送信せずに内容を表示します。

## 運用メモ

- 取得は各サイト1時間に1回まで。企業別RSSは1秒間隔で順に読む
- 公開リポジトリは60日間コミットが無いと定期実行が止まるため、`keepalive` ワークフローが月1回コミットする
- Supabase 無料プロジェクトは7日間アクセスが無いと一時停止するが、毎時の収集が DB に書くので止まらない
- 公式サイトは robots.txt を守り、1サイト1時間に1回だけ読む。一度に16件以上増えたらサイトの作り替えとみなして通知しない
- PR TIMES・@Press・公式サイトの本文は転載せず、タイトルとリンクだけを社内で共有する

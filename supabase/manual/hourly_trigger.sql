-- 毎時の収集を Supabase から確実に起動する(GitHub Actions の schedule は混雑時に間引かれ、ほとんど動かないことがあるため)。
-- pg_cron が毎時7分に GitHub の workflow_dispatch API を呼び、collect ワークフローを起動する。
-- 前提: GitHub の fine-grained トークン(このリポジトリだけ、Actions: Read and write)を
--       Vault に github_dispatch_token という名前で登録済みであること(README 参照)。
-- SQL Editor で一度だけ実行する。もう一度実行しても同じジョブが上書きされるだけ。

create extension if not exists pg_cron;
create extension if not exists pg_net;

select cron.schedule(
  'dispatch-collect',
  '7 * * * *',
  $$
  select net.http_post(
    url := 'https://api.github.com/repos/mizyu912-coder/release-picker/actions/workflows/collect.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'github_dispatch_token'),
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'release-picker',
      'Content-Type', 'application/json'
    ),
    body := '{"ref":"main"}'::jsonb
  );
  $$
);

-- 確認用(実行後しばらくしてから):
--   select status_code, created from net._http_response order by created desc limit 5;  -- 204 なら成功
--   select status, start_time from cron.job_run_details order by start_time desc limit 5;

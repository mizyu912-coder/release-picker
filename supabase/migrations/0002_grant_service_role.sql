-- Edge Function(service_role キー)から Data API 経由でテーブルを使えるようにする。
-- Supabase は 2026年から、新しく作ったテーブルを Data API に自動公開しなくなったため明示的に権限を付ける。
-- anon / authenticated には付けない(外部からは読めないまま)。
grant usage on schema public to service_role;
grant select, insert, update, delete on companies, slack_users, subscriptions, articles, deliveries to service_role;
grant usage, select on all sequences in schema public to service_role;

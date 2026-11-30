-- リリースピッカー 初期スキーマ
-- Supabase の SQL Editor に貼り付けて実行するか、supabase db push で適用する。

-- 企業。情報源ごとのIDを持つ(フェーズ2以降で列を足す)
create table if not exists companies (
  id                 bigserial primary key,
  name               text not null,
  prtimes_company_id integer unique,
  created_at         timestamptz not null default now()
);
create index if not exists companies_name_idx on companies (name);

-- Slack の利用者
create table if not exists slack_users (
  id         text primary key,          -- Slack ユーザーID (U0123...)
  created_at timestamptz not null default now()
);

-- 誰がどの企業を登録したか
create table if not exists subscriptions (
  user_id    text   not null references slack_users (id) on delete cascade,
  company_id bigint not null references companies (id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (user_id, company_id)
);
create index if not exists subscriptions_company_idx on subscriptions (company_id);

-- 取得した記事。URL で重複を排除する
create table if not exists articles (
  id           bigserial primary key,
  company_id   bigint not null references companies (id) on delete cascade,
  source       text   not null,           -- 'prtimes' など
  title        text   not null,
  url          text   not null unique,
  published_at timestamptz not null,
  fetched_at   timestamptz not null default now()
);
create index if not exists articles_company_published_idx on articles (company_id, published_at desc);

-- 誰にどの記事を送ったか。二重送信の防止に使う
create table if not exists deliveries (
  user_id    text   not null references slack_users (id) on delete cascade,
  article_id bigint not null references articles (id) on delete cascade,
  sent_at    timestamptz not null default now(),
  primary key (user_id, article_id)
);

-- 外部(anon キー)からは一切読めないようにする。
-- 収集ジョブは DB 接続文字列、Edge Function は service_role キーで接続するので RLS の影響を受けない。
alter table companies     enable row level security;
alter table slack_users   enable row level security;
alter table subscriptions enable row level security;
alter table articles      enable row level security;
alter table deliveries    enable row level security;

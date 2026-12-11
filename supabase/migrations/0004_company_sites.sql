-- フェーズ3: 企業公式サイト(ニュース・IRページ)の監視
-- SQL Editor に貼り付けて実行する。

-- 監視するページ。RSS が見つかれば feed_url に入り、以後はRSSを読む
create table if not exists company_sites (
  id              bigserial primary key,
  company_id      bigint not null references companies (id) on delete cascade,
  url             text   not null,
  feed_url        text,
  added_by        text references slack_users (id) on delete set null,
  last_checked_at timestamptz,
  last_error      text,
  created_at      timestamptz not null default now(),
  unique (company_id, url)
);

-- ページで見たことのあるリンク。初回はここに記録するだけで通知せず、2回目以降に増えたリンクを新着とみなす
create table if not exists site_links (
  site_id    bigint not null references company_sites (id) on delete cascade,
  url        text   not null,           -- URL と見出しをタブでつないだもの
  first_seen timestamptz not null default now(),
  primary key (site_id, url)
);

alter table company_sites enable row level security;
alter table site_links    enable row level security;

grant select, insert, update, delete on company_sites, site_links to service_role;
grant usage, select on sequence company_sites_id_seq to service_role;

-- フェーズ2: 企業名での照合(@Press など企業IDを持たない情報源のため)
-- 表記ゆれを吸収した「照合キー」を DB 側で一元的に計算する。

-- 照合キー: 全角半角を揃え(NFKC)、小文字にし、法人格・空白・記号を取り除く
--   「株式会社 LIXIL」「㈱ＬＩＸＩＬ」「LIXIL Corporation」→ "lixil"
create or replace function public.name_key(t text) returns text
language sql immutable parallel safe
set search_path = ''
as $$
  select regexp_replace(
    regexp_replace(
      lower(normalize(coalesce(t, ''), NFKC)),
      '(株式会社|有限会社|合同会社|合資会社|合名会社|一般社団法人|一般財団法人|公益社団法人|公益財団法人|\(株\)|\(有\)|\(同\)|\m(co\.?,? ?ltd|inc|k\.k|g\.k|corporation|corp|limited)\M\.?)',
      '', 'g'),
    '[[:space:]・･.,、。\-_/&＆()（）「」【】]', '', 'g')
$$;

alter table companies add column if not exists name_key text generated always as (public.name_key(name)) stored;
create index if not exists companies_name_key_idx on companies (name_key);

-- 別名(外資の英語名・旧社名・ブランド名など)
create table if not exists company_aliases (
  id         bigserial primary key,
  company_id bigint not null references companies (id) on delete cascade,
  alias      text   not null,
  alias_key  text   generated always as (public.name_key(alias)) stored,
  created_at timestamptz not null default now(),
  unique (company_id, alias_key)
);
create index if not exists company_aliases_key_idx on company_aliases (alias_key);

alter table company_aliases enable row level security;
grant select, insert, update, delete on company_aliases to service_role;
grant usage, select on all sequences in schema public to service_role;
grant execute on function public.name_key(text) to service_role;

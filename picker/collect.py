"""毎時の収集ジョブ: 取得 → 保存 → 通知 → 古い記事の削除。

使い方: DATABASE_URL=... SLACK_BOT_TOKEN=... python -m picker.collect
SLACK_BOT_TOKEN が無ければ送信せず表示だけする(dry-run)。
"""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Callable, Protocol

import psycopg
import requests

from . import atpress, prtimes
from .slack import PrintClient, SlackClient, format_message

log = logging.getLogger("picker")

USER_AGENT = "release-picker/0.1 (internal notification tool; hourly)"
FETCH_INTERVAL = 1.0  # 同じサイトへの連続アクセスの間隔(秒)
RETENTION_DAYS = 90
# 登録直後に過去の記事が大量に届かないよう、登録時刻より前に公開された記事は送らない。
# 収集の遅れを吸収するため、送る対象は「取得から3日以内」に限る。
DELIVERY_WINDOW = "3 days"

Fetch = Callable[[str], bytes]


class Sender(Protocol):
    def send_dm(self, user_id: str, text: str, blocks: list) -> None: ...


def http_fetch(url: str) -> bytes:
    r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
    r.raise_for_status()
    return r.content


def upsert_company(cur, prtimes_id: int, name: str | None) -> int:
    cur.execute(
        """
        insert into companies (name, prtimes_company_id) values (%s, %s)
        on conflict (prtimes_company_id) do update
          set name = case when excluded.name like 'PR TIMES企業ID %%' then companies.name else excluded.name end
        returning id
        """,
        (name or f"PR TIMES企業ID {prtimes_id}", prtimes_id),
    )
    return cur.fetchone()[0]


def save_releases(cur, releases: list[prtimes.Release], company_ids: dict[int, int]) -> int:
    added = 0
    now = datetime.now(timezone.utc)
    for r in releases:
        cid = company_ids.get(r.company_id)
        if cid is None:
            continue
        cur.execute(
            """
            insert into articles (company_id, source, title, url, published_at)
            values (%s, %s, %s, %s, %s)
            on conflict (url) do nothing
            """,
            (cid, prtimes.SOURCE, r.title, r.url, r.published_at or now),
        )
        added += cur.rowcount
    return added


def collect_prtimes(conn, fetch: Fetch, pause: float = FETCH_INTERVAL) -> int:
    """全体RSSで企業一覧を育てつつ、登録企業の企業別RSSを読んで記事を保存する。"""
    added = 0
    with conn.cursor() as cur:
        # 1. 全体RSS: 企業名の辞書を育てる(登録時の候補検索に使う)
        try:
            _, index_releases = prtimes.parse(fetch(prtimes.INDEX_URL))
            for r in index_releases:
                if r.corp:
                    upsert_company(cur, r.company_id, r.corp)
            conn.commit()
        except Exception:
            conn.rollback()
            log.exception("PR TIMES index feed failed")
            index_releases = []

        # 2. 登録されている企業
        cur.execute(
            """
            select distinct c.id, c.prtimes_company_id
            from companies c join subscriptions s on s.company_id = c.id
            where c.prtimes_company_id is not null
            """
        )
        watched = {pid: cid for cid, pid in cur.fetchall()}

        # 全体RSSに載っていた登録企業の記事も保存(取りこぼし防止)
        added += save_releases(cur, index_releases, watched)
        conn.commit()

        # 3. 登録企業ごとの企業別RSS
        for pid, cid in watched.items():
            time.sleep(pause)
            try:
                feed, releases = prtimes.parse(fetch(prtimes.COMPANY_FEED_URL.format(company_id=pid)), pid)
            except Exception:
                conn.rollback()
                log.exception("PR TIMES company feed failed: %s", pid)
                continue
            name = next((r.corp for r in releases if r.corp), None)
            if name:
                upsert_company(cur, pid, name)
            added += save_releases(cur, releases, {pid: cid})
            conn.commit()
    return added


def find_company_by_name(cur, name: str, subscribed_only: bool) -> int | None:
    """企業名(表記ゆれ・別名を吸収した照合キー)で企業を探す。"""
    cur.execute(
        f"""
        with k as (select public.name_key(%s) as key)
        select c.id
        from companies c, k
        where k.key <> ''
          and (c.name_key = k.key
               or exists (select 1 from company_aliases a where a.company_id = c.id and a.alias_key = k.key))
          {"and exists (select 1 from subscriptions s where s.company_id = c.id)" if subscribed_only else ""}
        order by c.id
        limit 1
        """,
        (name,),
    )
    row = cur.fetchone()
    return row[0] if row else None


def collect_atpress(conn, fetch: Fetch) -> int:
    """@Press の全体RSSを1回だけ読み、登録企業(企業名で照合)の記事を保存する。
    登録されていない企業も、候補検索に使えるよう企業一覧に加える。"""
    try:
        items = atpress.parse(fetch(atpress.INDEX_URL))
    except Exception:
        log.exception("@Press feed failed")
        return 0
    added = 0
    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        for it in items:
            cid = find_company_by_name(cur, it.corp, subscribed_only=True)
            if cid is None:
                if find_company_by_name(cur, it.corp, subscribed_only=False) is None:
                    cur.execute("insert into companies (name) values (%s)", (it.corp,))
                continue
            cur.execute(
                """
                insert into articles (company_id, source, title, url, published_at)
                values (%s, %s, %s, %s, %s)
                on conflict (url) do nothing
                """,
                (cid, atpress.SOURCE, it.title, it.url, it.published_at or now),
            )
            added += cur.rowcount
    conn.commit()
    return added


def deliver(conn, sender: Sender) -> int:
    """まだ送っていない新着を登録者に送る。送れたものだけ送信済みにする。"""
    with conn.cursor() as cur:
        cur.execute(
            f"""
            select distinct on (s.user_id, a.id)
                   s.user_id, a.id, c.name, a.title, a.url, a.source, a.published_at
            from articles a
            join companies ac on ac.id = a.company_id
            -- 同じ照合キー・別名を持つ企業の登録者にも届ける(情報源ごとに企業の行が分かれることがあるため)
            join companies c on c.id = a.company_id
                 or (ac.name_key <> '' and (c.name_key = ac.name_key
                     or exists (select 1 from company_aliases al where al.company_id = c.id and al.alias_key = ac.name_key)))
            join subscriptions s on s.company_id = c.id
            left join deliveries d on d.user_id = s.user_id and d.article_id = a.id
            where d.article_id is null
              and a.published_at >= s.created_at
              and a.fetched_at > now() - interval '{DELIVERY_WINDOW}'
              -- 別の情報源で同じタイトルを既に送っていれば送らない
              and not exists (
                select 1 from deliveries d2 join articles a2 on a2.id = d2.article_id
                where d2.user_id = s.user_id and a2.id <> a.id
                  and a2.title = a.title and a2.published_at > a.published_at - interval '2 days')
            order by s.user_id, a.id
            """
        )
        rows = sorted(cur.fetchall(), key=lambda r: (r[6], r[1]))  # 公開順に送る
        sent = 0
        seen: set[tuple[str, str]] = set()  # 同じ回に同じタイトルが複数の情報源から来た場合は1通だけ
        for user_id, article_id, company, title, url, source, published_at in rows:
            if (user_id, title) in seen:
                cur.execute(
                    "insert into deliveries (user_id, article_id) values (%s, %s) on conflict do nothing",
                    (user_id, article_id),
                )
                conn.commit()
                continue
            text, blocks = format_message(company, title, url, source, published_at)
            try:
                sender.send_dm(user_id, text, blocks)
            except Exception:
                log.exception("send failed: user=%s article=%s", user_id, article_id)
                continue
            cur.execute(
                "insert into deliveries (user_id, article_id) values (%s, %s) on conflict do nothing",
                (user_id, article_id),
            )
            conn.commit()
            seen.add((user_id, title))  # 送れたときだけ。失敗した分は次回まとめて再送される
            sent += 1
    return sent


def cleanup(conn) -> int:
    with conn.cursor() as cur:
        cur.execute(f"delete from articles where fetched_at < now() - interval '{RETENTION_DAYS} days'")
        n = cur.rowcount
    conn.commit()
    return n


def run(conn, fetch: Fetch, sender: Sender, pause: float = FETCH_INTERVAL) -> dict:
    added = collect_prtimes(conn, fetch, pause)
    added += collect_atpress(conn, fetch)
    sent = deliver(conn, sender)
    removed = cleanup(conn)
    return {"added": added, "sent": sent, "removed": removed}


def describe_dsn(dsn: str) -> str:
    """接続失敗時の調査用に、秘密を伏せた接続文字列の概要を返す。"""
    try:
        info = psycopg.conninfo.conninfo_to_dict(dsn)
    except Exception as e:  # 形式自体が壊れている
        return f"unparsable DATABASE_URL ({type(e).__name__})"
    pw = info.get("password") or ""
    flags = [name for name, bad in (
        ("brackets", "[" in pw or "]" in pw),
        ("spaces", pw != pw.strip() or " " in pw),
        ("percent-encoded", "%" in pw),
    ) if bad]
    return (
        f"user={info.get('user')!r} host={info.get('host')!r} port={info.get('port')!r} "
        f"dbname={info.get('dbname')!r} password_length={len(pw)} suspicious={flags or 'none'}"
    )


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    dsn = (os.environ.get("DATABASE_URL") or "").strip()  # 貼り付け時の末尾改行を除く
    if not dsn:
        log.error("DATABASE_URL is not set")
        return 2
    token = os.environ.get("SLACK_BOT_TOKEN")
    sender: Sender = SlackClient(token) if token else PrintClient()
    try:
        conn = psycopg.connect(dsn)
    except psycopg.OperationalError:
        log.error("DB connection failed: %s", describe_dsn(dsn))
        raise
    with conn:
        result = run(conn, http_fetch, sender)
    log.info("done: %s", result)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""ローカルの PostgreSQL を使う結合テスト。TEST_DATABASE_URL が無ければスキップ。"""

import os
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")

from picker import atpress, collect, prtimes

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set")

ROOT = Path(__file__).parent.parent
FIX = Path(__file__).parent / "fixtures"


class FakeSender:
    def __init__(self, fail_for=()):
        self.sent = []
        self.fail_for = set(fail_for)

    def send_dm(self, user_id, text, blocks):
        if user_id in self.fail_for:
            raise RuntimeError("boom")
        self.sent.append((user_id, text))


def fake_fetch(url):
    if url == atpress.INDEX_URL:
        return b'<rdf:RDF xmlns="http://purl.org/rss/1.0/" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"></rdf:RDF>'
    if url == prtimes.INDEX_URL:
        return (FIX / "prtimes_index.rdf").read_bytes()
    if url == prtimes.COMPANY_FEED_URL.format(company_id=15099):
        return (FIX / "prtimes_company_15099.rdf").read_bytes()
    raise AssertionError(f"unexpected fetch {url}")


@pytest.fixture
def conn():
    with psycopg.connect(DSN) as c:
        with c.cursor() as cur:
            cur.execute(
                "drop table if exists company_aliases, deliveries, articles, subscriptions, slack_users, companies cascade"
            )
            cur.execute(
                "do $$ begin create role service_role; exception when duplicate_object then null; end $$"
            )
            for f in sorted((ROOT / "supabase/migrations").glob("*.sql")):
                cur.execute(f.read_text())
        c.commit()
        yield c


def subscribe(conn, user, prtimes_id, name, since):
    with conn.cursor() as cur:
        cur.execute("insert into slack_users (id) values (%s) on conflict do nothing", (user,))
        cid = collect.upsert_company(cur, prtimes_id, name)
        cur.execute(
            "insert into subscriptions (user_id, company_id, created_at) values (%s, %s, %s)", (user, cid, since)
        )
    conn.commit()


def test_only_new_releases_are_sent_once(conn):
    subscribe(conn, "U1", 15099, None, "2026-11-01T00:00:00+09:00")
    sender = FakeSender()

    result = collect.run(conn, fake_fetch, sender, pause=0)
    # 登録(11/1)より前の 10/5 の記事は送らない。11/30 の記事だけ1通
    assert result["sent"] == 1
    assert sender.sent[0][0] == "U1"
    assert "LIXIL、新製品を発表" in sender.sent[0][1]

    # 全体RSSから企業名が入る
    with conn.cursor() as cur:
        cur.execute("select name from companies where prtimes_company_id = 15099")
        assert cur.fetchone()[0] == "株式会社LIXIL"
        # 未登録企業(PARCELLE)も候補検索用に企業一覧には入るが、記事は保存しない
        cur.execute("select count(*) from companies")
        assert cur.fetchone()[0] == 2
        cur.execute("select count(*) from articles")
        assert cur.fetchone()[0] == 2  # LIXIL の2件のみ

    # 2回目は何も送らない
    result = collect.run(conn, fake_fetch, sender, pause=0)
    assert result == {"added": 0, "sent": 0, "removed": 0}
    assert len(sender.sent) == 1


def test_failed_send_is_retried_next_run(conn):
    subscribe(conn, "U1", 15099, None, "2026-11-01T00:00:00+09:00")
    subscribe(conn, "U2", 15099, None, "2026-11-01T00:00:00+09:00")
    sender = FakeSender(fail_for={"U2"})
    collect.run(conn, fake_fetch, sender, pause=0)
    assert [u for u, _ in sender.sent] == ["U1"]

    sender.fail_for.clear()
    collect.run(conn, fake_fetch, sender, pause=0)
    assert [u for u, _ in sender.sent] == ["U1", "U2"]


def test_feed_error_does_not_stop_job(conn):
    subscribe(conn, "U1", 15099, "株式会社LIXIL", "2026-11-01T00:00:00+09:00")

    def broken(url):
        raise OSError("network down")

    result = collect.run(conn, broken, FakeSender(), pause=0)
    assert result["sent"] == 0


def with_atpress(url):
    if url == atpress.INDEX_URL:
        return (FIX / "atpress_index.rdf").read_bytes()
    return fake_fetch(url)


def test_atpress_matches_by_normalized_name_and_dedupes_titles(conn):
    # PR TIMES 側で登録した LIXIL に、@Press の「㈱ＬＩＸＩＬ」も届く。
    # 同じタイトル「LIXIL、新製品を発表」は PR TIMES からも来るので1通だけ
    subscribe(conn, "U1", 15099, "株式会社LIXIL", "2026-11-01T00:00:00+09:00")
    sender = FakeSender()
    collect.run(conn, with_atpress, sender, pause=0)
    assert [t for _, t in sender.sent] == [
        "株式会社LIXIL: LIXIL、新製品を発表 https://prtimes.jp/main/html/rd/p/000000803.000015099.html"
    ]
    with conn.cursor() as cur:
        # 未登録の @Press 企業は候補検索用に企業一覧へ入る
        cur.execute("select count(*) from companies where name = 'とくさと-ふるさと納税還元率ランキング-'")
        assert cur.fetchone()[0] == 1
        # 2回目で企業一覧が重複しない
    collect.run(conn, with_atpress, sender, pause=0)
    with conn.cursor() as cur:
        cur.execute("select count(*) from companies where name = 'とくさと-ふるさと納税還元率ランキング-'")
        assert cur.fetchone()[0] == 1
    assert len(sender.sent) == 1


def test_alias_matches_foreign_company(conn):
    # 日本語名で登録した外資に、英語名の別名をつけると @Press の英語表記の記事が届く
    with conn.cursor() as cur:
        cur.execute("insert into slack_users (id) values ('U9')")
        cur.execute("insert into companies (name) values ('株式会社セールスフォース・ジャパン') returning id")
        cid = cur.fetchone()[0]
        cur.execute("insert into company_aliases (company_id, alias) values (%s, 'Salesforce Japan')", (cid,))
        cur.execute(
            "insert into subscriptions (user_id, company_id, created_at) values ('U9', %s, '2026-11-01')", (cid,)
        )
    conn.commit()
    sender = FakeSender()
    collect.run(conn, with_atpress, sender, pause=0)
    assert len(sender.sent) == 1
    assert sender.sent[0][1].startswith("株式会社セールスフォース・ジャパン: Salesforce Japan、新サービスを提供開始")

from pathlib import Path

from picker import prtimes
from picker.feeds import parse_feed

FIX = Path(__file__).parent / "fixtures"


def test_parse_prtimes_index():
    feed, releases = prtimes.parse((FIX / "prtimes_index.rdf").read_bytes())
    assert feed.title == "PR TIMES"
    assert [r.company_id for r in releases] == [139789, 15099]
    r = releases[1]
    assert r.corp == "株式会社LIXIL"
    assert r.title == "LIXIL、新製品を発表"
    assert r.published_at.isoformat() == "2026-11-30T05:30:00+09:00"


def test_broken_xml_falls_back_to_lenient_parser():
    feed, releases = prtimes.parse((FIX / "prtimes_index_broken.rdf").read_bytes())
    assert len(releases) == 2
    assert releases[1].title == "ツアー旅のしおり<兵庫ver>"
    assert releases[1].corp == "株式会社LIXIL"
    assert releases[1].published_at is not None


def test_company_feed_title():
    feed = parse_feed((FIX / "prtimes_company_15099.rdf").read_bytes())
    assert feed.title.startswith("株式会社LIXIL")
    assert len(feed.items) == 2


def test_company_id_from_urls():
    assert prtimes.company_id_from_any_url("https://prtimes.jp/main/html/rd/p/000000802.000015099.html") == 15099
    assert prtimes.company_id_from_any_url("https://prtimes.jp/main/html/searchrlp/company_id/15099") == 15099
    assert prtimes.company_id_from_any_url("https://example.com/?company_id=1") is None


def test_rss2_and_atom():
    rss2 = b"""<rss version="2.0"><channel><title>X</title><item><title>a</title>
    <link>https://x/1</link><pubDate>Mon, 30 Nov 2026 10:00:00 +0900</pubDate></item></channel></rss>"""
    f = parse_feed(rss2)
    assert f.items[0].url == "https://x/1" and f.items[0].published_at.hour == 10
    atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Y</title><entry><title>b</title>
    <link href="https://y/1"/><updated>2026-11-30T01:00:00Z</updated></entry></feed>"""
    f = parse_feed(atom)
    assert f.items[0].url == "https://y/1"


def test_describe_dsn_hides_password():
    from picker.collect import describe_dsn

    d = describe_dsn("postgresql://postgres.abc:[secret]@pooler.example.com:5432/postgres")
    assert "secret" not in d
    assert "user='postgres.abc'" in d and "password_length=8" in d and "brackets" in d


def test_parse_atpress():
    from picker import atpress

    items = atpress.parse((FIX / "atpress_index.rdf").read_bytes())
    assert len(items) == 3
    assert items[1].corp == "㈱ＬＩＸＩＬ"
    assert items[1].url == "https://www.atpress.ne.jp/news/655400"
    assert items[1].published_at.isoformat() == "2026-12-02T16:00:00+09:00"

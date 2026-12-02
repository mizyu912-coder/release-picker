"""@Press の全体RSSを読む。記事ごとの発表企業名は dc:corp に入っている。"""

from __future__ import annotations

from .feeds import FeedItem, parse_feed

SOURCE = "atpress"
INDEX_URL = "https://www.atpress.ne.jp/rss/index.rdf"


def parse(xml: bytes | str) -> list[FeedItem]:
    return [it for it in parse_feed(xml).items if it.corp]

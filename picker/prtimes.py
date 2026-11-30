"""PR TIMES の RSS を読む。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .feeds import Feed, parse_feed

SOURCE = "prtimes"
INDEX_URL = "https://prtimes.jp/index.rdf"
COMPANY_FEED_URL = "https://prtimes.jp/companyrdf.php?company_id={company_id}"

# 記事URL: https://prtimes.jp/main/html/rd/p/000000123.000000456.html (456 が企業ID)
_ARTICLE_RE = re.compile(r"prtimes\.jp/main/html/rd/p/(\d+)\.(\d+)\.html")
# 企業ページURL: https://prtimes.jp/main/html/searchrlp/company_id/456
_COMPANY_PAGE_RE = re.compile(r"company_id[/=](\d+)")


@dataclass(frozen=True)
class Release:
    company_id: int
    corp: str | None
    title: str
    url: str
    published_at: datetime | None


def company_id_from_article_url(url: str) -> int | None:
    m = _ARTICLE_RE.search(url)
    return int(m.group(2)) if m else None


def company_id_from_any_url(url: str) -> int | None:
    """記事URLでも企業ページURLでも企業IDを取り出す。"""
    cid = company_id_from_article_url(url)
    if cid is not None:
        return cid
    m = _COMPANY_PAGE_RE.search(url)
    return int(m.group(1)) if m and "prtimes.jp" in url else None


def releases_from_feed(feed: Feed, default_company_id: int | None = None) -> list[Release]:
    out = []
    for it in feed.items:
        cid = company_id_from_article_url(it.url) or default_company_id
        if cid is None:
            continue
        out.append(Release(cid, it.corp, it.title, it.url, it.published_at))
    return out


def parse(xml: bytes | str, default_company_id: int | None = None) -> tuple[Feed, list[Release]]:
    feed = parse_feed(xml)
    return feed, releases_from_feed(feed, default_company_id)

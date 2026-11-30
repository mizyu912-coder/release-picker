"""RSS 1.0 (RDF) / RSS 2.0 / Atom を標準ライブラリだけで読む小さなパーサー。"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rss1": "http://purl.org/rss/1.0/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "atom": "http://www.w3.org/2005/Atom",
}


@dataclass(frozen=True)
class FeedItem:
    title: str
    url: str
    published_at: datetime | None
    corp: str | None = None  # 発表企業名(フィードが持っている場合)


@dataclass(frozen=True)
class Feed:
    title: str | None
    items: list[FeedItem]


def _text(el: ET.Element | None) -> str | None:
    if el is None or el.text is None:
        return None
    t = el.text.strip()
    return t or None


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    try:
        # W3C-DTF / ISO 8601 (dc:date, Atom)
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        try:
            # RFC 822 (RSS 2.0 pubDate)
            dt = parsedate_to_datetime(v)
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


_ITEM_RE = re.compile(r"<(item|entry)\b[^>]*>(.*?)</\1>", re.S)
_CHANNEL_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)


def _tag(body: str, name: str) -> str | None:
    m = re.search(rf"<{name}\b[^>]*>(.*?)</{name}>", body, re.S)
    if not m:
        return None
    v = m.group(1).strip()
    if v.startswith("<![CDATA[") and v.endswith("]]>"):
        v = v[9:-3]
    return html.unescape(v).strip() or None


def parse_feed_lenient(xml: bytes | str) -> Feed:
    """壊れたXMLでも読むための予備。
    PR TIMES の RSS はタイトル中の「<」がエスケープされずに届くことがあり、
    厳密なパーサーだとフィード全体が読めなくなるため。"""
    text = xml.decode("utf-8", "replace") if isinstance(xml, bytes) else xml
    head = _ITEM_RE.split(text, maxsplit=1)[0]
    m = _CHANNEL_TITLE_RE.search(head)
    title = html.unescape(m.group(1)).strip() if m else None
    items = []
    for _, body in _ITEM_RE.findall(text):
        # title は他の要素を含まない想定なので、次の閉じタグまでを素直に取る
        url = _tag(body, "link")
        if not url:
            lm = re.search(r"<link[^>]*href=\"([^\"]+)\"", body)
            url = html.unescape(lm.group(1)) if lm else None
        if not url:
            continue
        items.append(
            FeedItem(
                title=_tag(body, "title") or "",
                url=url,
                published_at=parse_date(
                    _tag(body, "dc:date") or _tag(body, "pubDate") or _tag(body, "published") or _tag(body, "updated")
                ),
                corp=_tag(body, "dc:corp") or _tag(body, "dc:creator"),
            )
        )
    return Feed(title, items)


def parse_feed(xml: bytes | str) -> Feed:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return parse_feed_lenient(xml)
    tag = root.tag

    if tag == f"{{{NS['rdf']}}}RDF":  # RSS 1.0
        channel = root.find("rss1:channel", NS)
        title = _text(channel.find("rss1:title", NS)) if channel is not None else None
        items = [
            FeedItem(
                title=_text(it.find("rss1:title", NS)) or "",
                url=_text(it.find("rss1:link", NS)) or it.get(f"{{{NS['rdf']}}}about", ""),
                published_at=parse_date(_text(it.find("dc:date", NS))),
                corp=_text(it.find("dc:corp", NS)) or _text(it.find("dc:creator", NS)),
            )
            for it in root.findall("rss1:item", NS)
        ]
        return Feed(title, [i for i in items if i.url])

    if tag == "rss":  # RSS 2.0
        channel = root.find("channel")
        title = _text(channel.find("title")) if channel is not None else None
        items = [
            FeedItem(
                title=_text(it.find("title")) or "",
                url=_text(it.find("link")) or "",
                published_at=parse_date(_text(it.find("pubDate")) or _text(it.find("dc:date", NS))),
                corp=_text(it.find("dc:corp", NS)) or _text(it.find("dc:creator", NS)),
            )
            for it in (channel.findall("item") if channel is not None else [])
        ]
        return Feed(title, [i for i in items if i.url])

    if tag == f"{{{NS['atom']}}}feed":  # Atom
        title = _text(root.find("atom:title", NS))
        items = []
        for e in root.findall("atom:entry", NS):
            # Element は子要素が無いと偽になるので `or` ではなく None で判定する
            link = e.find("atom:link[@rel='alternate']", NS)
            if link is None:
                link = e.find("atom:link", NS)
            items.append(
                FeedItem(
                    title=_text(e.find("atom:title", NS)) or "",
                    url=link.get("href", "") if link is not None else "",
                    published_at=parse_date(
                        _text(e.find("atom:published", NS)) or _text(e.find("atom:updated", NS))
                    ),
                    corp=_text(e.find("atom:author/atom:name", NS)),
                )
            )
        return Feed(title, [i for i in items if i.url])

    raise ValueError(f"unknown feed format: {tag}")

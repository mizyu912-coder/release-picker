"""企業公式サイト(ニュース・IRページ)の新着を見つける。

ページに RSS/Atom があればそれを読み、無ければページ内のリンク一覧を前回と比べて
増えたリンクを新着とみなす。HTML の解析は標準ライブラリだけで行う。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

from .feeds import parse_feed

SOURCE = "site"
MIN_TITLE_LEN = 8  # 「詳しく見る」「English」などのナビゲーションを除く
# 1回でこれより多く増えたらサイトの作り替えとみなし、通知せず記録だけする
MAX_NEW_PER_CHECK = 15

FEED_TYPES = ("application/rss+xml", "application/atom+xml", "application/rdf+xml")
_SKIP_EXT = re.compile(r"\.(jpg|jpeg|png|gif|svg|webp|css|js|zip|mp4|mp3)(\?|$)", re.I)
_SPACE = re.compile(r"\s+")
# 見出しの前につく日付(「2026.12.10」「2026年12月10日」「2026/12/10」)。他の情報源と同じタイトルで重複を見分けるため外す
_LEADING_DATE = re.compile(r"^\s*\d{4}\s*[./年-]\s*\d{1,2}\s*[./月-]\s*\d{1,2}\s*日?\s*(\([^)]{1,3}\)|（[^）]{1,3}）)?\s*")
# 中身のリンクを記事とみなさない要素。header/footer は記事の見出しに使うサイトもあるので除かない
_SKIP_TAGS = ("script", "style", "nav", "noscript")


@dataclass(frozen=True)
class Link:
    title: str
    url: str
    published_at: datetime | None = None


def decode_html(raw: bytes) -> str:
    """meta の charset を見て日本語サイトの文字コード(UTF-8 / Shift_JIS / EUC-JP)を判別する。"""
    head = raw[:4096].decode("ascii", "ignore")
    m = re.search(r"""charset\s*=\s*["']?([A-Za-z0-9_\-]+)""", head, re.I)
    candidates = [m.group(1)] if m else []
    candidates += ["utf-8", "cp932", "euc_jp"]
    for enc in candidates:
        enc = {"shift_jis": "cp932", "sjis": "cp932", "x-sjis": "cp932"}.get(enc.lower(), enc)
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.feeds: list[str] = []
        self.anchors: list[tuple[str, str]] = []  # (href, text)
        self._href: str | None = None
        self._text: list[str] = []
        self._skip = 0  # script/style/nav の中

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "link" and "alternate" in a.get("rel", "").lower() and a.get("type", "").lower() in FEED_TYPES:
            if a.get("href"):
                self.feeds.append(a["href"])
        elif tag in _SKIP_TAGS:
            self._skip += 1
        elif tag == "a" and not self._skip:
            self._href = a.get("href")
            self._text = []
        elif tag == "img" and self._href is not None and a.get("alt"):
            self._text.append(a["alt"])

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag == "a" and self._href is not None:
            self.anchors.append((self._href, "".join(self._text)))
            self._href = None

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)


def _same_site(a: str, b: str) -> bool:
    """www.example.co.jp と ir.example.co.jp のようなサブドメイン違いは同じサイトとみなす。"""
    ha, hb = (urlparse(a).hostname or ""), (urlparse(b).hostname or "")
    strip = lambda h: h[4:] if h.startswith("www.") else h  # noqa: E731
    ha, hb = strip(ha), strip(hb)
    return ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha)


def parse_page(html: str, page_url: str) -> tuple[list[str], list[Link]]:
    """ページから (RSSのURL一覧, 記事らしいリンク一覧) を取り出す。"""
    p = _PageParser()
    p.feed(html)
    p.close()
    feeds = [urljoin(page_url, f) for f in p.feeds]
    page = urldefrag(page_url)[0].rstrip("/")
    links: dict[str, Link] = {}
    for href, text in p.anchors:
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = urldefrag(urljoin(page_url, href.strip()))[0]
        if urlparse(url).scheme not in ("http", "https") or url.rstrip("/") == page:
            continue
        if not _same_site(url, page_url) or _SKIP_EXT.search(url):
            continue
        title = _LEADING_DATE.sub("", _SPACE.sub(" ", text)).strip()
        if len(title) < MIN_TITLE_LEN:
            continue
        # 同じURLが複数あれば長いほうの文言を使う(日付と見出しが別リンクのことがある)
        if url not in links or len(title) > len(links[url].title):
            links[url] = Link(title=title[:300], url=url)
    return feeds, list(links.values())


def link_key(link: Link) -> str:
    return f"{link.url}\t{link.title}"


def short_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:8]


def links_from_feed(raw: bytes) -> list[Link]:
    return [Link(title=i.title, url=i.url, published_at=i.published_at) for i in parse_feed(raw).items if i.url]


class Robots:
    """robots.txt を尊重する。取得できなければ許可とみなす。ホストごとに1回だけ読む。"""

    def __init__(self, fetch, user_agent: str):
        self.fetch = fetch
        self.ua = user_agent
        self.cache: dict[str, RobotFileParser | None] = {}

    def allowed(self, url: str) -> bool:
        u = urlparse(url)
        root = f"{u.scheme}://{u.netloc}"
        if root not in self.cache:
            rp = RobotFileParser()
            try:
                rp.parse(decode_html(self.fetch(root + "/robots.txt")).splitlines())
                self.cache[root] = rp
            except Exception:
                self.cache[root] = None
        rp = self.cache[root]
        return True if rp is None else rp.can_fetch(self.ua, url)

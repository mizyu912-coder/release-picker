import sys, requests
from picker import sites
USER_AGENT = "release-picker/0.1 (internal notification tool; hourly)"
URLS = [
 "https://www.kao.com/jp/newsroom/news/",
 "https://www.ajinomoto.co.jp/company/jp/presscenter/press/",
 "https://www.hitachi.co.jp/New/cnews/",
 "https://www.sony.com/ja/SonyInfo/News/Press/",
 "https://www.nidec.com/jp/corporate/news/",
 "https://www.kirinholdings.com/jp/newsroom/",
 "https://www.lixil.com/jp/news/",
 "https://www.salesforce.com/jp/news/",
 "https://www.fujitsu.com/jp/about/resources/news/",
 "https://www.toyota.co.jp/jpn/investors/",
]
def fetch(u):
    r = requests.get(u, headers={"User-Agent": USER_AGENT}, timeout=30); r.raise_for_status(); return r.content
rb = sites.Robots(fetch, USER_AGENT)
for u in URLS:
    try:
        ok = rb.allowed(u)
        feeds, links = sites.parse_page(sites.decode_html(fetch(u)), u)
        print(f"## {u} robots={ok} feeds={feeds[:2]} links={len(links)}")
        for l in links[:6]: print("   ", l.title[:60], "|", l.url)
        if feeds:
            try: fl = sites.links_from_feed(fetch(feeds[0])); print("   feed items:", len(fl), fl[0].title[:50] if fl else "")
            except Exception as e: print("   feed ERR", e)
    except Exception as e:
        print(f"## {u} ERR {type(e).__name__} {e}"[:200])

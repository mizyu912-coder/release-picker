"""Slack への送信。"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import requests

JST = timezone(timedelta(hours=9))
SOURCE_LABELS = {"prtimes": "PR TIMES", "atpress": "@Press", "site": "公式サイト"}


def format_message(company: str, title: str, url: str, source: str, published_at: datetime) -> tuple[str, list]:
    when = published_at.astimezone(JST).strftime("%Y-%m-%d %H:%M")
    label = SOURCE_LABELS.get(source, source)
    text = f"{company}: {title} {url}"
    blocks = [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*<{url}|{_escape(title)}>*"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"{_escape(company)} · {label} · {when}"}]},
    ]
    return text, blocks


def _escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class SlackClient:
    def __init__(self, token: str, min_interval: float = 1.1):
        self.token = token
        self.min_interval = min_interval  # Slack の連投制限(およそ毎秒1件)に合わせる
        self._last = 0.0

    def send_dm(self, user_id: str, text: str, blocks: list) -> None:
        wait = self._last + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        for attempt in range(3):
            r = requests.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {self.token}"},
                json={"channel": user_id, "text": text, "blocks": blocks, "unfurl_links": False},
                timeout=30,
            )
            self._last = time.monotonic()
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", "5")))
                continue
            data = r.json()
            if not data.get("ok"):
                raise RuntimeError(f"Slack error for {user_id}: {data.get('error')}")
            return
        raise RuntimeError(f"Slack rate limited for {user_id}")


class PrintClient:
    """SLACK_BOT_TOKEN が無いときの確認用。送らずに表示だけする。"""

    def send_dm(self, user_id: str, text: str, blocks: list) -> None:
        print(f"[dry-run] to {user_id}: {text}")

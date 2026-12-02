"""News ingestion: multilingual feed queries -> normalised article dicts."""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus

import feedparser
import httpx

from . import config

GN = "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={ceid}"
LOCALES = {
    "zh-CN": dict(hl="zh-CN", gl="CN", ceid="CN:zh-Hans"),
    "zh-TW": dict(hl="zh-TW", gl="TW", ceid="TW:zh-Hant"),
    "ko": dict(hl="ko", gl="KR", ceid="KR:ko"),
    "ja": dict(hl="ja", gl="JP", ceid="JP:ja"),
    "en": dict(hl="en-US", gl="US", ceid="US:en"),
}
# Default queries; override with server/feeds.json  ({"queries": {"ko": ["..."]}, "rss": ["https://..."]})
QUERIES = {
    "zh-CN": ["赴日 旅游", "日本 旅游 提醒", "中日 航班 取消", "日本 免税 购物"],
    "zh-TW": ["赴日 旅遊", "日本 旅遊 地震", "台灣 日本 航班"],
    "ko": ["일본 여행 취소", "일본 여행 불매", "일본 노선 항공", "엔저 일본 여행"],
    "ja": ["訪日 中国人 減少", "訪日客 韓国", "免税売上 百貨店", "渡航自粛 中国"],
    "en": ["China Japan travel advisory", "Chinese tourists Japan", "Korea Japan travel boycott", "Japan tax-free shopping tourists"],
}


def feed_urls() -> list[tuple[str, str, str]]:
    """[(feed_name, lang, url)]"""
    queries, extra = QUERIES, []
    custom = config.ROOT / "server" / "feeds.json"
    if custom.exists():
        cfg = json.loads(custom.read_text())
        queries = cfg.get("queries", QUERIES)
        extra = cfg.get("rss", [])
    out = []
    for lang, qs in queries.items():
        loc = LOCALES[lang]
        for q in qs:
            out.append((f"google-news:{lang}:{q}", lang, GN.format(q=quote_plus(q), **loc)))
    out += [(f"rss:{u}", "auto", u) for u in extra]
    return out


def _clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _date(entry) -> str:
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            return datetime(*t[:6], tzinfo=timezone.utc).isoformat(timespec="seconds")
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse(xml: bytes | str, feed: str, lang: str) -> list[dict]:
    d = feedparser.parse(xml)
    out = []
    for e in d.entries:
        link = e.get("link", "")
        title = _clean(e.get("title", ""))
        if not link or not title:
            continue
        src = ""
        if e.get("source") and isinstance(e.get("source"), dict):
            src = e["source"].get("title", "")
        out.append({
            "url": link, "url_hash": hashlib.sha1((title.lower() + "|" + src).encode()).hexdigest(),
            "title": title, "summary": _clean(e.get("summary", ""))[:1200], "source": src or feed,
            "feed": feed, "lang": lang, "published": _date(e),
        })
    return out


def fetch_all() -> tuple[list[dict], list[str]]:
    articles, errors = [], []
    with httpx.Client(timeout=config.FETCH_TIMEOUT, follow_redirects=True,
                      headers={"User-Agent": "BorrowedDemandRadar/1.0 (+research)"}) as c:
        for name, lang, url in feed_urls():
            try:
                r = c.get(url)
                r.raise_for_status()
                articles += parse(r.content, name, lang)
            except Exception as ex:  # one dead feed must not stop the run
                errors.append(f"{name}: {ex}")
    seen, uniq = set(), []
    for a in articles:
        if a["url_hash"] not in seen:
            seen.add(a["url_hash"]); uniq.append(a)
    return uniq, errors

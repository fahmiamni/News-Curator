"""RSS feed fetcher — primary free/unlimited news source (Malaysia + Global)."""
import uuid
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import List, Optional

import feedparser
import requests
from bs4 import BeautifulSoup

from config import RSS_FEEDS, RSS_MAX_PER_FEED
from models import NewsArticle
from fetcher import classify_category, detect_state, detect_country_from_tld, extract_source


def _strip_html(text: str) -> str:
    if not text:
        return ""
    try:
        return BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
    except Exception:
        return re.sub(r"<[^>]+>", "", text)


def _entry_datetime(entry) -> str:
    """Best-effort parse of entry published/updated time into ISO datetime."""
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(entry, attr, None)
        if t:
            try:
                return datetime(*t[:6]).isoformat()
            except (TypeError, ValueError):
                pass
    return datetime.now().isoformat()


def _entry_source(entry, feed_publisher: Optional[str]) -> str:
    """Resolve publisher name. Google News entries embed <source url="..">Name</source>."""
    src = entry.get("source")
    if isinstance(src, dict):
        title = src.get("title")
        if title:
            return str(title).strip()
        href = src.get("href")
        if href:
            return extract_source(href)
    if feed_publisher:
        return feed_publisher
    return extract_source(entry.get("link", "")) or "Unknown"


def _entry_origin_url(entry) -> str:
    """Best original-article domain: Google News <source url> href, else the link itself."""
    src = entry.get("source")
    if isinstance(src, dict) and src.get("href"):
        return src["href"]
    return entry.get("link", "")


_OG_IMAGE_CACHE: dict = {}


def _resolve_google_news_url(url: str) -> str:
    """Decode a news.google.com redirect link to the real publisher URL (cached)."""
    if url in _OG_IMAGE_CACHE:
        return _OG_IMAGE_CACHE[url]
    decoded = ""
    try:
        from googlenewsdecoder import gnewsdecoder
        result = gnewsdecoder(url, interval=1)
        if isinstance(result, dict) and result.get("success"):
            decoded = result.get("decoded_url", "") or ""
    except Exception:
        pass
    _OG_IMAGE_CACHE[url] = decoded
    return decoded


def _fetch_og_image(url: str) -> str:
    """Fallback: fetch the article page and extract og:image / twitter:image."""
    if not url or not url.startswith("http"):
        return ""
    if "news.google.com" in url:
        url = _resolve_google_news_url(url)
        if not url:
            return ""
    if url in _OG_IMAGE_CACHE:
        return _OG_IMAGE_CACHE[url]
    og_image = ""
    try:
        resp = requests.get(
            url,
            timeout=8,
            allow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"},
        )
        if resp.ok:
            soup = BeautifulSoup(resp.text[:100_000], "html.parser")
            for attr in (("property", "og:image"),
                         ("property", "og:image:secure_url"),
                         ("name", "twitter:image")):
                tag = soup.find("meta", attrs={attr[0]: attr[1]})
                if tag and tag.get("content", "").strip():
                    og_image = tag["content"].strip()
                    break
    except Exception:
        pass
    _OG_IMAGE_CACHE[url] = og_image
    return og_image


def _make_article(entry, is_local: bool, feed_publisher: Optional[str]) -> Optional[NewsArticle]:
    url = entry.get("link", "")
    title = (entry.get("title") or "").strip()
    if not url or not title:
        return None

    description = _strip_html(entry.get("summary", ""))
    image_url = ""
    media = entry.get("media_content")
    if media and isinstance(media, list) and media[0].get("url"):
        image_url = media[0]["url"]
    else:
        media_thumb = entry.get("media_thumbnail")
        if media_thumb and isinstance(media_thumb, list) and media_thumb[0].get("url"):
            image_url = media_thumb[0]["url"]

    if not image_url:
        image_url = _fetch_og_image(url)

    snippet_words = description.split()[:15]
    snippet = " ".join(snippet_words) + "..." if snippet_words else ""

    category = classify_category(title, description)
    article_id = str(uuid.uuid5(uuid.NAMESPACE_URL, url))[:8]

    if is_local:
        state = detect_state(title, description) or "Malaysia"
        country = "Malaysia"
    else:
        state = "Global"
        country = detect_country_from_tld(_entry_origin_url(entry))

    return NewsArticle(
        id=article_id,
        title=title,
        summary=snippet,
        full_summary=description,
        url=url,
        category=category,
        state=state,
        source=_entry_source(entry, feed_publisher),
        published_date=_entry_datetime(entry),
        fetched_date=_entry_datetime(entry),
        generated_date=datetime.now().isoformat(),
        is_local=is_local,
        image_url=image_url,
        country=country,
    )


class RSSFetcher:
    """Fetches news from RSS feeds in parallel — free, unlimited, no API key needed."""

    def _fetch_feed(self, feed: dict, is_local: bool) -> List[NewsArticle]:
        name = feed.get("name", feed["url"])
        try:
            parsed = feedparser.parse(feed["url"])
            if parsed.bozo and not parsed.entries:
                print(f"   [WARN] RSS feed '{name}' failed: {getattr(parsed, 'bozo_exception', 'unknown error')}")
                return []

            # Newest first, then cap entries taken from this feed
            def entry_date(e):
                t = getattr(e, "published_parsed", None) or getattr(e, "updated_parsed", None)
                return t or (1970, 1, 1, 0, 0, 0, 0, 0, 0)

            entries = sorted(parsed.entries, key=entry_date, reverse=True)[:RSS_MAX_PER_FEED]
            articles = []
            seen = set()
            for entry in entries:
                article = _make_article(entry, is_local, feed.get("publisher"))
                if article and article.url not in seen:
                    seen.add(article.url)
                    articles.append(article)

            print(f"   [OK] {name}: {len(articles)} articles")
            return articles
        except Exception as e:
            print(f"   [ERROR] RSS feed '{name}': {e}")
            return []

    def _fetch_group(self, group: str, is_local: bool) -> List[NewsArticle]:
        label = "Malaysia" if is_local else "Global"
        print(f"\n[RSS-{label}] Fetching {len(RSS_FEEDS[group])} feeds...")
        feeds = RSS_FEEDS[group]
        articles: List[NewsArticle] = []
        seen_urls = set()

        with ThreadPoolExecutor(max_workers=min(len(feeds), 8)) as executor:
            futures = {executor.submit(self._fetch_feed, f, is_local): f for f in feeds}
            for future in as_completed(futures):
                for article in future.result():
                    if article.url in seen_urls:
                        continue
                    seen_urls.add(article.url)
                    articles.append(article)

        articles.sort(key=lambda x: x.fetched_date, reverse=True)
        print(f"[OK] RSS-{label}: {len(articles)} unique articles")
        return articles

    def fetch_local_news(self) -> List[NewsArticle]:
        return self._fetch_group("local", is_local=True)

    def fetch_global_news(self) -> List[NewsArticle]:
        return self._fetch_group("global", is_local=False)

    def fetch_all_news(self) -> List[NewsArticle]:
        local_news = self.fetch_local_news()
        global_news = self.fetch_global_news()
        all_news = local_news + global_news
        all_news.sort(key=lambda x: x.fetched_date, reverse=True)
        print(f"\n[TOTAL] {len(all_news)} articles via RSS ({len(local_news)} local, {len(global_news)} global)")
        return all_news


if __name__ == "__main__":
    for article in RSSFetcher().fetch_all_news():
        print(f"  [{article.source}] {article.title[:70]}")

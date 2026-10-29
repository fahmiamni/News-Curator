"""Local JSON storage for news data with in-memory cache and thread-safe writes."""
import json
import os
import re
import threading
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
from models import NewsArticle
from config import DATA_FILE, MAX_PER_SOURCE, MAX_PER_CATEGORY

# Time window (hours) for per-source / per-category diversity caps
CAP_WINDOW_HOURS = 48


def normalize_title(title: str) -> str:
    """Lowercase, strip punctuation/extra whitespace for duplicate-title detection."""
    return re.sub(r"[^a-z0-9 ]", "", (title or "").lower()).strip()


class NewsStorage:
    """Handles reading and writing news data to local JSON file with in-memory cache."""

    def __init__(self, filepath: str = DATA_FILE):
        self.filepath = filepath
        self._cached_articles: Optional[List[NewsArticle]] = None
        self._cache_time: Optional[datetime] = None
        self._lock = threading.RLock()

    def _invalidate_cache(self):
        self._cached_articles = None
        self._cache_time = None

    def save_news(self, articles: List[NewsArticle]) -> None:
        data = {
            "last_updated": datetime.now().isoformat(),
            "total_count": len(articles),
            "articles": [article.to_dict() for article in articles]
        }
        with open(self.filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        self._invalidate_cache()

    def _parse_date(self, iso_str: str) -> Optional[datetime]:
        try:
            return datetime.fromisoformat(iso_str)
        except (ValueError, TypeError):
            return None

    def merge_news(self, new_articles: List[NewsArticle]) -> Tuple[List[NewsArticle], dict]:
        """Merge fetched articles into storage.

        Dedup logic:
        - URL match -> update existing article in place
        - Normalized-title match -> skip (same story via different URLs)
        - Per-source cap -> skip if source already has MAX_PER_SOURCE in window
        - Per-category cap -> skip if category already has MAX_PER_CATEGORY in window

        Returns (merged_list, stats) where stats has added/skipped_title/skipped_cap counts.
        """
        with self._lock:
            existing_data = self.load_news()
            existing_articles = [NewsArticle.from_dict(a) for a in existing_data.get("articles", [])]
            window_cutoff = datetime.now() - timedelta(hours=CAP_WINDOW_HOURS)

            article_map = {article.url: article for article in existing_articles}
            seen_titles = set()
            source_counts: Dict[str, int] = {}
            category_counts: Dict[str, int] = {}

            for article in existing_articles:
                norm = normalize_title(article.title)
                if norm:
                    seen_titles.add(norm)
                dt = self._parse_date(article.fetched_date)
                if dt is None or dt >= window_cutoff:
                    source_counts[article.source] = source_counts.get(article.source, 0) + 1
                    category_counts[article.category] = category_counts.get(article.category, 0) + 1

            updated_count = 0
            added_count = 0
            skipped_title = 0
            skipped_cap = 0

            for new_article in new_articles:
                if new_article.url in article_map:
                    existing_article = article_map[new_article.url]
                    article_map[new_article.url] = NewsArticle(
                        id=new_article.id,
                        title=new_article.title,
                        summary=new_article.summary,
                        full_summary=new_article.full_summary,
                        url=new_article.url,
                        category=new_article.category,
                        state=new_article.state,
                        source=new_article.source,
                        published_date=new_article.published_date,
                        fetched_date=new_article.fetched_date,
                        generated_date=existing_article.generated_date,
                        is_local=new_article.is_local,
                        image_url=new_article.image_url or existing_article.image_url,
                        country=new_article.country or existing_article.country,
                        ai_summary=existing_article.ai_summary,
                    )
                    updated_count += 1
                    continue

                norm = normalize_title(new_article.title)
                if norm and norm in seen_titles:
                    skipped_title += 1
                    continue
                if source_counts.get(new_article.source, 0) >= MAX_PER_SOURCE:
                    skipped_cap += 1
                    continue
                if category_counts.get(new_article.category, 0) >= MAX_PER_CATEGORY:
                    skipped_cap += 1
                    continue

                article_map[new_article.url] = new_article
                if norm:
                    seen_titles.add(norm)
                source_counts[new_article.source] = source_counts.get(new_article.source, 0) + 1
                category_counts[new_article.category] = category_counts.get(new_article.category, 0) + 1
                added_count += 1

            merged_list = list(article_map.values())
            merged_list.sort(key=lambda x: x.fetched_date, reverse=True)

            self.save_news(merged_list)

            stats = {
                "added": added_count,
                "updated": updated_count,
                "skipped_title": skipped_title,
                "skipped_cap": skipped_cap,
            }
            return merged_list, stats

    def prune_articles(self, max_age_days: int) -> int:
        """Remove articles older than max_age_days. Returns count removed."""
        with self._lock:
            articles = self.get_articles()
            cutoff = datetime.now() - timedelta(days=max_age_days)
            kept = []
            removed = 0
            for article in articles:
                dt = self._parse_date(article.fetched_date)
                if dt is not None and dt < cutoff:
                    removed += 1
                else:
                    kept.append(article)
            if removed:
                self.save_news(kept)
            return removed

    def load_news(self) -> Dict:
        if not os.path.exists(self.filepath):
            return {
                "last_updated": None,
                "total_count": 0,
                "articles": []
            }
        try:
            with open(self.filepath, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            print(f"Error loading news data: {e}")
            return {
                "last_updated": None,
                "total_count": 0,
                "articles": []
            }

    def get_last_updated(self) -> Optional[str]:
        """ISO timestamp of the last data write, or None."""
        return self.load_news().get("last_updated")

    def get_articles(self) -> List[NewsArticle]:
        with self._lock:
            if self._cached_articles is not None:
                return self._cached_articles
            data = self.load_news()
            articles = [NewsArticle.from_dict(article) for article in data.get("articles", [])]
            self._cached_articles = articles
            self._cache_time = datetime.now()
            return articles

    def update_article(self, article_id: str, field: str, value: str) -> bool:
        with self._lock:
            articles = self.get_articles()
            for article in articles:
                if article.id == article_id:
                    setattr(article, field, value)
                    self.save_news(articles)
                    return True
            return False

    def clear_storage(self) -> None:
        with self._lock:
            if os.path.exists(self.filepath):
                os.remove(self.filepath)
            self._invalidate_cache()

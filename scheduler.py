"""Background scheduler + unified update pipeline for automated news fetching."""
import threading
import traceback
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from config import FETCH_INTERVAL_HOURS, FETCH_COOLDOWN_MINUTES, MAX_ARTICLE_AGE_DAYS

_fetch_lock = threading.Lock()
_scheduler = None
_last_fetch_time: datetime = None


def run_update_cycle(fetcher, storage, force: bool = False) -> dict:
    """Fetch news from RSS (primary) + Brave (supplementary), merge, prune.

    Thread-safe: concurrent triggers (manual button vs scheduler) are serialized,
    and the cooldown prevents hammering the APIs. Returns a JSON-ready stats dict.
    """
    global _last_fetch_time

    with _fetch_lock:
        if not force and _last_fetch_time is not None:
            elapsed = datetime.now() - _last_fetch_time
            remaining = timedelta(minutes=FETCH_COOLDOWN_MINUTES) - elapsed
            if remaining > timedelta(0):
                articles = storage.get_articles()
                return {
                    "success": True,
                    "message": (
                        f"Recently updated — try again in "
                        f"{int(remaining.total_seconds())}s (use ?force=true to bypass)"
                    ),
                    "total": len(articles),
                    "new_count": 0,
                    "updated_count": 0,
                    "cooldown": True,
                }

        try:
            print("\n[CYCLE] " + "=" * 46)
            print("[CYCLE] News update cycle starting...")

            # --- Primary: RSS feeds (free, unlimited) ---
            rss_articles = []
            try:
                from rss_fetcher import RSSFetcher
                rss_articles = RSSFetcher().fetch_all_news()
            except Exception as e:
                print(f"[CYCLE] RSS fetch failed: {e}")
                traceback.print_exc()

            # --- Supplementary: Brave Search (quota-limited) ---
            brave_articles = []
            try:
                brave_articles = fetcher.fetch_all_news()
            except Exception as e:
                print(f"[CYCLE] Brave fetch failed: {e}")
                traceback.print_exc()

            # --- Combine (RSS wins URL collisions), dedupe by URL ---
            seen = set()
            combined = []
            for article in rss_articles + brave_articles:
                if article.url in seen:
                    continue
                seen.add(article.url)
                combined.append(article)

            local_count = sum(1 for a in combined if a.is_local)
            print(f"[CYCLE] Combined: {len(combined)} articles "
                  f"({local_count} local, {len(combined) - local_count} global)")

            # --- Merge + prune ---
            merged, merge_stats = storage.merge_news(combined)
            pruned = storage.prune_articles(MAX_ARTICLE_AGE_DAYS)
            final_count = len(storage.get_articles())
            _last_fetch_time = datetime.now()

            message = f"Updated: {merge_stats['added']} new, {merge_stats['updated']} refreshed"
            if merge_stats["skipped_title"]:
                message += f", {merge_stats['skipped_title']} duplicates skipped"

            print(f"[CYCLE] Done: +{merge_stats['added']} new, "
                  f"~{merge_stats['updated']} refreshed, "
                  f"-{pruned} pruned, total {final_count} in storage")
            print("[CYCLE] " + "=" * 46)

            return {
                "success": True,
                "message": message,
                "total": final_count,
                "new_count": merge_stats["added"],
                "updated_count": merge_stats["updated"],
                "pruned": pruned,
                "skipped": merge_stats["skipped_title"] + merge_stats["skipped_cap"],
            }
        except Exception as e:
            print(f"[CYCLE] Update failed: {e}")
            traceback.print_exc()
            return {"success": False, "error": str(e)}


def _scheduled_job(fetcher, storage) -> None:
    print(f"\n[SCHEDULER] Scheduled fetch at {datetime.now():%Y-%m-%d %H:%M:%S}")
    result = run_update_cycle(fetcher, storage, force=False)
    if result.get("success"):
        print(f"[SCHEDULER] Finished: {result.get('message')}")
    else:
        print(f"[SCHEDULER] Failed: {result.get('error')}")


def start_scheduler(fetcher, storage) -> None:
    """Start the background auto-fetch scheduler. Idempotent.

    A first cycle runs immediately at startup so the app boots with fresh data.
    Interval is controlled by FETCH_INTERVAL_HOURS (default 12h).
    """
    global _scheduler
    if _scheduler is not None:
        return

    interval = max(0.1, float(FETCH_INTERVAL_HOURS))
    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(
        _scheduled_job,
        trigger="interval",
        hours=interval,
        args=(fetcher, storage),
        id="news_update_cycle",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(),
    )
    _scheduler.start()
    print(f"[SCHEDULER] Auto-fetch enabled: every {interval}h (first run: now)")


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None

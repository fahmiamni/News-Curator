"""Flask web application for News Curator."""
from flask import Flask, render_template, jsonify, request
from datetime import datetime
from collections import OrderedDict
from typing import List
import os

from fetcher import NewsFetcher
from storage import NewsStorage
from models import NewsArticle
from scheduler import run_update_cycle, start_scheduler
from config import FETCH_INTERVAL_HOURS
import scraper

app = Flask(__name__)

storage = NewsStorage()
fetcher = NewsFetcher()

CATEGORY_COLORS = {
    "Politics": ("#E74C3C", "white"),
    "Crime": ("#2C3E50", "white"),
    "Economy": ("#27AE60", "white"),
    "Sports": ("#F39C12", "white"),
    "Technology": ("#3498DB", "white"),
    "Entertainment": ("#9B59B6", "white"),
    "Health": ("#E91E63", "white"),
    "Education": ("#00BCD4", "white"),
    "Environment": ("#4CAF50", "white"),
    "International": ("#607D8B", "white"),
    "Other": ("#95A5A6", "white"),
}

def get_category_color(category: str) -> tuple:
    return CATEGORY_COLORS.get(category, ("#95A5A6", "white"))


def get_relative_time(iso_date_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_date_str)
        now = datetime.now()
        diff = now - dt
        seconds = int(diff.total_seconds())
        if seconds < 60:
            return f"{seconds} seconds ago"
        minutes = seconds // 60
        if minutes < 60:
            return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
        hours = minutes // 60
        if hours < 24:
            return f"{hours} hour{'s' if hours != 1 else ''} ago"
        days = hours // 24
        if days < 30:
            return f"{days} day{'s' if days != 1 else ''} ago"
        months = days // 30
        return f"{months} month{'s' if months != 1 else ''} ago"
    except Exception:
        return iso_date_str


def format_article_for_template(article: NewsArticle) -> dict:
    bg_color, text_color = get_category_color(article.category)
    location = article.state if article.is_local else (article.country or "Global")
    return {
        "id": article.id,
        "title": article.title,
        "summary": article.summary,
        "full_summary": article.full_summary,
        "url": article.url,
        "category": article.category,
        "category_bg": bg_color,
        "category_text": text_color,
        "state": article.state,
        "is_global": article.state == "Global",
        "source": article.source,
        "published_date": get_relative_time(article.fetched_date) if article.fetched_date else article.published_date,
        "fetched_date": article.fetched_date,
        "generated_date": article.generated_date,
        "is_local": article.is_local,
        "image_url": article.image_url,
        "location": location,
    }


def group_articles_by_category(articles: list) -> OrderedDict:
    category_order = list(CATEGORY_COLORS.keys())
    groups = OrderedDict()
    for cat in category_order:
        groups[cat] = []

    extra = {}
    for article in articles:
        cat = article.get("category", "Other")
        if cat in groups:
            groups[cat].append(article)
        else:
            extra.setdefault(cat, []).append(article)

    result = OrderedDict((k, v) for k, v in groups.items() if v)
    result.update(extra)
    return result


def get_last_updated_display() -> tuple:
    """Returns (iso_timestamp, formatted_string) for the last storage update."""
    iso = storage.get_last_updated()
    if not iso:
        return "", "never"
    try:
        dt = datetime.fromisoformat(iso)
        return iso, dt.strftime("%d %b %Y, %H:%M")
    except ValueError:
        return "", "unknown"


@app.route("/")
def index():
    filter_type = request.args.get("filter", "all")
    articles = storage.get_articles()

    if filter_type == "local":
        filtered = [a for a in articles if a.is_local]
    elif filter_type == "global":
        filtered = [a for a in articles if not a.is_local]
    else:
        filtered = articles

    filtered.sort(key=lambda x: x.fetched_date, reverse=True)

    formatted = [format_article_for_template(a) for a in filtered]
    category_groups = group_articles_by_category(formatted)

    total_count = len(articles)
    local_count = sum(1 for a in articles if a.is_local)
    global_count = total_count - local_count

    last_updated_iso, _ = get_last_updated_display()
    last_updated_display = get_relative_time(last_updated_iso) if last_updated_iso else "never"

    return render_template(
        "index.html",
        category_groups=category_groups,
        filter_type=filter_type,
        total_count=total_count,
        local_count=local_count,
        global_count=global_count,
        last_updated_iso=last_updated_iso,
        last_updated_display=last_updated_display,
        fetch_interval_hours=FETCH_INTERVAL_HOURS
    )


@app.route("/api/news")
def api_news():
    filter_type = request.args.get("filter", "all")
    articles = storage.get_articles()

    if filter_type == "local":
        filtered = [a for a in articles if a.is_local]
    elif filter_type == "global":
        filtered = [a for a in articles if not a.is_local]
    else:
        filtered = articles

    filtered.sort(key=lambda x: x.fetched_date, reverse=True)

    return jsonify([a.to_dict() for a in filtered])


@app.route("/api/update", methods=["POST"])
def api_update():
    force = request.args.get("force", "false").lower() == "true"

    result = run_update_cycle(fetcher, storage, force=force)

    if not result.get("success"):
        return jsonify(result), 500
    return jsonify(result)


@app.route("/api/summarize", methods=["POST"])
def api_summarize():
    data = request.get_json(silent=True)
    if not data or "article_id" not in data:
        return jsonify({"success": False, "error": "Missing article_id"}), 400

    article_id = data["article_id"]
    articles = storage.get_articles()
    article = next((a for a in articles if a.id == article_id), None)
    if not article:
        return jsonify({"success": False, "error": "Article not found"}), 404

    if article.ai_summary:
        return jsonify({"success": True, "summary": article.ai_summary, "cached": True})

    print(f"   [SUMMARIZE] Scraping: {article.url}")
    article_text = scraper.fetch_article_text(article.url)

    if not article_text.strip():
        article_text = f"{article.title}. {article.summary} {article.full_summary}"

    print(f"   [SUMMARIZE] Generating summary via OpenRouter...")
    from openrouter_client import summarize_article
    summary = summarize_article(article_text)
    if summary.startswith("Failed") or summary.startswith("OpenRouter"):
        return jsonify({"success": False, "error": summary}), 500

    storage.update_article(article.id, "ai_summary", summary)
    print(f"   [SUMMARIZE] Done — cached for article {article.id}")

    return jsonify({"success": True, "summary": summary, "cached": False})


@app.route("/htmx/news-list")
def htmx_news_list():
    filter_type = request.args.get("filter", "all")
    articles = storage.get_articles()

    if filter_type == "local":
        filtered = [a for a in articles if a.is_local]
    elif filter_type == "global":
        filtered = [a for a in articles if not a.is_local]
    else:
        filtered = articles

    filtered.sort(key=lambda x: x.fetched_date, reverse=True)

    formatted = [format_article_for_template(a) for a in filtered]
    category_groups = group_articles_by_category(formatted)

    return render_template(
        "partials/news_list.html",
        category_groups=category_groups,
        filter_type=filter_type
    )


@app.route("/htmx/article-preview")
def htmx_article_preview():
    article_id = request.args.get("id", "")
    articles = storage.get_articles()
    article = next((a for a in articles if a.id == article_id), None)
    if not article:
        return render_template("partials/preview.html", a=None)
    return render_template("partials/preview.html", a=format_article_for_template(article))


@app.route("/htmx/last-updated")
def htmx_last_updated():
    iso = storage.get_last_updated()
    display = get_relative_time(iso) if iso else "never"
    return render_template(
        "partials/last_updated.html",
        last_updated_iso=iso or "",
        last_updated_display=display
    )


@app.route("/htmx/stats")
def htmx_stats():
    articles = storage.get_articles()
    total_count = len(articles)
    local_count = sum(1 for a in articles if a.is_local)
    global_count = total_count - local_count

    return render_template(
        "partials/stats.html",
        total_count=total_count,
        local_count=local_count,
        global_count=global_count,
        last_updated=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )


def run_web_app(host: str = "127.0.0.1", port: int = 5000, debug: bool = False):
    print("=" * 50)
    print("News Curator Web App")
    print("=" * 50)
    print(f"\nStarting web server...")
    print(f"   URL: http://{host}:{port}")
    print(f"   Press Ctrl+C to stop")
    print("=" * 50)

    os.makedirs("templates/partials", exist_ok=True)

    # Start background auto-fetch scheduler.
    # Under Flask debug reloader, only the child process (WERKZEUG_RUN_MAIN) serves
    # requests — start the scheduler there to avoid running it twice.
    if not debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        start_scheduler(fetcher, storage)

    app.run(host=host, port=port, debug=debug)


if __name__ == "__main__":
    run_web_app(debug=True)
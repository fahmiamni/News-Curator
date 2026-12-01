# News Curator — Workflow Diagram

End-to-end flow of the news aggregation pipeline and web app.

```mermaid
flowchart TD
    A[main.py entry point] --> B[app.py Flask web server]
    B --> C[start_scheduler]
    C --> D[run_update_cycle<br/>immediately, then every 12h]
    D --> E[RSSFetcher<br/>primary, free]
    D --> F[NewsFetcher<br/>Brave Search, quota-limited]
    E --> G[Dedupe by URL<br/>RSS wins collisions]
    F --> G
    G --> H[storage.merge_news<br/>dedupe + caps]
    H --> I[prune_articles<br/>remove >7 days old]
    I --> J[(news_data.json)]
    J --> K[Web UI<br/>Flask + htmx templates]
    K -->|user clicks Summarize| L[scraper.py<br/>extract article text]
    L --> M[openrouter_client.py<br/>AI summary via OpenRouter]
    M --> J
```

## Key files

| File | Role |
|------|------|
| `main.py` | CLI entry point, starts the Flask web app |
| `app.py` | Flask routes (page, `/api/news`, `/api/update`, `/api/summarize`, htmx partials) |
| `scheduler.py` | Background APScheduler job + `run_update_cycle()` pipeline |
| `rss_fetcher.py` | Primary source: parallel RSS feeds (Malaysia + global) |
| `fetcher.py` | Supplementary source: Brave Search News API |
| `storage.py` | JSON persistence, merge/dedupe, caps, pruning |
| `scraper.py` | Extracts full article text for summarization |
| `openrouter_client.py` | AI summaries via OpenRouter |
| `models.py` | `NewsArticle` dataclass |
| `config.py` | Settings from `.env` (API keys, intervals, caps, feeds) |

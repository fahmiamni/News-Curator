"""Configuration settings for News Curator app."""
import os
from dotenv import load_dotenv

load_dotenv()

BRAVE_API_KEY = os.getenv("BRAVE_API_KEY")
BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/news/search"

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = "openai/gpt-oss-120b"

FETCH_INTERVAL_HOURS = float(os.getenv("FETCH_INTERVAL_HOURS", "12"))
FETCH_COOLDOWN_MINUTES = int(os.getenv("FETCH_COOLDOWN_MINUTES", "5"))
MAX_ARTICLE_AGE_DAYS = int(os.getenv("MAX_ARTICLE_AGE_DAYS", "7"))
MAX_PER_SOURCE = int(os.getenv("MAX_PER_SOURCE", "4"))
MAX_PER_CATEGORY = int(os.getenv("MAX_PER_CATEGORY", "12"))
RSS_MAX_PER_FEED = int(os.getenv("RSS_MAX_PER_FEED", "10"))
DATA_FILE = "news_data.json"

RSS_FEEDS = {
    "local": [
        # Native RSS feeds (verified working)
        {"name": "Malay Mail", "url": "https://www.malaymail.com/feed/rss", "publisher": "Malay Mail"},
        {"name": "FMT", "url": "https://www.freemalaysiatoday.com/feed/", "publisher": "Free Malaysia Today"},
        # Google News site-scoped feeds for publishers without native RSS
        {"name": "The Star", "url": "https://news.google.com/rss/search?q=site:thestar.com.my+when:2d&hl=en-MY&gl=MY&ceid=MY:en", "publisher": "The Star"},
        {"name": "NST", "url": "https://news.google.com/rss/search?q=site:nst.com.my+when:2d&hl=en-MY&gl=MY&ceid=MY:en", "publisher": "New Straits Times"},
        {"name": "Bernama", "url": "https://news.google.com/rss/search?q=site:bernama.com+when:2d&hl=en-MY&gl=MY&ceid=MY:en", "publisher": "Bernama"},
        {"name": "Malaysiakini", "url": "https://news.google.com/rss/search?q=site:malaysiakini.com+when:2d&hl=en-MY&gl=MY&ceid=MY:en", "publisher": "Malaysiakini"},
        {"name": "The Edge", "url": "https://news.google.com/rss/search?q=site:theedgemarkets.com+when:2d&hl=en-MY&gl=MY&ceid=MY:en", "publisher": "The Edge Markets"},
        {"name": "Astro Awani", "url": "https://news.google.com/rss/search?q=site:astroawani.com+when:2d&hl=en-MY&gl=MY&ceid=MY:en", "publisher": "Astro Awani"},
        # General Malaysia top stories
        {"name": "Google News MY", "url": "https://news.google.com/rss?hl=en-MY&gl=MY&ceid=MY:en", "publisher": None},
    ],
    "global": [
        {"name": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml", "publisher": "BBC"},
        {"name": "Al Jazeera", "url": "https://www.aljazeera.com/xml/rss/all.xml", "publisher": "Al Jazeera"},
        {"name": "Google News World", "url": "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en", "publisher": None},
    ],
}

CATEGORIES = [
    "Politics", "Crime", "Economy", "Sports",
    "Entertainment", "Technology", "Health", "Education",
    "Environment", "International", "Other"
]

MALAYSIA_STATES = [
    "Johor", "Kedah", "Kelantan", "Melaka", "Negeri Sembilan",
    "Pahang", "Perak", "Perlis", "Pulau Pinang", "Sabah",
    "Sarawak", "Selangor", "Terengganu", "Kuala Lumpur",
    "Putrajaya", "Labuan"
]

LOCAL_SEARCH_QUERIES = [
    "Malaysia news today",
    "Malaysia politics economy",
    "Kuala Lumpur Selangor news",
]

GLOBAL_SEARCH_QUERIES = [
    "World news today",
    "International politics economy",
    "World technology sports",
]
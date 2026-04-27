BOT_NAME = "cc_scraper"

SPIDER_MODULES = ["cc_scraper.spiders"]
NEWSPIDER_MODULE = "cc_scraper.spiders"

ADDONS = {}
EXTENSIONS = {
    "cc_scraper.extensions.progress.ProgressExtension": 500,
}


def should_abort_request(request):
    return getattr(request, "resource_type", "") in {"image", "font", "media"}


ROBOTSTXT_OBEY = True
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/135.0.0.0 Safari/537.36"
)

CONCURRENT_REQUESTS = 2
CONCURRENT_REQUESTS_PER_DOMAIN = 1
DOWNLOAD_DELAY = 1
RANDOMIZE_DOWNLOAD_DELAY = True
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 1
AUTOTHROTTLE_MAX_DELAY = 10
AUTOTHROTTLE_TARGET_CONCURRENCY = 1.0
RETRY_ENABLED = True
RETRY_TIMES = 2
RETRY_HTTP_CODES = [403, 408, 429, 500, 502, 503, 504, 522, 524]

FEED_EXPORT_ENCODING = "utf-8"
FEED_EXPORT_FIELDS = [
    "part_number",
    "variant_of",
    "category_path",
    "model_bucket",
    "name",
    "description",
    "price",
    "msrp",
    "url",
]

TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"

DOWNLOAD_HANDLERS = {
    "https": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
}

PLAYWRIGHT_BROWSER_TYPE = "chromium"
PLAYWRIGHT_DEFAULT_NAVIGATION_TIMEOUT = 45 * 1000
PLAYWRIGHT_LAUNCH_OPTIONS = {
    "headless": False,
}
PLAYWRIGHT_CONTEXTS = {
    "default": {
        "viewport": {"width": 1440, "height": 900},
    },
}
PLAYWRIGHT_ABORT_REQUEST = should_abort_request

PROGRESS_ENABLED = True
PROGRESS_FILE = "crawl_progress.json"
PROGRESS_EVERY_SECONDS = 30

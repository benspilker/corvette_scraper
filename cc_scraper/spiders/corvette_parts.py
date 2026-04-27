import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urldefrag, urlparse, urlunparse

import scrapy
from scrapy import signals
from scrapy.exceptions import CloseSpider
from scrapy.http import Response
from scrapy_playwright.page import PageMethod

from cc_scraper.items import CorvettePartItem


class CorvettePartsSpider(scrapy.Spider):
    name = "corvette_parts"
    allowed_domains = ["corvettecentral.com", "www.corvettecentral.com"]

    base_seed_urls = [
        "https://www.corvettecentral.com/sitemap.xml",
        "https://www.corvettecentral.com/",
    ]

    keep_query_keys = {"p", "page"}
    deny_path_fragments = (
        "/checkout",
        "/customer",
        "/wishlist",
        "/contacts",
        "/newsletter",
        "/review",
        "/sendfriend",
        "/search",
        "/catalogsearch",
        "/instantsearchplus",
        "/account",
        "/login",
        "/register",
    )
    deny_extensions = (
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        ".svg",
        ".pdf",
        ".zip",
        ".css",
        ".js",
        ".ico",
        ".woff",
        ".woff2",
        ".ttf",
    )

    product_link_selectors = (
        "a.product-item-link::attr(href)",
        ".product-item-name a::attr(href)",
        ".products-grid a::attr(href)",
        ".product-items a::attr(href)",
    )
    listing_link_selectors = (
        "a.action.next::attr(href)",
        "li.pages-item-next a::attr(href)",
        "a[rel='next']::attr(href)",
        ".pages a.page::attr(href)",
        ".toolbar .pages a::attr(href)",
        ".breadcrumbs a::attr(href)",
        ".filter-options a::attr(href)",
    )
    nav_container_selectors = (
        ".sections.nav-sections a",
        ".navigation a",
        "nav a",
        "header a",
    )
    nav_text_markers = (
        "c1",
        "c2",
        "c3",
        "c4",
        "c5",
        "c6",
        "c7",
        "c8",
        "accessor",
        "paragon",
        "apparel",
    )
    cookie_button_selectors = (
        "#CybotCookiebotDialogBodyButtonAccept",
        "button#onetrust-accept-btn-handler",
        "button[data-testid*='accept']",
        "button[class*='accept']",
        "a[class*='accept']",
    )
    cookie_button_text_markers = (
        "allow all cookies",
        "accept all",
        "accept cookies",
        "accept",
        "i agree",
    )
    cookie_overlay_selectors = (
        "#attentive_overlay",
        "iframe#attentive_creative",
        ".modal-backdrop",
        ".cookie-banner",
        ".ch2-cookie-banner",
        "#CybotCookiebotDialog",
        "#onetrust-banner-sdk",
    )

    part_number_re = re.compile(r"\bPart\s*#\s*([A-Za-z0-9-]+)\b", re.IGNORECASE)
    product_url_re = re.compile(r"-\d{5,8}(?:\.html)?$", re.IGNORECASE)
    sku_json_re = re.compile(r'["\']sku["\']\s*:\s*["\']([^"\']+)["\']', re.IGNORECASE)
    part_token_re = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{1,39}$")

    @classmethod
    def from_crawler(cls, crawler, *args, **kwargs):
        spider = super().from_crawler(crawler, *args, **kwargs)
        crawler.signals.connect(spider._on_spider_closed, signal=signals.spider_closed)
        return spider

    def __init__(
        self,
        max_listing_pages: str = "200000",
        sitemap_schedule_all: str = "true",
        extract_variant_skus: str = "true",
        follow_all_links: str = "false",
        seed_file: str = "",
        seed_only: str = "false",
        audit_missing_file: str = "audit_missing_part_urls.csv",
        audit_summary_file: str = "audit_summary.json",
        start_url: str | None = None,
        *args: Any,
        **kwargs: Any,
    ):
        super().__init__(*args, **kwargs)
        self.max_listing_pages = max(1, int(max_listing_pages))
        self.sitemap_schedule_all = str(sitemap_schedule_all).strip().lower() not in {"0", "false", "no"}
        self.extract_variant_skus = str(extract_variant_skus).strip().lower() not in {"0", "false", "no"}
        self.playwright_requests = 0
        self.follow_all_links = str(follow_all_links).strip().lower() not in {"0", "false", "no"}
        self.seed_only = str(seed_only).strip().lower() in {"1", "true", "yes", "y"}
        self.audit_missing_file = audit_missing_file
        self.audit_summary_file = audit_summary_file
        self.seen_listing_urls: set[str] = set()
        self.seen_product_urls: set[str] = set()
        self.seen_output_keys: set[str] = set()
        self.audit_missing_rows_by_url: dict[str, dict[str, str]] = {}
        self.audit_non_product_count = 0
        self.audit_probable_product_count = 0
        self.audit_with_part_count = 0
        self.seed_urls = [*self.base_seed_urls]

        if seed_file:
            loaded_seed_urls = self._load_seed_urls_from_file(seed_file)
            if loaded_seed_urls:
                self.seed_urls = loaded_seed_urls

        if start_url:
            self.seed_urls = [start_url]

    async def start(self):
        for seed_url in self.seed_urls:
            normalized = self._normalize_url(seed_url)
            if not normalized:
                continue
            self.seen_listing_urls.add(normalized)
            callback = self.parse_product if self._looks_like_product_url(normalized) else self.parse_listing
            yield self._make_request(
                normalized,
                callback,
                priority=1000,
                extra_meta={"candidate_source": "seed_url"},
            )

    def parse_listing(self, response: Response):
        if self._is_block_page(response):
            raise CloseSpider(
                "Cloudflare blocked this crawl. Run in headed mode and manually complete verification."
            )

        if self._is_xml_sitemap(response):
            if self.seed_only:
                return
            yield from self._parse_xml_sitemap(response)
            return

        if self.seed_only and self._is_probable_product_page(response):
            self.audit_probable_product_count += 1
            items = self._extract_product_items(response)
            if not items:
                self._record_missing_part_url(response.url, reason="probable_product_page_without_part", source="seed_only")
            for item in items:
                yield from self._yield_item_once(item)
            return

        if self._is_homepage_url(response.url):
            if self.seed_only:
                return
            for nav_url in self._extract_nav_seed_links(response):
                yield from self._schedule_listing(nav_url, priority=700)

        if self._is_probable_product_page(response):
            self.audit_probable_product_count += 1
            items = self._extract_product_items(response)
            if not items:
                self._record_missing_part_url(response.url, reason="probable_product_page_without_part", source="listing")
            for item in items:
                yield from self._yield_item_once(item)

        if self.seed_only:
            return

        for selector in self.product_link_selectors:
            for href in response.css(selector).getall():
                yield from self._schedule_product(
                    response.urljoin(href),
                    priority=900,
                    source="listing_product_selector",
                )

        for href in self._extract_listing_links(response):
            normalized = self._normalize_url(response.urljoin(href))
            if not normalized:
                continue

            if self._looks_like_product_url(normalized):
                yield from self._schedule_product(normalized, priority=700, source="listing_link_heuristic")
            elif self.follow_all_links or self._looks_like_inventory_listing_url(normalized):
                yield from self._schedule_listing(normalized, priority=500)

    def _extract_listing_links(self, response: Response):
        seen: set[str] = set()
        for selector in self.listing_link_selectors:
            for href in response.css(selector).getall():
                if not href:
                    continue
                candidate = href.strip()
                if not candidate or candidate in seen:
                    continue
                seen.add(candidate)
                yield candidate

        for href in response.css("a::attr(href)").getall():
            if not href:
                continue
            candidate = href.strip()
            if not candidate or candidate in seen:
                continue
            normalized = self._normalize_url(response.urljoin(candidate))
            if not normalized:
                continue

            if self.follow_all_links or self._looks_like_product_url(normalized) or self._looks_like_inventory_listing_url(
                normalized
            ):
                seen.add(candidate)
                yield candidate

    def parse_product(self, response: Response):
        if self._is_block_page(response):
            raise CloseSpider(
                "Cloudflare blocked this crawl. Run in headed mode and manually complete verification."
            )

        if not self._is_probable_product_page(response):
            self.audit_non_product_count += 1
            if self.seed_only:
                return
            yield from self.parse_listing(response)
            return

        self.audit_probable_product_count += 1
        items = self._extract_product_items(response)
        if not items:
            source = str(response.meta.get("candidate_source", "product_request"))
            self._record_missing_part_url(response.url, reason="probable_product_page_without_part", source=source)
            return

        for item in items:
            yield from self._yield_item_once(item)

    def _yield_item_once(self, item: CorvettePartItem):
        dedupe_key = item["part_number"] or item["url"]
        if dedupe_key in self.seen_output_keys:
            return

        self.seen_output_keys.add(dedupe_key)
        self.audit_with_part_count += 1
        yield item

    def _parse_xml_sitemap(self, response: Response):
        if self.seed_only:
            return
        for loc in response.xpath("//*[local-name()='sitemap']/*[local-name()='loc']/text()").getall():
            yield from self._schedule_listing(loc, priority=650)

        for loc in response.xpath("//*[local-name()='url']/*[local-name()='loc']/text()").getall():
            normalized = self._normalize_url(loc)
            if not normalized:
                continue

            if self.sitemap_schedule_all:
                yield from self._schedule_product(normalized, priority=875, source="sitemap")
                continue

            if self._looks_like_product_url(normalized):
                yield from self._schedule_product(normalized, priority=850, source="sitemap_heuristic")
            elif self._looks_like_listing_url(normalized):
                yield from self._schedule_listing(normalized, priority=600)

    def _extract_nav_seed_links(self, response: Response):
        seen: set[str] = set()
        for selector in self.nav_container_selectors:
            for anchor in response.css(selector):
                href = anchor.attrib.get("href", "")
                normalized = self._normalize_url(response.urljoin(href))
                if not normalized or normalized in seen:
                    continue

                text = self._clean_text(" ".join(anchor.css("::text").getall())).lower()
                path = urlparse(normalized).path.lower()
                looks_like_model_path = bool(re.search(r"/c[1-8]-", path))
                looks_like_swapmeet_model_path = bool(re.search(r"/swap-meet/c[1-8]-", path))
                nav_match = (
                    any(marker in text for marker in self.nav_text_markers)
                    or looks_like_model_path
                    or looks_like_swapmeet_model_path
                    or "/accessory" in path
                    or "/paragon" in path
                    or "/apparel" in path
                )
                if not nav_match:
                    continue

                seen.add(normalized)
                yield normalized

    def _schedule_listing(self, url: str, priority: int = 0):
        normalized = self._normalize_url(url)
        if not normalized or not self._looks_like_listing_url(normalized):
            return
        if normalized in self.seen_listing_urls:
            return
        if len(self.seen_listing_urls) >= self.max_listing_pages:
            return

        self.seen_listing_urls.add(normalized)
        yield self._make_request(normalized, self.parse_listing, priority=priority)

    def _schedule_product(self, url: str, priority: int = 0, source: str = "unknown"):
        normalized = self._normalize_url(url)
        if not normalized or not self._is_allowed_url(normalized):
            return
        if normalized in self.seen_product_urls:
            return

        self.seen_product_urls.add(normalized)
        yield self._make_request(
            normalized,
            self.parse_product,
            priority=priority,
            extra_meta={"candidate_source": source},
        )

    def _make_request(
        self,
        url: str,
        callback,
        priority: int = 0,
        extra_meta: dict[str, Any] | None = None,
        dont_filter: bool = False,
    ) -> scrapy.Request:
        self.playwright_requests += 1

        cookie_js = """
        () => {
            const clickSelectors = %s;
            for (const selector of clickSelectors) {
                try {
                    const element = document.querySelector(selector);
                    if (element) {
                        element.click();
                    }
                } catch (_) {
                }
            }

            const textMarkers = %s;
            const clickable = Array.from(document.querySelectorAll("button, a, [role='button']"));
            for (const node of clickable) {
                const text = (node.innerText || node.textContent || "").toLowerCase().trim();
                if (!text) {
                    continue;
                }
                if (textMarkers.some((marker) => text.includes(marker))) {
                    try {
                        node.click();
                    } catch (_) {
                    }
                }
            }

            const removeSelectors = %s;
            for (const selector of removeSelectors) {
                document.querySelectorAll(selector).forEach((node) => node.remove());
            }
        }
        """ % (
            json.dumps(self.cookie_button_selectors),
            json.dumps(self.cookie_button_text_markers),
            json.dumps(self.cookie_overlay_selectors),
        )

        page_methods = [
            PageMethod("wait_for_load_state", "domcontentloaded"),
            PageMethod("evaluate", cookie_js),
        ]
        if callback == self.parse_listing:
            # Listing grids are JS-hydrated; give product links a short window to render.
            page_methods.append(PageMethod("wait_for_timeout", 2000))
        else:
            page_methods.append(PageMethod("wait_for_timeout", 400))

        request_meta = {
            "playwright": True,
            "playwright_context": "default",
            "playwright_page_methods": page_methods,
        }
        if extra_meta:
            request_meta.update(extra_meta)

        return scrapy.Request(
            url=url,
            callback=callback,
            priority=priority,
            meta=request_meta,
            dont_filter=dont_filter,
        )

    def _extract_product_items(self, response: Response) -> list[CorvettePartItem]:
        product_data = self._extract_json_ld_product(response)
        category_path = self._extract_category_path(response)
        model_bucket = self._infer_model_bucket(url=response.url, category_path=category_path)

        name = self._clean_text(
            self._first(
                product_data.get("name"),
                response.css("h1.page-title span::text").get(),
                response.css("h1.product-name::text").get(),
                response.css("meta[property='og:title']::attr(content)").get(),
            )
        )

        part_number = self._normalize_part_number(
            self._first(
                product_data.get("sku"),
                response.css(".product.attribute.sku .value::text").get(),
                response.css(".product-info-main .sku .value::text").get(),
                response.css(".product-info-main [itemprop='sku']::attr(content)").get(),
                response.css(".product-info-main [itemprop='sku']::text").get(),
            )
        )

        description = self._clean_text(
            self._first(
                product_data.get("description"),
                self._join_text(response.css(".product.attribute.description .value *::text").getall()),
                self._join_text(response.css("#description *::text").getall()),
                self._join_text(response.css(".product.attribute.overview .value *::text").getall()),
                self._join_text(response.css("[itemprop='description']::text").getall()),
                response.css("meta[name='description']::attr(content)").get(),
            )
        )
        price, msrp = self._extract_price_fields(response=response, product_data=product_data)

        if not part_number:
            scope_text = self._join_text(response.css("main *::text, #maincontent *::text").getall())
            match = self.part_number_re.search(scope_text)
            if match:
                part_number = self._normalize_part_number(match.group(1))

        if not part_number:
            return []

        items: list[CorvettePartItem] = [
            CorvettePartItem(
                part_number=part_number,
                variant_of="",
                category_path=category_path,
                model_bucket=model_bucket,
                name=name,
                description=description,
                price=price,
                msrp=msrp,
                url=response.url,
            )
        ]
        if not self.extract_variant_skus:
            return items

        for variant_sku in self._extract_variant_skus(response, primary_part_number=part_number):
            items.append(
                CorvettePartItem(
                    part_number=variant_sku,
                    variant_of=part_number,
                    category_path=category_path,
                    model_bucket=model_bucket,
                    name=name,
                    description=description,
                    price=price,
                    msrp=msrp,
                    url=response.url,
                )
            )

        return items

    def _extract_price_fields(self, response: Response, product_data: dict[str, Any]) -> tuple[str, str]:
        json_price, json_msrp = self._extract_json_ld_prices(product_data)
        dom_price = self._normalize_price(
            self._first(
                response.css(".product-info-price [data-price-type='finalPrice'] .price::text").get(),
                response.css(".product-info-main .price-final_price .price::text").get(),
                response.css(".product-info-main .normal-price .price::text").get(),
                response.css("meta[property='product:price:amount']::attr(content)").get(),
                response.css("[itemprop='price']::attr(content)").get(),
                response.css("[itemprop='price']::text").get(),
            )
        )
        dom_msrp = self._normalize_price(
            self._first(
                response.css(".product-info-price [data-price-type='oldPrice'] .price::text").get(),
                response.css(".product-info-main .old-price .price::text").get(),
                response.css(".product-info-main .msrp .price::text").get(),
                response.css(".price-box .old-price .price::text").get(),
                response.css(".product-info-price [data-price-type='oldPrice']::attr(data-price-amount)").get(),
            )
        )

        price = self._clean_text(self._first(json_price, dom_price))
        msrp = self._clean_text(self._first(dom_msrp, json_msrp))
        if price and msrp:
            price_num = self._price_to_number(price)
            msrp_num = self._price_to_number(msrp)
            if price_num is not None and msrp_num is not None and msrp_num <= price_num:
                msrp = ""
        return price, msrp

    def _extract_json_ld_prices(self, product_data: dict[str, Any]) -> tuple[str, str]:
        offers = product_data.get("offers")
        if not offers:
            return "", ""

        offer_list: list[dict[str, Any]]
        if isinstance(offers, dict):
            offer_list = [offers]
        elif isinstance(offers, list):
            offer_list = [offer for offer in offers if isinstance(offer, dict)]
        else:
            offer_list = []

        numeric_prices: list[float] = []
        for offer in offer_list:
            price_token = self._normalize_price(
                self._first(
                    offer.get("price"),
                    offer.get("lowPrice"),
                    (offer.get("priceSpecification") or {}).get("price")
                    if isinstance(offer.get("priceSpecification"), dict)
                    else "",
                )
            )
            value = self._price_to_number(price_token)
            if value is not None:
                numeric_prices.append(value)

        if not numeric_prices:
            return "", ""

        min_price = min(numeric_prices)
        max_price = max(numeric_prices)
        price = self._normalize_price(min_price)
        msrp = self._normalize_price(max_price) if max_price > min_price else ""
        return price, msrp

    def _extract_json_ld_product(self, response: Response) -> dict[str, Any]:
        for raw_block in response.xpath("//script[@type='application/ld+json']/text()").getall():
            if not raw_block:
                continue
            raw_block = raw_block.strip()
            if not raw_block:
                continue

            try:
                payload = json.loads(raw_block)
            except json.JSONDecodeError:
                continue

            for obj in self._walk_json(payload):
                if not isinstance(obj, dict):
                    continue

                obj_type = obj.get("@type")
                if isinstance(obj_type, list):
                    type_values = [str(v).lower() for v in obj_type]
                else:
                    type_values = [str(obj_type).lower()]

                if "product" in type_values:
                    return obj

        return {}

    def _extract_category_path(self, response: Response) -> str:
        candidates = [
            response.css(".breadcrumbs li *::text").getall(),
            response.css("nav[aria-label='breadcrumb'] li *::text").getall(),
            response.css(".breadcrumb li *::text").getall(),
        ]

        tokens: list[str] = []
        for values in candidates:
            cleaned = [self._clean_text(v) for v in values if self._clean_text(v)]
            if cleaned:
                tokens = cleaned
                break

        if not tokens:
            return ""

        # Remove adjacent duplicates while preserving order.
        deduped: list[str] = []
        for token in tokens:
            if deduped and deduped[-1].lower() == token.lower():
                continue
            deduped.append(token)

        return " > ".join(deduped)

    def _infer_model_bucket(self, url: str, category_path: str) -> str:
        path = urlparse(url).path.lower()
        model_match = re.search(r"/(c[1-8])-", path)
        if model_match:
            return model_match.group(1).upper()
        if "/swap-meet/" in path:
            swap_match = re.search(r"/swap-meet/(c[1-8])-", path)
            if swap_match:
                return swap_match.group(1).upper()
        if "/accessory" in path:
            return "Accessories"
        if "/paragon" in path:
            return "Paragon"
        if "/apparel" in path:
            return "Apparel"

        category_lower = category_path.lower()
        category_model_match = re.search(r"\b(c[1-8])\b", category_lower)
        if category_model_match:
            return category_model_match.group(1).upper()
        if "accessor" in category_lower:
            return "Accessories"
        if "paragon" in category_lower:
            return "Paragon"
        if "apparel" in category_lower:
            return "Apparel"
        return ""

    def _walk_json(self, value: Any):
        if isinstance(value, dict):
            yield value
            for inner in value.values():
                yield from self._walk_json(inner)
        elif isinstance(value, list):
            for inner in value:
                yield from self._walk_json(inner)

    def _normalize_url(self, url: str) -> str:
        if not url:
            return ""

        clean_url, _ = urldefrag(url.strip())
        parsed = urlparse(clean_url)
        if parsed.scheme not in {"http", "https"}:
            return ""

        netloc = parsed.netloc.lower()
        if netloc == "corvettecentral.com":
            netloc = "www.corvettecentral.com"
        if not netloc.endswith("corvettecentral.com"):
            return ""

        path = parsed.path or "/"
        if path != "/":
            path = path.rstrip("/")

        if any(path.lower().endswith(ext) for ext in self.deny_extensions):
            return ""

        query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
        kept_pairs = [(k, v) for (k, v) in query_pairs if k in self.keep_query_keys]
        query = urlencode(sorted(kept_pairs))

        return urlunparse(("https", netloc, path, "", query, ""))

    def _is_allowed_url(self, url: str) -> bool:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            return False
        if not parsed.netloc.endswith("corvettecentral.com"):
            return False
        path = parsed.path.lower()
        if any(fragment in path for fragment in self.deny_path_fragments):
            return False
        return True

    def _looks_like_listing_url(self, url: str) -> bool:
        if not self._is_allowed_url(url):
            return False
        if self._looks_like_product_url(url):
            return False

        path = urlparse(url).path.lower()
        if path in {"", "/"}:
            return True
        if path.endswith(".xml") and "sitemap" in path:
            return True
        if "/sitemap" in path:
            return True
        return True

    def _looks_like_inventory_listing_url(self, url: str) -> bool:
        if not self._looks_like_listing_url(url):
            return False

        path = urlparse(url).path.lower().rstrip("/")
        if not path:
            return True

        if re.match(r"^/c[1-8]-\d{2}-\d{2}(/|$)", path):
            return True
        if path.startswith("/swap-meet"):
            return True
        if path.startswith("/accessory"):
            return True
        if path.startswith("/paragoncorvette"):
            return True
        if path.startswith("/apparel"):
            return True
        if path.startswith("/sitemap"):
            return True
        return False

    def _looks_like_product_url(self, url: str) -> bool:
        path = urlparse(url).path.lower()
        return "-details" in path or "/product/" in path or bool(self.product_url_re.search(path))

    @staticmethod
    def _is_homepage_url(url: str) -> bool:
        parsed = urlparse(url)
        return parsed.netloc.endswith("corvettecentral.com") and (parsed.path in {"", "/"})

    def _is_probable_product_page(self, response: Response) -> bool:
        body_class = (response.css("body::attr(class)").get() or "").lower()
        if "catalog-category-view" in body_class and "catalog-product-view" not in body_class:
            return False
        if "catalog-product-view" in body_class:
            return True

        if self._looks_like_product_url(response.url):
            return True
        if response.css(".product-info-main .product.attribute.sku .value, .product-info-main [itemprop='sku']").get():
            return True
        if response.css("form#product_addtocart_form, #product-addtocart-button").get():
            return True
        if "add to cart" in response.text.lower() and "part #" in response.text.lower():
            return True
        return False

    def _is_block_page(self, response: Response) -> bool:
        page_start = response.text[:10000].lower()
        return (
            "attention required! | cloudflare" in page_start
            or "sorry, you have been blocked" in page_start
            or "/cdn-cgi/challenge-platform/" in page_start
        )

    def _is_xml_sitemap(self, response: Response) -> bool:
        content_type = response.headers.get("Content-Type", b"").decode("latin-1").lower()
        body_start = response.text[:500].lstrip().lower()
        return (
            "xml" in content_type
            or body_start.startswith("<?xml")
            or "<urlset" in body_start
            or "<sitemapindex" in body_start
        )

    def _extract_variant_skus(self, response: Response, primary_part_number: str) -> list[str]:
        candidates: set[str] = set()

        direct_sku_values = response.css(
            ".product-info-main [data-product-sku]::attr(data-product-sku), "
            ".product-info-main [itemprop='sku']::attr(content), "
            ".product-info-main [itemprop='sku']::text"
        ).getall()
        for raw_value in direct_sku_values:
            normalized = self._normalize_part_number(raw_value)
            if normalized and normalized != primary_part_number:
                candidates.add(normalized)

        for script_text in response.xpath("//script/text()").getall():
            if len(candidates) >= 40:
                break
            lowered = script_text.lower()
            if "sku" not in lowered:
                continue
            if not any(marker in lowered for marker in ("spconfig", "jsonconfig", "configurable", "product")):
                continue
            for raw_match in self.sku_json_re.findall(script_text):
                normalized = self._normalize_part_number(raw_match)
                if not normalized or normalized == primary_part_number:
                    continue
                candidates.add(normalized)
                if len(candidates) >= 40:
                    break

        return sorted(candidates)

    def _load_seed_urls_from_file(self, seed_file: str) -> list[str]:
        path = Path(seed_file)
        if not path.exists():
            self.logger.warning("Seed file not found: %s", seed_file)
            return []

        seen: set[str] = set()
        seed_urls: list[str] = []
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            normalized = self._normalize_url(raw_line.strip())
            if not normalized:
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            seed_urls.append(normalized)
        return seed_urls

    def _normalize_part_number(self, value: Any) -> str:
        cleaned = self._clean_text(value)
        if not cleaned:
            return ""
        cleaned = re.sub(r"(?i)^part\s*#\s*", "", cleaned).strip()
        cleaned = cleaned.strip(".,:;")
        if not self._is_plausible_part_number(cleaned):
            return ""
        return cleaned

    def _is_plausible_part_number(self, token: str) -> bool:
        if not token:
            return False
        if not self.part_token_re.match(token):
            return False
        if not re.search(r"\d", token):
            return False
        if re.fullmatch(r"\d{4}-\d{4}", token):
            return False
        if token.lower() in {"sku", "part", "number", "product", "none", "null", "false", "true"}:
            return False
        return True

    def _normalize_price(self, value: Any) -> str:
        token = self._clean_text(value)
        if not token:
            return ""
        normalized = token.replace(",", "")
        match = re.search(r"\d+(?:\.\d+)?", normalized)
        if not match:
            return ""
        try:
            number = float(match.group(0))
        except ValueError:
            return ""
        if number.is_integer():
            return str(int(number))
        return f"{number:.2f}".rstrip("0").rstrip(".")

    def _price_to_number(self, value: Any) -> float | None:
        token = self._normalize_price(value)
        if not token:
            return None
        try:
            return float(token)
        except ValueError:
            return None

    def _record_missing_part_url(self, url: str, reason: str, source: str) -> None:
        if url in self.audit_missing_rows_by_url:
            return
        self.audit_missing_rows_by_url[url] = {
            "url": url,
            "reason": reason,
            "source": source,
        }

    def _on_spider_closed(self, spider, reason: str):
        self._write_missing_audit_file()
        self._write_summary_file(reason=reason)

    def _write_missing_audit_file(self) -> None:
        audit_path = Path(self.audit_missing_file)
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        rows = sorted(self.audit_missing_rows_by_url.values(), key=lambda row: row["url"])
        with audit_path.open("w", newline="", encoding="utf-8") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=["url", "reason", "source"])
            writer.writeheader()
            writer.writerows(rows)

    def _write_summary_file(self, reason: str) -> None:
        summary_path = Path(self.audit_summary_file)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "finished_at_utc": datetime.now(timezone.utc).isoformat(),
            "finish_reason": reason,
            "request_engine": "playwright",
            "playwright_requests": self.playwright_requests,
            "listing_urls_seen": len(self.seen_listing_urls),
            "product_candidate_urls_seen": len(self.seen_product_urls),
            "probable_product_pages_seen": self.audit_probable_product_count,
            "non_product_candidate_pages_seen": self.audit_non_product_count,
            "items_emitted": self.audit_with_part_count,
            "unique_output_keys": len(self.seen_output_keys),
            "missing_part_urls": len(self.audit_missing_rows_by_url),
        }
        summary_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    @staticmethod
    def _clean_text(value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            value = str(value)
        return re.sub(r"\s+", " ", value).strip()

    @staticmethod
    def _first(*values: Any) -> Any:
        for value in values:
            if value is None:
                continue
            if isinstance(value, str) and value.strip():
                return value
            if isinstance(value, (int, float)):
                return value
        return ""

    @staticmethod
    def _join_text(values: list[str]) -> str:
        return " ".join(v.strip() for v in values if v and v.strip())

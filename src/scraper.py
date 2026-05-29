from __future__ import annotations

import json
import logging
import random
import re
import time
from decimal import Decimal
from typing import Callable, Optional
from urllib.parse import urlparse

from playwright.sync_api import (
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from src.models import ProductData

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
]

MAX_RETRIES = 3
DELAY_MIN_SEC = 2.0
DELAY_MAX_SEC = 5.0
NM_PATTERN = re.compile(r"/catalog/(\d+)/", re.I)
PRICE_PATTERN = re.compile(r"[\d\s\u00a0]+(?:[.,]\d+)?")
OUT_OF_STOCK_MARKERS = (
    "нет в наличии",
    "распродано",
    "недоступен",
    "закончился",
    "out of stock",
)


def extract_nm(url: str) -> Optional[str]:
    match = NM_PATTERN.search(url)
    return match.group(1) if match else None


def _random_delay() -> None:
    time.sleep(random.uniform(DELAY_MIN_SEC, DELAY_MAX_SEC))


def _pick_user_agent() -> str:
    return random.choice(USER_AGENTS)


def _parse_price_text(text: str) -> Optional[Decimal]:
    if not text:
        return None
    match = PRICE_PATTERN.search(text.replace("\u00a0", " "))
    if not match:
        return None
    raw = match.group(0).replace(" ", "").replace("\u00a0", "").replace(",", ".")
    try:
        return Decimal(raw)
    except Exception:
        return None


def _kopecks_to_rub(value: int | float) -> Decimal:
    return Decimal(str(value)) / Decimal(100)


def parse_product_html(html: str, url: str) -> ProductData:
    """Parse product data from saved HTML (used in tests and offline parsing)."""
    nm = extract_nm(url) or "0"
    title = _extract_title_from_html(html)
    current, original = _extract_prices_from_html(html)
    rating, reviews = _extract_rating_from_html(html)
    in_stock = _detect_in_stock(html, current)

    api_data = _extract_api_payload_from_html(html, nm)
    if api_data:
        title = api_data.get("title") or title
        current = api_data.get("current_price") or current
        original = api_data.get("original_price") or original
        rating = api_data.get("rating") if api_data.get("rating") is not None else rating
        reviews = (
            api_data.get("reviews_count")
            if api_data.get("reviews_count") is not None
            else reviews
        )
        in_stock = api_data.get("in_stock", in_stock)

    return ProductData(
        url=url,
        title=title or "Без названия",
        current_price=current,
        original_price=original,
        in_stock=in_stock,
        rating=rating,
        reviews_count=reviews,
    )


def _extract_title_from_html(html: str) -> str:
    patterns = [
        r'<h1[^>]*class="[^"]*product-page__title[^"]*"[^>]*>(.*?)</h1>',
        r"<h1[^>]*>(.*?)</h1>",
        r'"imt_name"\s*:\s*"([^"]+)"',
        r'"name"\s*:\s*"([^"]+)"',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, re.I | re.S)
        if match:
            return _clean_text(match.group(1))
    return ""


def _extract_prices_from_html(html: str) -> tuple[Optional[Decimal], Optional[Decimal]]:
    selectors = [
        (r'class="[^"]*price-block__final-price[^"]*"[^>]*>([^<]+)<', "current"),
        (r'class="[^"]*price-block__old-price[^"]*"[^>]*>([^<]+)<', "original"),
        (r'class="[^"]*price-block__wallet-price[^"]*"[^>]*>([^<]+)<', "current"),
    ]
    current: Optional[Decimal] = None
    original: Optional[Decimal] = None
    for pattern, kind in selectors:
        match = re.search(pattern, html, re.I)
        if not match:
            continue
        price = _parse_price_text(match.group(1))
        if price is None:
            continue
        if kind == "current" and current is None:
            current = price
        elif kind == "original" and original is None:
            original = price
    if current is None:
        match = re.search(r'"salePriceU"\s*:\s*(\d+)', html)
        if match:
            current = _kopecks_to_rub(int(match.group(1)))
    if original is None:
        match = re.search(r'"priceU"\s*:\s*(\d+)', html)
        if match:
            original = _kopecks_to_rub(int(match.group(1)))
    return current, original


def _extract_rating_from_html(html: str) -> tuple[Optional[float], Optional[int]]:
    rating_match = re.search(
        r'class="[^"]*product-review__rating[^"]*"[^>]*>[\s\S]*?(\d+[.,]\d+)',
        html,
        re.I,
    )
    rating: Optional[float] = None
    if rating_match:
        rating = float(rating_match.group(1).replace(",", "."))
    else:
        m = re.search(r'"rating"\s*:\s*([\d.]+)', html)
        if m:
            rating = float(m.group(1))

    reviews: Optional[int] = None
    reviews_match = re.search(
        r'class="[^"]*product-review__count-review[^"]*"[^>]*>\s*(\d+)',
        html,
        re.I,
    )
    if reviews_match:
        reviews = int(reviews_match.group(1))
    else:
        m = re.search(r'"feedbacks"\s*:\s*(\d+)', html)
        if m:
            reviews = int(m.group(1))
    return rating, reviews


def _detect_in_stock(html: str, current_price: Optional[Decimal]) -> bool:
    lower = html.lower()
    if any(marker in lower for marker in OUT_OF_STOCK_MARKERS):
        return False
    if re.search(r'class="[^"]*sold-out[^"]*"', html, re.I):
        return False
    if re.search(r'"stocks"\s*:\s*\[\s*\]', html):
        return False
    return current_price is not None


def _extract_api_payload_from_html(html: str, nm: str) -> dict:
    """Try to read embedded WB product JSON from page scripts."""
    result: dict = {}
    for script_match in re.finditer(
        r"<script[^>]*>([\s\S]*?)</script>", html, re.I
    ):
        script = script_match.group(1)
        if nm not in script and "salePriceU" not in script and "products" not in script:
            continue
        for obj in _iter_json_objects(script):
            parsed = _normalize_api_product(obj, nm)
            if parsed:
                result.update(parsed)
    return result


def _iter_json_objects(text: str):
    for match in re.finditer(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", text):
        chunk = match.group(0)
        try:
            yield json.loads(chunk)
        except json.JSONDecodeError:
            continue
    try:
        if text.strip().startswith("{"):
            yield json.loads(text)
    except json.JSONDecodeError:
        pass


def _normalize_api_product(data: dict, nm: str) -> dict:
    products = data.get("data", {}).get("products") if isinstance(data.get("data"), dict) else None
    if not products and "products" in data:
        products = data["products"]
    product = None
    if isinstance(products, list) and products:
        product = next((p for p in products if str(p.get("id")) == nm), products[0])
    elif isinstance(data, dict) and str(data.get("id")) == nm:
        product = data
    elif "salePriceU" in data or "priceU" in data:
        product = data

    if not product:
        return {}

    title = product.get("name") or product.get("imt_name") or ""
    sizes = product.get("sizes") or []
    sale_u = product.get("salePriceU")
    price_u = product.get("priceU")
    if sizes and isinstance(sizes[0], dict):
        price_info = sizes[0].get("price") or {}
        sale_u = sale_u or price_info.get("product")
        price_u = price_u or price_info.get("basic")
    current = _kopecks_to_rub(sale_u) if sale_u else None
    original = _kopecks_to_rub(price_u) if price_u else None
    stocks = product.get("stocks") or sizes[0].get("stocks") if sizes else []
    in_stock = bool(stocks) if stocks is not None else current is not None
    return {
        "title": title,
        "current_price": current,
        "original_price": original,
        "rating": product.get("reviewRating") or product.get("rating"),
        "reviews_count": product.get("feedbacks"),
        "in_stock": in_stock,
    }


def _clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", "", value)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _parse_from_page(page: Page, url: str) -> ProductData:
    html = page.content()
    product = parse_product_html(html, url)

    if product.current_price is None and product.in_stock:
        api_product = _fetch_via_browser_api(page, url)
        if api_product.current_price is not None or not api_product.in_stock:
            return api_product
    return product


def _fetch_via_browser_api(page: Page, url: str) -> ProductData:
    nm = extract_nm(url)
    if not nm:
        return ProductData(url=url, title="", in_stock=False)

    api_url = (
        f"https://card.wb.ru/cards/v2/detail"
        f"?appType=1&curr=rub&dest=-1255987&spp=30&nm={nm}"
    )
    try:
        response = page.context.request.get(api_url, timeout=15000)
        if not response.ok:
            logger.warning("WB API returned %s", response.status, extra={"structured": True, "nm": nm})
            return ProductData(url=url, title="", in_stock=False)
        data = response.json()
        products = data.get("data", {}).get("products", [])
        if not products:
            return ProductData(url=url, title="", in_stock=False)
        p = products[0]
        sizes = p.get("sizes") or []
        price_info = sizes[0].get("price", {}) if sizes else {}
        sale_u = price_info.get("product") or p.get("salePriceU")
        basic_u = price_info.get("basic") or p.get("priceU")
        stocks = sizes[0].get("stocks", []) if sizes else p.get("stocks", [])
        return ProductData(
            url=url,
            title=p.get("name", ""),
            current_price=_kopecks_to_rub(sale_u) if sale_u else None,
            original_price=_kopecks_to_rub(basic_u) if basic_u else None,
            in_stock=bool(stocks),
            rating=float(p["reviewRating"]) if p.get("reviewRating") else None,
            reviews_count=int(p["feedbacks"]) if p.get("feedbacks") is not None else None,
        )
    except Exception as exc:
        logger.warning("WB API fallback failed: %s", exc, extra={"structured": True, "nm": nm})
        return ProductData(url=url, title="", in_stock=False)


def _is_network_error(exc: BaseException) -> bool:
    if isinstance(exc, (PlaywrightTimeoutError, PlaywrightError)):
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in ("net::", "timeout", "connection", "network", "econnreset")
    )


class WildberriesScraper:
    """Playwright-based Wildberries product card scraper."""

    def __init__(
        self,
        *,
        headless: bool = True,
        delay_between: Callable[[], None] = _random_delay,
    ) -> None:
        self.headless = headless
        self.delay_between = delay_between

    def scrape(self, url: str) -> ProductData:
        last_error: BaseException | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                return self._scrape_once(url, attempt)
            except Exception as exc:
                last_error = exc
                if not _is_network_error(exc) or attempt >= MAX_RETRIES:
                    raise
                logger.warning(
                    "Network error (attempt %s/%s): %s",
                    attempt,
                    MAX_RETRIES,
                    exc,
                    extra={"structured": True, "url": url, "attempt": attempt},
                )
                _random_delay()
        raise RuntimeError(f"Failed to scrape {url}") from last_error

    def _scrape_once(self, url: str, attempt: int) -> ProductData:
        user_agent = _pick_user_agent()
        logger.info(
            "Scraping %s (attempt %s)",
            url,
            attempt,
            extra={"structured": True, "url": url, "attempt": attempt},
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=self.headless)
            try:
                context = browser.new_context(
                    user_agent=user_agent,
                    locale="ru-RU",
                    viewport={"width": 1366, "height": 900},
                )
                page = context.new_page()
                page.set_default_timeout(30000)
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_timeout(2000)
                product = _parse_from_page(page, url)
                if not product.in_stock:
                    product.current_price = None
                logger.info(
                    "Parsed: %s",
                    product.title,
                    extra={
                        "structured": True,
                        "url": url,
                        "title": product.title,
                        "nm": extract_nm(url),
                    },
                )
                return product
            finally:
                browser.close()

    def scrape_many(self, urls: list[str]) -> list[ProductData]:
        results: list[ProductData] = []
        for i, url in enumerate(urls):
            if i > 0:
                self.delay_between()
            results.append(self.scrape(url))
        return results


def scrape_url(url: str, *, headless: bool = True) -> ProductData:
    """Convenience function for single URL."""
    if not urlparse(url).scheme:
        raise ValueError(f"Invalid URL: {url}")
    return WildberriesScraper(headless=headless).scrape(url)

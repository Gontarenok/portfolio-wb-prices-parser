from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from src.models import ProductData, SheetRow
from src.scraper import (
    extract_nm,
    parse_product_html,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "wb_card.html"
TEST_URL = "https://www.wildberries.ru/catalog/202925589/detail.aspx"


@pytest.fixture
def wb_html() -> str:
    return FIXTURE_PATH.read_text(encoding="utf-8")


def test_extract_nm():
    assert extract_nm(TEST_URL) == "202925589"
    assert extract_nm("https://www.wildberries.ru/catalog/999/detail.aspx") == "999"


def test_parse_product_from_fixture(wb_html: str):
    product = parse_product_html(wb_html, TEST_URL)

    assert isinstance(product, ProductData)
    assert product.title == "Смартфон TestPhone 128GB черный"
    assert product.current_price == Decimal("1299")
    assert product.original_price == Decimal("1999")
    assert product.in_stock is True
    assert product.rating == pytest.approx(4.7)
    assert product.reviews_count == 842
    assert product.discount_percent == 35


def test_parse_out_of_stock():
    html = """
    <html><body>
    <h1 class="product-page__title">Товар распродан</h1>
    <p>Нет в наличии</p>
    <span class="price-block__final-price"></span>
    </body></html>
    """
    product = parse_product_html(html, TEST_URL)
    assert product.in_stock is False
    assert product.current_price is None


def test_sheet_row_price_history():
    row = SheetRow(row_index=2, url=TEST_URL, price_history=[Decimal("1400")])
    row.append_price(Decimal("1299"))
    assert row.price_history == [Decimal("1400"), Decimal("1299")]

    row.append_price(Decimal("1299"))
    assert row.price_history == [Decimal("1400"), Decimal("1299")]

    for price in [Decimal("1200"), Decimal("1100"), Decimal("1000"), Decimal("900"), Decimal("800"), Decimal("700")]:
        row.append_price(price)
    assert len(row.price_history) == 7
    assert row.price_history[-1] == Decimal("700")


def test_sheet_row_from_cells():
    row = SheetRow.from_sheet_cells(
        3,
        TEST_URL,
        ["Old title", "1 500", "2 000", "25%", "2025-01-01 10:00:00", "1500, 1400"],
    )
    assert row.title == "Old title"
    assert row.current_price == Decimal("1500")
    assert row.original_price == Decimal("2000")
    assert row.discount_percent == 25
    assert len(row.price_history) == 2

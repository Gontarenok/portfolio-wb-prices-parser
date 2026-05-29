from decimal import Decimal

from src.models import ProductData


def test_discount_percent_none_when_no_original():
    p = ProductData(url="http://x", current_price=Decimal("100"))
    assert p.discount_percent is None


def test_discount_percent_calculated():
    p = ProductData(
        url="http://x",
        current_price=Decimal("800"),
        original_price=Decimal("1000"),
    )
    assert p.discount_percent == 20

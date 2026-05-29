from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field, computed_field


class ProductData(BaseModel):
    """Parsed Wildberries product card."""

    url: str
    title: str = ""
    current_price: Optional[Decimal] = None
    original_price: Optional[Decimal] = None
    in_stock: bool = True
    rating: Optional[float] = None
    reviews_count: Optional[int] = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def discount_percent(self) -> Optional[int]:
        if (
            self.current_price is None
            or self.original_price is None
            or self.original_price <= 0
            or self.current_price >= self.original_price
        ):
            return None
        pct = (1 - float(self.current_price) / float(self.original_price)) * 100
        return round(pct)


class SheetRow(BaseModel):
    """Row state for Google Sheets columns A–G."""

    row_index: int
    url: str
    title: str = ""
    current_price: Optional[Decimal] = None
    original_price: Optional[Decimal] = None
    discount_percent: Optional[int] = None
    last_checked: Optional[datetime] = None
    price_history: list[Decimal] = Field(default_factory=list)

    def append_price(self, price: Optional[Decimal], max_history: int = 7) -> None:
        if price is None:
            return
        history = [p for p in self.price_history if p != price]
        history.append(price)
        self.price_history = history[-max_history:]

    @classmethod
    def from_sheet_cells(
        cls,
        row_index: int,
        url: str,
        cells: list[str],
    ) -> SheetRow:
        """Parse existing row (B–G) when updating history."""
        title = cells[0] if len(cells) > 0 else ""
        current = _parse_decimal(cells[1]) if len(cells) > 1 else None
        original = _parse_decimal(cells[2]) if len(cells) > 2 else None
        discount = _parse_int(cells[3]) if len(cells) > 3 else None
        last_checked = _parse_datetime(cells[4]) if len(cells) > 4 else None
        history_raw = cells[5] if len(cells) > 5 else ""
        history = _parse_price_history(history_raw)
        return cls(
            row_index=row_index,
            url=url,
            title=title,
            current_price=current,
            original_price=original,
            discount_percent=discount,
            last_checked=last_checked,
            price_history=history,
        )


def _parse_decimal(value: str) -> Optional[Decimal]:
    if not value or not str(value).strip():
        return None
    cleaned = (
        str(value)
        .replace("\u00a0", "")
        .replace(" ", "")
        .replace("₽", "")
        .replace(",", ".")
    )
    try:
        return Decimal(cleaned)
    except Exception:
        return None


def _parse_int(value: str) -> Optional[int]:
    if not value or not str(value).strip():
        return None
    cleaned = str(value).replace("%", "").strip()
    try:
        return int(float(cleaned))
    except Exception:
        return None


def _parse_datetime(value: str) -> Optional[datetime]:
    if not value or not str(value).strip():
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M"):
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            continue
    return None


def _parse_price_history(value: str) -> list[Decimal]:
    if not value or not str(value).strip():
        return []
    parts = [p.strip() for p in str(value).split(",") if p.strip()]
    result: list[Decimal] = []
    for part in parts:
        dec = _parse_decimal(part)
        if dec is not None:
            result.append(dec)
    return result[-7:]

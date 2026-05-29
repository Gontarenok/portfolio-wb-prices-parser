from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from typing import Optional

import gspread
from google.oauth2.service_account import Credentials

from src.config import Settings
from src.models import ProductData, SheetRow

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

COL_URL = 1
COL_TITLE = 2
COL_CURRENT = 3
COL_ORIGINAL = 4
COL_DISCOUNT = 5
COL_CHECKED = 6
COL_HISTORY = 7


class SheetsClient:
    """Google Sheets read/write for price monitoring."""

    def __init__(self, spreadsheet_id: str, worksheet_name: str, credentials_path: str):
        creds = Credentials.from_service_account_file(credentials_path, scopes=SCOPES)
        gc = gspread.authorize(creds)
        self._spreadsheet = gc.open_by_key(spreadsheet_id)
        self._worksheet = self._get_or_create_worksheet(worksheet_name)
        self.spreadsheet_id = spreadsheet_id
        self.worksheet_name = worksheet_name

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        sheet_id: Optional[str] = None,
        worksheet_name: Optional[str] = None,
    ) -> SheetsClient:
        creds_path = str(settings.require_credentials())
        sid = sheet_id or settings.sheet_id
        if not sid:
            raise ValueError("Sheet ID is required (--sheet-id or SHEET_ID env)")
        ws_name = worksheet_name or settings.worksheet_name
        return cls(sid, ws_name, creds_path)

    def _get_or_create_worksheet(self, name: str):
        try:
            return self._spreadsheet.worksheet(name)
        except gspread.WorksheetNotFound:
            logger.info("Creating worksheet %s", name)
            ws = self._spreadsheet.add_worksheet(title=name, rows=1000, cols=10)
            ws.update(
                "A1:G1",
                [
                    [
                        "URL",
                        "Название",
                        "Текущая цена",
                        "Цена без скидки",
                        "Скидка %",
                        "Дата проверки",
                        "История цен",
                    ]
                ],
            )
            return ws

    def read_url_rows(self) -> list[SheetRow]:
        """Read column A URLs and existing B–G data."""
        values = self._worksheet.get_all_values()
        rows: list[SheetRow] = []
        for idx, row in enumerate(values[1:], start=2):
            if not row or not row[0].strip():
                continue
            url = row[0].strip()
            if not url.startswith("http"):
                continue
            cells = row[1:7] if len(row) > 1 else []
            while len(cells) < 6:
                cells.append("")
            rows.append(SheetRow.from_sheet_cells(idx, url, cells))
        return rows

    def update_row(self, sheet_row: SheetRow, product: ProductData) -> None:
        """Write columns B–G for a single row."""
        now = datetime.now()
        sheet_row.title = product.title or sheet_row.title
        sheet_row.current_price = product.current_price
        sheet_row.original_price = product.original_price
        sheet_row.discount_percent = product.discount_percent
        sheet_row.last_checked = now
        sheet_row.append_price(product.current_price)

        values = [
            sheet_row.title,
            _format_price(sheet_row.current_price),
            _format_price(sheet_row.original_price),
            _format_discount(sheet_row.discount_percent),
            now.strftime("%Y-%m-%d %H:%M:%S"),
            _format_history(sheet_row.price_history),
        ]
        cell_range = f"B{sheet_row.row_index}:G{sheet_row.row_index}"
        self._worksheet.update(cell_range, [values], value_input_option="USER_ENTERED")
        logger.info(
            "Updated row %s: %s",
            sheet_row.row_index,
            product.title,
            extra={
                "structured": True,
                "row": sheet_row.row_index,
                "sheet_id": self.spreadsheet_id,
                "title": product.title,
            },
        )

    def sync_products(self, products: list[tuple[SheetRow, ProductData]]) -> None:
        for sheet_row, product in products:
            self.update_row(sheet_row, product)


def _format_price(value: Optional[Decimal]) -> str:
    if value is None:
        return ""
    normalized = value.quantize(Decimal("1")) if value == value.to_integral_value() else value
    return str(normalized).replace(".", ",")


def _format_discount(value: Optional[int]) -> str:
    return f"{value}%" if value is not None else ""


def _format_history(history: list[Decimal]) -> str:
    return ", ".join(_format_price(p) for p in history if p is not None)

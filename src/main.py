from __future__ import annotations

import json
import logging
import sys

import click

from src.config import Settings
from src.logging_setup import setup_logging
from src.scraper import WildberriesScraper
from src.sheets import SheetsClient

logger = logging.getLogger(__name__)


@click.group()
@click.option("--verbose", "-v", is_flag=True, help="Debug logging")
def cli(verbose: bool) -> None:
    """Wildberries price monitor CLI."""
    setup_logging(logging.DEBUG if verbose else logging.INFO)


@cli.command("scrape")
@click.option("--sheet-id", default=None, help="Google Spreadsheet ID")
@click.option("--worksheet", default=None, help='Worksheet name (default: "Цены")')
@click.option("--url", default=None, help="Single product URL (stdout JSON, no Sheets)")
@click.option("--headless/--no-headless", default=True, show_default=True)
def scrape_cmd(
    sheet_id: str | None,
    worksheet: str | None,
    url: str | None,
    headless: bool,
) -> None:
    """Scrape Wildberries prices and update Google Sheets or print one product."""
    settings = Settings.from_env()
    scraper = WildberriesScraper(headless=headless)

    if url:
        product = scraper.scrape(url)
        payload = product.model_dump(mode="json")
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if not sheet_id and not settings.sheet_id:
        raise click.UsageError("Provide --sheet-id or set SHEET_ID in environment")

    client = SheetsClient.from_settings(
        settings,
        sheet_id=sheet_id,
        worksheet_name=worksheet,
    )
    rows = client.read_url_rows()
    if not rows:
        logger.warning("No URLs found in column A")
        return

    logger.info("Found %s URLs to scrape", len(rows))
    updates: list = []
    for i, row in enumerate(rows):
        if i > 0:
            scraper.delay_between()
        try:
            product = scraper.scrape(row.url)
            updates.append((row, product))
        except Exception as exc:
            logger.error("Failed to scrape %s: %s", row.url, exc)

    if updates:
        client.sync_products(updates)
    logger.info("Done. Updated %s rows.", len(updates))


if __name__ == "__main__":
    try:
        cli()
    except Exception as exc:
        logger.exception("Fatal error: %s", exc)
        sys.exit(1)

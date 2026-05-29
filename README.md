# WB Prices Parser

Мониторинг цен на Wildberries с автоматической выгрузкой в Google Sheets.

**Стек:** Python 3.11, Playwright (sync), gspread, Pydantic, Click.

## Возможности

- Парсинг карточки товара: название, текущая и старая цена, наличие, рейтинг, число отзывов
- Запись в Google Sheets (колонки B–G) по списку URL из колонки A
- Retry до 3 раз при сетевых ошибках, случайные паузы 2–5 с, ротация User-Agent
- Структурированные логи в JSON + обычный текстовый вывод
- CI: ежедневный запуск через GitHub Actions

## Структура проекта

```
src/
  main.py       # CLI
  scraper.py    # Playwright-парсер
  sheets.py     # Google Sheets
  models.py     # Pydantic-модели
  config.py     # переменные окружения
  logging_setup.py
tests/
  fixtures/wb_card.html
  test_scraper.py
```

## Установка

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium
```

Скопируйте `.env.example` в `.env` и заполните переменные.

## Google Sheets: сервис-аккаунт

1. Откройте [Google Cloud Console](https://console.cloud.google.com/).
2. Создайте проект (или выберите существующий).
3. Включите **Google Sheets API** и **Google Drive API**.
4. **IAM & Admin → Service Accounts → Create service account**.
5. Создайте ключ **JSON** и сохраните файл (например `credentials.json`).
6. Скопируйте email сервис-аккаунта (`...@...gserviceaccount.com`).
7. Откройте вашу Google-таблицу → **Поделиться** → добавьте этот email с правом **Редактор**.
8. В `.env` укажите:
   ```
   GOOGLE_CREDENTIALS_JSON=credentials.json
   SHEET_ID=<ID из URL таблицы>
   WORKSHEET_NAME=Цены
   ```

ID таблицы — фрагмент URL между `/d/` и `/edit`:
`https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit`

## Настройка таблицы

| Колонка | Содержимое | Кто заполняет |
|---------|------------|---------------|
| A | URL товара WB | пользователь |
| B | Название | скрипт |
| C | Текущая цена | скрипт |
| D | Цена без скидки | скрипт |
| E | Скидка % | скрипт |
| F | Дата последней проверки | скрипт |
| G | История цен (до 7 значений через запятую) | скрипт |

Пример URL в колонке A:
`https://www.wildberries.ru/catalog/202925589/detail.aspx`

Первая строка может быть заголовком — скрипт пропускает строки без `http` в колонке A.

## CLI

Обновить все URL из таблицы:

```bash
python -m src.main scrape --sheet-id <ID> --worksheet "Цены"
```

Одна ссылка (JSON в stdout, без Google Sheets):

```bash
python -m src.main scrape --url "https://www.wildberries.ru/catalog/202925589/detail.aspx"
```

Подробные логи:

```bash
python -m src.main -v scrape --url "..."
```

## Тесты

```bash
pytest -v
```

Тесты парсера используют сохранённую страницу `tests/fixtures/wb_card.html` без сети.

## Логирование

- Обычные сообщения — в stderr в текстовом формате
- События с `structured=True` — дополнительно в stderr как JSON (поля `url`, `row`, `attempt` и т.д.)

## Расписание (cron)

Ежедневно в 09:00 (пример для Linux):

```cron
0 9 * * * cd /path/to/wb-prices-parser && /path/to/.venv/bin/python -m src.main scrape --sheet-id "YOUR_ID" --worksheet "Цены" >> /var/log/wb-scrape.log 2>&1
```

## GitHub Actions

В репозитории: `.github/workflows/scrape.yml` — запуск каждый день в 08:00 UTC.

Секреты репозитория:

| Secret | Описание |
|--------|----------|
| `GOOGLE_CREDENTIALS_JSON` | полное содержимое JSON-ключа |
| `SHEET_ID` | ID таблицы |

Опционально variable `WORKSHEET_NAME` (по умолчанию `Цены`).

## Ограничения

Скрипт не обходит капчу, не использует residential proxy и не парсит закрытые страницы. При блокировке WB увеличьте интервалы или запускайте реже.

## Лицензия

MIT

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    google_credentials_json: Path | None
    sheet_id: str | None
    worksheet_name: str

    @classmethod
    def from_env(cls) -> Settings:
        creds = os.getenv("GOOGLE_CREDENTIALS_JSON")
        creds_path = Path(creds).expanduser() if creds else None
        return cls(
            google_credentials_json=creds_path,
            sheet_id=os.getenv("SHEET_ID"),
            worksheet_name=os.getenv("WORKSHEET_NAME", "Цены"),
        )

    def require_credentials(self) -> Path:
        if not self.google_credentials_json:
            raise ValueError(
                "GOOGLE_CREDENTIALS_JSON is not set. "
                "Point it to your service account JSON key file."
            )
        path = self.google_credentials_json
        if not path.is_file():
            raise FileNotFoundError(f"Credentials file not found: {path}")
        return path

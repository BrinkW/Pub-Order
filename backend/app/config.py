from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    supabase_key: str
    resend_api_key: str = ""
    notification_from_email: str = ""
    # The Supabase URL the browser uses. Blank means the same as supabase_url. They differ only
    # when the API reaches Supabase on an internal address, as in docker-compose.
    supabase_public_url: str = ""

    @property
    def browser_supabase_url(self) -> str:
        return self.supabase_public_url or self.supabase_url

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)

    @property
    def email_configured(self) -> bool:
        return bool(self.resend_api_key and self.notification_from_email)


@lru_cache
def get_settings() -> Settings:
    return Settings(
        supabase_url=os.environ.get("SUPABASE_URL", "").strip(),
        supabase_key=os.environ.get("SUPABASE_KEY", "").strip(),
        resend_api_key=os.environ.get("RESEND_API_KEY", "").strip(),
        notification_from_email=os.environ.get("NOTIFICATION_FROM_EMAIL", "").strip(),
        supabase_public_url=os.environ.get("SUPABASE_PUBLIC_URL", "").strip(),
    )

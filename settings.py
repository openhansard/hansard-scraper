from datetime import date
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    database_url: str = "postgresql://user:password@localhost:5438/postgres"

    sitting_date_format_change: date = date(2015, 8, 18)

    parliament_speakers_url: str = (
        "https://www.parliament.gov.sg/history/list-of-mps-by-parliament"
    )

    hansard_search_url: str = "https://sprs.parl.gov.sg/search/searchResult"
    hansard_topic_url: str = "https://sprs.parl.gov.sg/search/getHansardTopic"
    hansard_report_url: str = "https://sprs.parl.gov.sg/search/getHansardReport/"
    hansard_download_url: str = "https://sprs.parl.gov.sg/search/search/download?value="
    select_committee_search_url: str = "https://sprs.parl.gov.sg/selectcommittee/search"
    egazette_assets_url: str = "https://assets.egazette.gov.sg"
    egazette_listing_url: str = "https://www.egazette.gov.sg/gazettes/"
    minutes_index_url: str = (
        "https://www.parliament.gov.sg/parliamentary-business/votes-and-proceedings"
    )
    minutes_media_url: str = "https://www.parliament.gov.sg/api/media"

    search_page_size: int = 20

    crawl_gap_seconds: float = Field(default=2.0, ge=2.0)
    crawl_contact: Optional[str] = None

    search_from_date: date = date(2012, 1, 1)
    search_to_date: date = date(2025, 4, 8)

    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    healthchecks_ping_url: Optional[str] = None
    healthchecks_recheck_ping_url: Optional[str] = None


settings = AppSettings()

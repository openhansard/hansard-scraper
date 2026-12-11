from typing import Optional

from pydantic import BaseModel, ConfigDict

from schemas.hansard_search_result import HansardSearchResult


class HansardSearchStatusResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    status_code: int
    waf_action: Optional[str]
    cache_status: Optional[str]
    hansard_search_results: Optional[list[HansardSearchResult]]

from typing import Optional

from pydantic import BaseModel, ConfigDict


class HansardReportStatusResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    status_code: int
    waf_action: Optional[str]
    cache_status: Optional[str]
    content: bytes

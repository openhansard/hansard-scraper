from pydantic import BaseModel, ConfigDict, RootModel


class HandKeptReportPair(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_report_id: str
    target_report_id: str
    printed_citation: str
    reason: str


class HandKeptReportPairs(RootModel[list[HandKeptReportPair]]):
    model_config = ConfigDict(frozen=True)

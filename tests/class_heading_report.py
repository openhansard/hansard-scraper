import json
from datetime import datetime
from pathlib import Path

from database.report import Report
from enums import ReportVersion
from utils.markdown_parser import get_cleaned_report_markdown

_CLASS_HEADING_FIXTURE_PATH = (
    Path(__file__).parent
    / "fixtures"
    / "heading_class_of_a_2012_budget_page_makes_a_heading_row.json"
)


def build_class_heading_report() -> tuple[Report, list[list[str]]]:
    fixture = json.loads(_CLASS_HEADING_FIXTURE_PATH.read_text())
    report = Report(
        volumeNo=24,
        parlNo=1,
        sittingNo=1,
        sittingDate=datetime(2012, 3, 5),
        sno=1,
        original_title=fixture["original_title"],
        title=fixture["title"],
        reportId="fixture",
        reportType=fixture["report_type"],
        content=fixture["html"],
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
        markdown_content=get_cleaned_report_markdown(
            fixture["html"], ReportVersion.SPRS2
        ),
    )
    return report, fixture["expected_rows"]

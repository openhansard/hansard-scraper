from database.select_committee_report import SelectCommitteeReport
from schemas.select_committee_search_response import SelectCommitteeSearchRow


def build_select_committee_report(
    select_committee_search_row: SelectCommitteeSearchRow,
) -> SelectCommitteeReport:
    return SelectCommitteeReport(
        parliament_report_id=select_committee_search_row.report_id,
        printed_title=select_committee_search_row.report_title,
        presentation_date=select_committee_search_row.presentation_date,
        printed_parliament=select_committee_search_row.parl_text,
        printed_session=select_committee_search_row.session_text,
    )

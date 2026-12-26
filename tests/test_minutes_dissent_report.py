import pytest

from services.minutes_dissent_report import (
    SittingReport,
    get_minutes_dissent_sprs_report_id,
)

_FALSEHOODS_TITLE = "Protection from Online Falsehoods and Manipulation Bill"
_JOBS_TITLE = "Securing Singaporeans' Jobs and Livelihoods"
_TALENT_TITLE = "Foreign Talent Policy"
_JOINT_TITLE = f"{_JOBS_TITLE}, and {_TALENT_TITLE}"
_JOBS_REPORTS = [
    SittingReport("motion-1746#", _JOBS_TITLE, 10),
    SittingReport("motion-1747#", _TALENT_TITLE, 11),
    SittingReport("motion-1748#", _JOINT_TITLE, 12),
    SittingReport("motion-1751#", _JOINT_TITLE, 15),
]


@pytest.mark.parametrize(
    ("lines", "sitting_reports", "sprs_report_id"),
    [
        pytest.param(
            [
                "Films (Amendment) Bill, ( Presented on 1st April 2009, ( Report of the Presidential Council",
                "Public Order Bill, ( (Second Minister for Home Affairs),  ( Motion made, and Question proposed,",
                "",
            ],
            [
                SittingReport("films#", "Films (Amendment) Bill", None),
                SittingReport("order#", "Public Order Bill", None),
            ],
            "order#",
            id="the nearest heading with no number",
        ),
        pytest.param(
            [
                "       5         Institute of Southeast Asian Studies (Amendment) Bill \uf02d (Minister for Education)  \uf02d Motion",
                '                 made, and Question proposed, "That the Bill be now read a second time.".',
            ],
            [
                SittingReport(
                    "bill-150#",
                    "Institute of Southeast Asian Studies (Amendment) Bill",
                    22,
                )
            ],
            "bill-150#",
            id="a dash from a symbol font",
        ),
        pytest.param(
            [
                "  5    Protection from Online Falsehoods and",
                "       Manipulation Bill – (Minister for Law) –",
                "  Clause 13 –",
            ],
            [
                SittingReport("bill-367#", _FALSEHOODS_TITLE, 15),
                SittingReport("bill-366#", _FALSEHOODS_TITLE, 13),
            ],
            "bill-367#",
            id="a wrapped heading, and the last report of a debate that stopped for a break",
        ),
        pytest.param(
            ["8 Securing Singaporeans’ Jobs and Livelihoods – (Minister for Finance)"],
            _JOBS_REPORTS,
            "motion-1751#",
            id="the first of two motions debated together",
        ),
        pytest.param(
            ["9 Foreign Talent Policy – (Mr Leong Mun Wai)"],
            _JOBS_REPORTS,
            "motion-1751#",
            id="the second of two motions debated together",
        ),
        pytest.param(
            [
                "12 Exempted Business – (Leader of the House)",
                "14 Committee of Privileges Report (Recommendation One) – (Leader of the House)",
            ],
            [
                SittingReport("motion-1812#", "Exempted Business", 5),
                SittingReport("motion-1813#", "Committee of Privileges", 6),
            ],
            None,
            id="a nearer numbered item no report is titled after",
        ),
        pytest.param(
            ["3 Public Order Bill – read a second time"],
            [
                SittingReport("order-1#", "Public Order Bill", None),
                SittingReport("order-2#", "Public Order Bill", 7),
            ],
            None,
            id="two reports and one with no printed place",
        ),
        pytest.param(
            ["3 Public Order Bill – read a second time"],
            [SittingReport("order#", "Public Order", 7)],
            None,
            id="a title that is only the start of the heading",
        ),
        pytest.param([], _JOBS_REPORTS, None, id="no line above the decision"),
    ],
)
def test_the_item_heading_names_the_report(
    lines: list[str], sitting_reports: list[SittingReport], sprs_report_id: str | None
) -> None:
    assert get_minutes_dissent_sprs_report_id(lines, sitting_reports) == sprs_report_id

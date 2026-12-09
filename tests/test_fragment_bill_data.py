import re

import pytest

from schemas.bill_title_correction import BillTitleCorrection
from utils.data_files import get_bill_title_corrections, get_hand_kept_bills

_HEADING_PREFIX = re.compile(
    r"^(APPENDIX - REPLY BY MINISTER FOR EDUCATION ON |APPENDIX TO SECOND READING SPEECH BY DR NG ENG HEN ON |APPENDIX - |SELECT COMMITTEE ON )"
)
_APPENDIX_REPORT_IDS = [
    "00069208-ZZ.00053925-ZZ_1#id023_19690611_S0003_T00031-bill#",
    "00069301-ZZ.00055828-ZZ_1#id022_19741106_S0003_T00061-bill#",
    "00069301-ZZ.00055827-ZZ_1#id021_19741106_S0003_T00051-bill#",
    "00069471-ZZ.00059214-ZZ_1#id013_19840726_S0002_T00021-bill#",
    "00069527-ZZ.00060318-ZZ_1#id008_19870127_S0002_T00021-bill#",
    "00069545-ZZ.00060811-ZZ_1#id027_19880111_S0003_T00031-bill#",
    "00069563-ZZ.00061101-ZZ_1#id014_19880330_S0002_T00021-bill#",
    "00069584-ZZ.00061397-ZZ_1#id015_19890217_S0002_T00021-bill#",
    "00069598-ZZ.00061637-ZZ_1#id034_19890407_S0003_T00031-bill#",
    "00069632-ZZ.00062196-ZZ_1#id018_19901004_S0003_T00031-bill#",
    "00069656-ZZ.00062570-ZZ_1#id19910729_S0003_T00041-bill#",
    "00000488-XA.00063547-ZZ_1#id010_19930319_S0002_T00021-bill#",
    "00000394-XA.00067674-ZZ_1#id048_20001009_S0003_T00041-bill#",
    "00000448-XA.00068710-ZZ_1#id043_20021031_S0002_T00021-bill#",
]
_SELECT_COMMITTEE_REPORT_IDS = [
    "00068890-ZZ.00047818-ZZ_1#id015_19561105_S0003_T00071-bill#",
    "00068890-ZZ.00047817-ZZ_1#id014_19561105_S0003_T00081-bill#",
    "00069012-ZZ.00050312-ZZ_1#id019_19610222_S0003_T00051-bill#",
    "00069015-ZZ.00050355-ZZ_1#id022_19610322_S0002_T00111-bill#",
]
_TYPO_REPORT_ID = "00069018-ZZ.00050390-ZZ_1#id014_19610426_S0002_T00051-bill#"
_TYPO_FIRST_READING_REPORT_ID = (
    "00069015-ZZ.00050343-ZZ_1#id011_19610322_S0002_T00081-bill#"
)
_SUPPLY_HEADING_REPORT_ID = (
    "00069224-ZZ.00054271-ZZ_1#id007_19700330_S0002_T00022-bill#"
)
_WITHDRAWAL_MOTION_REPORT_ID = (
    "00069019-ZZ.00050420-ZZ_1#id019_19610524_S0006_T00201-motion#"
)
_VEHICLES_TITLE = "OFFENCES RELATING TO VEHICLES (AMENDMENT) BILL"


def _get_report_id_to_correction() -> dict[str, BillTitleCorrection]:
    return {
        correction.report_id: correction for correction in get_bill_title_corrections()
    }


@pytest.mark.parametrize(
    "report_id", _APPENDIX_REPORT_IDS + _SELECT_COMMITTEE_REPORT_IDS
)
def test_a_heading_report_is_corrected_to_the_title_of_the_bill_it_names(
    report_id: str,
) -> None:
    correction = _get_report_id_to_correction()[report_id]

    assert correction.corrected_title == _HEADING_PREFIX.sub(
        "", correction.printed_title
    )
    assert correction.corrected_title.endswith(" BILL")


def test_the_misspelt_vehicles_title_is_corrected_to_the_title_of_its_first_reading() -> (
    None
):
    correction = _get_report_id_to_correction()[_TYPO_REPORT_ID]

    assert correction.printed_title == "OFFENCES RELATING TO VEHICLES (AMEMDMENT) BILL"
    assert correction.corrected_title == _VEHICLES_TITLE


def test_the_supply_bill_heading_is_corrected_to_the_supply_bill() -> None:
    correction = _get_report_id_to_correction()[_SUPPLY_HEADING_REPORT_ID]

    assert (
        correction.printed_title == "CONSIDERATION OF MORE THAN ONE ITEM OF SUPPLY BILL"
    )
    assert correction.corrected_title == "SUPPLY BILL"


def test_the_withdrawal_motion_is_kept_in_the_vehicles_bill_by_a_hand_kept_entry() -> (
    None
):
    (hand_kept_bill,) = [
        hand_kept_bill
        for hand_kept_bill in get_hand_kept_bills()
        if _WITHDRAWAL_MOTION_REPORT_ID in hand_kept_bill.report_ids
    ]

    assert hand_kept_bill.title == _VEHICLES_TITLE
    assert hand_kept_bill.report_ids == [
        _TYPO_FIRST_READING_REPORT_ID,
        _TYPO_REPORT_ID,
        _WITHDRAWAL_MOTION_REPORT_ID,
    ]

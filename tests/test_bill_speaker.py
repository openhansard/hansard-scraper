from datetime import datetime

import pytest

from crud.bill_report import BillReportSittingDateReportTypeRow
from crud.speech import SpeechOrdinalLabelRow, SpeechOrdinalTranscriptRow
from enums import BillReportRole, BillStage, ReportType
from exceptions import HansardBillKeyError
from services.bill_speaker import (
    build_bill_report_speakers,
    build_bill_stage_lines,
    get_bill_key,
    get_credited_only_report_speaker_count,
)


def _build_bill_report_row(
    report_id: int, sprs_report_id: str, sitting_date: datetime, role: BillReportRole
) -> BillReportSittingDateReportTypeRow:
    return BillReportSittingDateReportTypeRow(
        1, report_id, sprs_report_id, sitting_date, ReportType.BILL, role
    )


def test_the_key_is_the_earliest_reading_report() -> None:
    later_bill_report_row = _build_bill_report_row(
        1, "30000", datetime(2025, 1, 8), BillReportRole.READING
    )
    earlier_bill_report_row = _build_bill_report_row(
        2, "20000", datetime(2024, 11, 12), BillReportRole.READING
    )

    assert get_bill_key(1, [later_bill_report_row, earlier_bill_report_row]) == "20000"
    assert get_bill_key(1, [earlier_bill_report_row, later_bill_report_row]) == "20000"


def test_a_tie_on_the_sitting_date_goes_to_the_lower_sprs_report_id_in_byte_order() -> (
    None
):
    sitting_date = datetime(2024, 11, 12)
    bill_report_rows = [
        _build_bill_report_row(1, "9", sitting_date, BillReportRole.READING),
        _build_bill_report_row(2, "10753", sitting_date, BillReportRole.READING),
    ]

    assert get_bill_key(1, bill_report_rows) == "10753"


def test_a_budget_debate_report_never_gives_the_key() -> None:
    bill_report_rows = [
        _build_bill_report_row(
            1, "10000", datetime(2024, 3, 1), BillReportRole.BUDGET_DEBATE
        ),
        _build_bill_report_row(
            2, "20000", datetime(2024, 11, 12), BillReportRole.READING
        ),
    ]

    assert get_bill_key(1, bill_report_rows) == "20000"


def test_a_bill_with_no_reading_report_raises_the_key_error() -> None:
    budget_bill_report_row = _build_bill_report_row(
        1, "10000", datetime(2024, 3, 1), BillReportRole.BUDGET_DEBATE
    )

    with pytest.raises(HansardBillKeyError, match="Bill 7 has no READING report"):
        get_bill_key(7, [budget_bill_report_row])
    with pytest.raises(HansardBillKeyError, match="Bill 7 has no READING report"):
        get_bill_key(7, [])


def test_a_member_gets_one_row_per_report_with_the_count_the_first_ordinal_and_the_first_label() -> (
    None
):
    ordinal_label_rows = [
        SpeechOrdinalLabelRow(10, 5, 4, "Ms A (Bishan)"),
        SpeechOrdinalLabelRow(10, 6, 3, "Mr B"),
        SpeechOrdinalLabelRow(11, 5, 1, "Ms A"),
        SpeechOrdinalLabelRow(10, 5, 2, "Ms A"),
        SpeechOrdinalLabelRow(10, 5, 9, "Ms A"),
    ]

    bill_report_speakers = build_bill_report_speakers(
        ordinal_label_rows, {10: "r10", 11: "r11"}
    )

    assert [
        (
            bill_report_speaker.speech_count,
            bill_report_speaker.first_ordinal,
            bill_report_speaker.printed_speaker,
            bill_report_speaker.sprs_report_id,
            bill_report_speaker.speaker_id,
        )
        for bill_report_speaker in bill_report_speakers
    ] == [
        (3, 2, "Ms A", "r10", 5),
        (1, 3, "Mr B", "r10", 6),
        (1, 1, "Ms A", "r11", 5),
    ]


def test_no_rows_give_no_member_rows() -> None:
    assert build_bill_report_speakers([], {}) == []


def test_a_credited_first_row_counts_but_the_first_labelled_row_gives_the_ordinal_and_the_label() -> (
    None
):
    ordinal_label_rows = [
        SpeechOrdinalLabelRow(10, 5, 2, None),
        SpeechOrdinalLabelRow(10, 5, 7, "The Minister for Finance (Dr A)"),
        SpeechOrdinalLabelRow(10, 5, 9, None),
    ]

    bill_report_speakers = build_bill_report_speakers(ordinal_label_rows, {10: "r10"})

    assert [
        (
            bill_report_speaker.speech_count,
            bill_report_speaker.first_ordinal,
            bill_report_speaker.printed_speaker,
        )
        for bill_report_speaker in bill_report_speakers
    ] == [(3, 7, "The Minister for Finance (Dr A)")]
    assert get_credited_only_report_speaker_count(ordinal_label_rows) == 0


def test_a_member_with_only_credited_rows_in_a_report_gets_no_member_row_and_is_counted() -> (
    None
):
    ordinal_label_rows = [
        SpeechOrdinalLabelRow(10, 5, 2, None),
        SpeechOrdinalLabelRow(10, 5, 4, None),
        SpeechOrdinalLabelRow(10, 6, 3, "Mr B"),
        SpeechOrdinalLabelRow(11, 5, 1, "Ms A"),
    ]

    bill_report_speakers = build_bill_report_speakers(
        ordinal_label_rows, {10: "r10", 11: "r11"}
    )

    assert [
        (bill_report_speaker.sprs_report_id, bill_report_speaker.speaker_id)
        for bill_report_speaker in bill_report_speakers
    ] == [("r10", 6), ("r11", 5)]
    assert get_credited_only_report_speaker_count(ordinal_label_rows) == 1


def test_stage_lines_copy_the_ordinal_the_text_and_the_report() -> None:
    ordinal_transcript_rows = [
        SpeechOrdinalTranscriptRow(10, 3, "Bill read a Third time and passed."),
        SpeechOrdinalTranscriptRow(11, 1, "Bill read a Third time and passed."),
    ]

    bill_stage_lines = build_bill_stage_lines(
        BillStage.THIRD_READING, ordinal_transcript_rows, {10: "r10", 11: "r11"}
    )

    assert [
        (
            bill_stage_line.stage,
            bill_stage_line.printed_text,
            bill_stage_line.ordinal,
            bill_stage_line.sprs_report_id,
        )
        for bill_stage_line in bill_stage_lines
    ] == [
        (BillStage.THIRD_READING, "Bill read a Third time and passed.", 3, "r10"),
        (BillStage.THIRD_READING, "Bill read a Third time and passed.", 1, "r11"),
    ]

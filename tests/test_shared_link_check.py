import re
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest

from crud.speech import SpeechParseRow
from enums import SpeechKind
from schemas.fresh_parse_plan import (
    ReportFreshParsePlan,
    SpeechRowInsert,
    SpeechRowUpdate,
)
from schemas.shared_link_rows import (
    PlannedLinkRow,
    ReportLinkRows,
    SharedLinkRows,
    StoredLinkRow,
)
from scripts.build_shared_link_rows import get_report_link_rows
from scripts.count_shared_links import count_shared_links, get_outcome

_REPORT_ID = 7
_WORD_PATTERN = r"\w+"
_ANCHOR_WORD_COUNT = 8


def _get_speech_parse_row(row_id: int, ordinal: int, transcript: str) -> SpeechParseRow:
    return SpeechParseRow(
        id=row_id,
        report_id=_REPORT_ID,
        ordinal=ordinal,
        speaker="Mr A",
        transcript=transcript,
        kind=SpeechKind.SPEECH,
        speaker_id=None,
        language_note=None,
    )


def _get_anchor(text: str) -> str:
    return " ".join(re.findall(_WORD_PATTERN, text.lower())[:_ANCHOR_WORD_COUNT])


def _get_linked_ordinal(
    ordinal_to_anchor: dict[int, str], ordinal: int, anchor: str
) -> Optional[int]:
    if ordinal_to_anchor.get(ordinal, "").startswith(anchor):
        return ordinal
    matching_ordinals = [
        planned_ordinal
        for planned_ordinal, planned_anchor in ordinal_to_anchor.items()
        if planned_anchor.startswith(anchor)
    ]
    return min(matching_ordinals, default=None, key=lambda match: abs(match - ordinal))


def test_link_rows_keep_the_id_of_an_updated_row_and_place_an_insert() -> None:
    speech_parse_rows = [
        _get_speech_parse_row(11, 1, "First paragraph."),
        _get_speech_parse_row(12, 2, "Second paragraph is here."),
        _get_speech_parse_row(13, 3, "Third paragraph."),
    ]
    fresh_parse_plan = ReportFreshParsePlan(
        report_id=_REPORT_ID,
        stored_digest="digest",
        stored_row_count=3,
        parsed_row_count=3,
        markdown_content="markdown",
        updates=(
            SpeechRowUpdate(
                id=12,
                ordinal=2,
                speaker="Mr A",
                transcript="Second paragraph it here.",
                kind=SpeechKind.HEADING,
                language_note=None,
                is_speaker_changed=False,
                is_transcript_changed=True,
                is_ordinal_changed=False,
                is_language_note_changed=False,
            ),
        ),
        deletes=(13,),
        inserts=(
            SpeechRowInsert(
                ordinal=3,
                speaker=None,
                transcript="Please refer to the correction.",
                kind=SpeechKind.UNCLASSIFIED,
                language_note=None,
            ),
        ),
    )

    report_link_rows = get_report_link_rows(
        _REPORT_ID,
        "budget-1#",
        "budget",
        date(2015, 3, 5),
        fresh_parse_plan,
        speech_parse_rows,
    )

    assert [stored_row.kept_id for stored_row in report_link_rows.stored_rows] == [
        11,
        12,
        None,
    ]
    assert [
        (planned_row.id, planned_row.transcript, planned_row.kind)
        for planned_row in report_link_rows.planned_rows
    ] == [
        (11, "First paragraph.", SpeechKind.SPEECH),
        (12, "Second paragraph it here.", SpeechKind.HEADING),
        (None, "Please refer to the correction.", SpeechKind.UNCLASSIFIED),
    ]
    assert (report_link_rows.report_type, report_link_rows.sitting_date) == (
        "budget",
        date(2015, 3, 5),
    )


_BETA_OPENING = "Beta words one two three four five six"
_PLANNED_ROWS = (
    {"id": 11, "ordinal": 1, "speaker": "Mr A", "transcript": "Alpha words here."},
    {
        "id": 12,
        "ordinal": 2,
        "speaker": "Mr A",
        "transcript": f"{_BETA_OPENING} it here.",
    },
    {
        "id": None,
        "ordinal": 3,
        "speaker": "Mr B",
        "transcript": "Gamma words and more.",
    },
)


def _get_outcome_value(stored_row: dict) -> str:
    outcome, _landed_row = get_outcome(
        stored_row,
        {planned_row["ordinal"]: planned_row for planned_row in _PLANNED_ROWS},
        {
            planned_row["ordinal"]: _get_anchor(planned_row["transcript"])
            for planned_row in _PLANNED_ROWS
        },
        _get_anchor,
        _get_linked_ordinal,
    )
    return outcome.value


def test_outcome_separates_a_revised_row_from_a_link_that_lands_elsewhere() -> None:
    assert (
        _get_outcome_value(
            {"ordinal": 1, "kept_id": 11, "transcript": "Alpha words here."}
        )
        == "same row, same words"
    )
    assert (
        _get_outcome_value(
            {"ordinal": 2, "kept_id": 12, "transcript": f"{_BETA_OPENING} is here."}
        )
        == "same row, revised words"
    )
    assert (
        _get_outcome_value({"ordinal": 3, "kept_id": None, "transcript": "Gamma words"})
        == "other row, different opening words"
    )
    assert (
        _get_outcome_value(
            {"ordinal": 4, "kept_id": None, "transcript": "Delta words."}
        )
        == "no paragraph"
    )


def test_the_counter_gives_the_sites_lookup_the_heading_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    looked_up_heading_ordinals = []

    def _get_uncounted_heading_ordinals(
        report_type: str, sitting_date: date, ordinal_to_kind: dict[int, str]
    ) -> frozenset[int]:
        assert (report_type, sitting_date) == ("budget", date(2015, 3, 5))
        return frozenset(
            ordinal
            for ordinal, kind in ordinal_to_kind.items()
            if kind == SpeechKind.HEADING
        )

    def _get_site_linked_ordinal(
        ordinal_to_anchor: dict[int, str],
        ordinal_to_anchor_after_note: dict[int, str],
        uncounted_heading_ordinals: frozenset[int],
        speech_ordinal: int,
        speech_anchor: str,
    ) -> int:
        looked_up_heading_ordinals.append(uncounted_heading_ordinals)
        return speech_ordinal

    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setitem(
        sys.modules,
        "utils.speech_link",
        SimpleNamespace(
            get_speech_anchor=_get_anchor,
            get_ordinal_to_anchor_after_note=lambda ordinal_to_transcript: {},
            get_uncounted_heading_ordinals=_get_uncounted_heading_ordinals,
            get_linked_speech_ordinal=_get_site_linked_ordinal,
        ),
    )
    link_rows_path = tmp_path / "links.json"
    link_rows_path.write_text(
        SharedLinkRows(
            [
                ReportLinkRows(
                    report_id=_REPORT_ID,
                    sprs_report_id="budget-1#",
                    report_type="budget",
                    sitting_date=date(2015, 3, 5),
                    stored_rows=(
                        StoredLinkRow(
                            id=11,
                            ordinal=1,
                            speaker=None,
                            transcript="A heading",
                            kept_id=11,
                        ),
                    ),
                    planned_rows=(
                        PlannedLinkRow(
                            id=11,
                            ordinal=1,
                            speaker=None,
                            transcript="A heading",
                            kind=SpeechKind.HEADING,
                        ),
                    ),
                )
            ]
        ).model_dump_json()
    )
    count_shared_links(tmp_path, link_rows_path, tmp_path / "counts.json")

    assert looked_up_heading_ordinals == [frozenset({1})]

"""The shared-link check (rule D1), counted with the site's own link code.

Runs with the site's interpreter, not this repo's: it imports `utils.speech_link` from the hansard `api/` folder given
by --site-api, and nothing from this repo, because both repos have a `utils` package. Read only: it reads the link rows
file `build_shared_link_rows.py` wrote and writes a JSON file of counts.

    cd <hansard>/api && uv run python <scraper>/scripts/count_shared_links.py --site-api . LINK_ROWS OUTPUT
"""

import argparse
import importlib
import json
import logging
import sys
from collections import Counter, defaultdict
from datetime import date
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Callable, Optional

_EMPTY_ANCHOR = ""
_SPEECH_LINK_MODULE = "utils.speech_link"
_LOGGER = logging.getLogger(__name__)


class _Outcome(StrEnum):
    SAME_ROW_SAME_WORDS = "same row, same words"
    SAME_ROW_REVISED_WORDS = "same row, revised words"
    OTHER_ROW_SAME_WORDS = "other row, same words"
    OTHER_ROW_OTHER_OPENING = "other row, different opening words"
    OTHER_ROW_SAME_OPENING = "other row, same opening words"
    NO_PARAGRAPH = "no paragraph"
    NO_WORDS = "no words"


_D1_OUTCOMES = (
    _Outcome.OTHER_ROW_OTHER_OPENING,
    _Outcome.OTHER_ROW_SAME_OPENING,
    _Outcome.NO_PARAGRAPH,
)
_BLOCKING_OUTCOMES = (_Outcome.OTHER_ROW_OTHER_OPENING, _Outcome.OTHER_ROW_SAME_OPENING)


def _get_key(transcript: str) -> str:
    return " ".join(transcript.replace("_", " ").split())


def get_outcome(
    stored_row: dict,
    ordinal_to_planned_row: dict[int, dict],
    ordinal_to_anchor: dict[int, str],
    get_speech_anchor: Callable[[str], str],
    get_linked_speech_ordinal: Callable[[dict[int, str], int, str], Optional[int]],
) -> tuple[_Outcome, Optional[dict]]:
    shared_anchor = get_speech_anchor(stored_row["transcript"])
    requested_anchor = get_speech_anchor(shared_anchor)
    if requested_anchor == _EMPTY_ANCHOR:
        return _Outcome.NO_WORDS, None
    linked_ordinal = get_linked_speech_ordinal(
        ordinal_to_anchor, stored_row["ordinal"], requested_anchor
    )
    if linked_ordinal is None:
        return _Outcome.NO_PARAGRAPH, None
    landed_row = ordinal_to_planned_row[linked_ordinal]
    is_same_words = _get_key(landed_row["transcript"]) == _get_key(
        stored_row["transcript"]
    )
    if landed_row["id"] is not None and landed_row["id"] == stored_row["kept_id"]:
        return (
            _Outcome.SAME_ROW_SAME_WORDS
            if is_same_words
            else _Outcome.SAME_ROW_REVISED_WORDS
        ), landed_row
    if is_same_words:
        return _Outcome.OTHER_ROW_SAME_WORDS, landed_row
    if ordinal_to_anchor[linked_ordinal] == shared_anchor:
        return _Outcome.OTHER_ROW_SAME_OPENING, landed_row
    return _Outcome.OTHER_ROW_OTHER_OPENING, landed_row


def _get_linked_ordinal_after_note(
    get_linked_speech_ordinal: Callable[
        [dict[int, str], dict[int, str], frozenset[int], int, str], Optional[int]
    ],
    ordinal_to_anchor_after_note: dict[int, str],
    uncounted_heading_ordinals: frozenset[int],
    ordinal_to_anchor: dict[int, str],
    speech_ordinal: int,
    speech_anchor: str,
) -> Optional[int]:
    return get_linked_speech_ordinal(
        ordinal_to_anchor,
        ordinal_to_anchor_after_note,
        uncounted_heading_ordinals,
        speech_ordinal,
        speech_anchor,
    )


def count_shared_links(site_api: Path, link_rows_path: Path, output_path: Path) -> None:
    sys.path.insert(0, str(site_api.resolve()))
    speech_link = importlib.import_module(_SPEECH_LINK_MODULE)
    report_id_to_counts = defaultdict(Counter)
    flagged_links = []
    for report_link_rows in json.loads(link_rows_path.read_text()):
        ordinal_to_planned_row = {
            planned_row["ordinal"]: planned_row
            for planned_row in report_link_rows["planned_rows"]
        }
        ordinal_to_anchor = {
            ordinal: speech_link.get_speech_anchor(planned_row["transcript"])
            for ordinal, planned_row in ordinal_to_planned_row.items()
        }
        get_linked_speech_ordinal = partial(
            _get_linked_ordinal_after_note,
            speech_link.get_linked_speech_ordinal,
            speech_link.get_ordinal_to_anchor_after_note(
                {
                    ordinal: planned_row["transcript"]
                    for ordinal, planned_row in ordinal_to_planned_row.items()
                }
            ),
            speech_link.get_uncounted_heading_ordinals(
                report_link_rows["report_type"],
                date.fromisoformat(report_link_rows["sitting_date"]),
                {
                    ordinal: planned_row["kind"]
                    for ordinal, planned_row in ordinal_to_planned_row.items()
                },
            ),
        )
        for stored_row in report_link_rows["stored_rows"]:
            outcome, landed_row = get_outcome(
                stored_row,
                ordinal_to_planned_row,
                ordinal_to_anchor,
                speech_link.get_speech_anchor,
                get_linked_speech_ordinal,
            )
            report_id_to_counts[report_link_rows["report_id"]][outcome] += 1
            if outcome in _D1_OUTCOMES or outcome == _Outcome.SAME_ROW_REVISED_WORDS:
                flagged_links.append(
                    {
                        "report_id": report_link_rows["report_id"],
                        "sprs_report_id": report_link_rows["sprs_report_id"],
                        "s": stored_row["ordinal"],
                        "outcome": outcome.value,
                        "stored_speaker": stored_row["speaker"],
                        "stored_text": stored_row["transcript"],
                        "landed_ordinal": None
                        if landed_row is None
                        else landed_row["ordinal"],
                        "landed_speaker": None
                        if landed_row is None
                        else landed_row["speaker"],
                        "landed_text": None
                        if landed_row is None
                        else landed_row["transcript"],
                    }
                )
    blocked_report_ids = sorted(
        report_id
        for report_id, counts in report_id_to_counts.items()
        if any(counts[outcome] for outcome in _BLOCKING_OUTCOMES)
    )
    output_path.write_text(
        json.dumps(
            {
                "per_report": {
                    str(report_id): {
                        outcome.value: counts[outcome] for outcome in _Outcome
                    }
                    for report_id, counts in sorted(report_id_to_counts.items())
                },
                "blocked_report_ids": blocked_report_ids,
                "flagged_links": flagged_links,
            },
            indent=1,
        )
    )
    total_counts = sum(report_id_to_counts.values(), Counter())
    _LOGGER.info(
        f"Links checked: {sum(total_counts.values()):,}. D1 counts: {total_counts[_Outcome.OTHER_ROW_OTHER_OPENING]:,} land on"
        f" a paragraph with different opening words, {total_counts[_Outcome.OTHER_ROW_SAME_OPENING]:,} on a different row"
        f" with the same opening words, {total_counts[_Outcome.NO_PARAGRAPH]:,} on no paragraph."
        f" Reports with a link of either of the first two kinds: {len(blocked_report_ids):,}"
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(
        description="Count where each stored row's shared link lands among the planned rows (rule D1), with the site's code"
    )
    parser.add_argument(
        "--site-api",
        type=Path,
        required=True,
        help="the hansard api/ folder that holds utils/speech_link.py",
    )
    parser.add_argument(
        "link_rows", type=Path, help="written by build_shared_link_rows.py"
    )
    parser.add_argument("output", type=Path, help="the counts file to write")
    arguments = parser.parse_args()
    count_shared_links(arguments.site_api, arguments.link_rows, arguments.output)

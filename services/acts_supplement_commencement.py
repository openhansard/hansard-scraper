from dataclasses import replace

from crud.acts_supplement_entry import ActsSupplementEntryCommencementRow
from exceptions import HansardActsSupplementCommencementError
from schemas.acts_supplement_commencement import ActsSupplementCommencement


def validate_can_apply_commencements(
    commencements: list[ActsSupplementCommencement],
    stored_rows: list[ActsSupplementEntryCommencementRow],
) -> None:
    act_numbers = {commencement.act_number for commencement in commencements}
    if len(act_numbers) != len(commencements):
        raise HansardActsSupplementCommencementError(
            "acts_supplement_commencements.json lists an Act number twice"
        )
    stored_act_numbers_and_titles = {
        (stored_row.act_number, stored_row.printed_title) for stored_row in stored_rows
    }
    for commencement in commencements:
        if (
            commencement.act_number,
            commencement.printed_title,
        ) not in stored_act_numbers_and_titles:
            raise HansardActsSupplementCommencementError(
                f"acts_supplement_commencements.json: no stored entry is "
                f"{commencement.printed_title}, number {commencement.act_number}"
            )


def build_commencement_rows(
    commencements: list[ActsSupplementCommencement],
    stored_rows: list[ActsSupplementEntryCommencementRow],
) -> list[ActsSupplementEntryCommencementRow]:
    act_number_to_commencement_date = {
        commencement.act_number: commencement.commencement_date
        for commencement in commencements
    }
    return [
        replace(
            stored_row,
            commencement_date=act_number_to_commencement_date.get(
                stored_row.act_number
            ),
        )
        for stored_row in stored_rows
    ]

from crud.act import ActRow
from crud.act_history_entry import ActHistoryEntryRow
from crud.repealed_act_entry import RepealedActEntryCommencementRow
from exceptions import HansardRepealedActCommencementError
from schemas.repealed_act_commencement import RepealedActCommencement


def _validate_can_use_history(
    commencement: RepealedActCommencement,
    act_rows: list[ActRow],
    act_history_entry_rows: list[ActHistoryEntryRow],
) -> None:
    act_ids = {
        act_row.id
        for act_row in act_rows
        if act_row.sso_code == commencement.history_sso_code
    }
    if any(
        entry_row.act_id in act_ids
        and entry_row.printed_law_number == commencement.printed_law_number
        and entry_row.commencement_date == commencement.commencement_date
        for entry_row in act_history_entry_rows
    ):
        return
    raise HansardRepealedActCommencementError(
        f"repealed_act_commencements.json: no stored Legislative History entry of "
        f"{commencement.history_sso_code} gives {commencement.printed_law_number} "
        f"the date {commencement.commencement_date} listed for {commencement.sso_code}"
    )


def validate_can_apply_commencements(
    commencements: list[RepealedActCommencement],
    stored_rows: list[RepealedActEntryCommencementRow],
    act_rows: list[ActRow],
    act_history_entry_rows: list[ActHistoryEntryRow],
) -> None:
    sso_codes = {commencement.sso_code for commencement in commencements}
    if len(sso_codes) != len(commencements):
        raise HansardRepealedActCommencementError(
            "repealed_act_commencements.json lists an SSO code twice"
        )
    missing_sso_codes = sso_codes - {stored_row.sso_code for stored_row in stored_rows}
    if missing_sso_codes:
        raise HansardRepealedActCommencementError(
            f"repealed_act_commencements.json: no stored entry for {sorted(missing_sso_codes)}"
        )
    for commencement in commencements:
        if commencement.history_sso_code is not None:
            _validate_can_use_history(commencement, act_rows, act_history_entry_rows)


def build_commencement_rows(
    commencements: list[RepealedActCommencement],
    stored_rows: list[RepealedActEntryCommencementRow],
) -> list[RepealedActEntryCommencementRow]:
    sso_code_to_commencement = {
        commencement.sso_code: commencement for commencement in commencements
    }
    commencement_rows: list[RepealedActEntryCommencementRow] = []
    for stored_row in stored_rows:
        commencement = sso_code_to_commencement.get(stored_row.sso_code)
        if commencement is None:
            commencement_rows.append(
                RepealedActEntryCommencementRow(
                    id=stored_row.id,
                    sso_code=stored_row.sso_code,
                    commencement_date=None,
                    commencement_law_number=None,
                    commencement_source=None,
                    commencement_source_url=None,
                )
            )
            continue
        commencement_rows.append(
            RepealedActEntryCommencementRow(
                id=stored_row.id,
                sso_code=stored_row.sso_code,
                commencement_date=commencement.commencement_date,
                commencement_law_number=commencement.printed_law_number,
                commencement_source=commencement.source,
                commencement_source_url=commencement.source_url,
            )
        )
    return commencement_rows

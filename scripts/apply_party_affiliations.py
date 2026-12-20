import argparse
import json
from pathlib import Path

from sqlmodel import Session

from crud.party_affiliation import CRUDPartyAffiliation
from crud.report import CRUDReport
from crud.speaker import CRUDSpeaker
from database.init import engine
from database.party_affiliation import PartyAffiliation
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from services.party_affiliation import (
    PartyAffiliationChanges,
    build_party_affiliations,
    get_party_affiliation_changes,
    get_source_report_ids,
)
from settings import settings
from utils.data_files import get_party_affiliations
from utils.write_target import validate_can_write


def _get_planned_changes(
    session: Session,
) -> PartyAffiliationChanges:
    memberships = get_party_affiliations()
    party_affiliations = build_party_affiliations(
        memberships,
        CRUDSpeaker(session).get_all(),
        CRUDReport(session).get_by_report_ids(get_source_report_ids(memberships)),
    )
    speaker_ids = sorted(
        {party_affiliation.speaker_id for party_affiliation in party_affiliations}
    )
    return get_party_affiliation_changes(
        party_affiliations,
        CRUDPartyAffiliation(session).get_by_speaker_ids(speaker_ids),
    )


def _get_plan(changes: PartyAffiliationChanges) -> dict[str, list[dict[str, object]]]:
    return {
        "to_insert": sorted(
            (
                party_affiliation.model_dump(mode="json", exclude={"id"})
                for party_affiliation in changes.to_insert
            ),
            key=lambda row: (row["speaker_id"], row["started_on"], row["party"]),
        ),
        "to_delete": sorted(
            (
                party_affiliation.model_dump(mode="json")
                for party_affiliation in changes.to_delete
            ),
            key=lambda row: row["id"],
        ),
    }


def _log_changes(changes: PartyAffiliationChanges) -> None:
    for party_affiliation in changes.to_delete:
        logger.info(
            f"Delete row {party_affiliation.id}, speaker {party_affiliation.speaker_id}: "
            f"{party_affiliation.party!r} from {party_affiliation.started_on} "
            f"({party_affiliation.started_on_precision}), "
            f"upper bound {party_affiliation.is_started_on_upper_bound}"
        )
    for party_affiliation in changes.to_insert:
        logger.info(
            f"Insert speaker {party_affiliation.speaker_id}: {party_affiliation.party!r} "
            f"from {party_affiliation.started_on} ({party_affiliation.started_on_precision}), "
            f"upper bound {party_affiliation.is_started_on_upper_bound}"
        )
    logger.info(
        f"Plan: {len(changes.to_insert)} rows to insert, {len(changes.to_delete)} rows to delete"
    )


def apply_party_affiliations(plan_path: Path, is_commit: bool) -> None:
    if not is_commit:
        with Session(engine) as session:
            changes = _get_planned_changes(session)
        _log_changes(changes)
        plan_path.write_text(
            json.dumps(_get_plan(changes), indent=1, ensure_ascii=False)
        )
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = json.loads(plan_path.read_text())
    with Session(engine) as session:
        changes = _get_planned_changes(session)
        if _get_plan(changes) != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_changes(changes)
        crud = CRUDPartyAffiliation(session)
        deleted_count = crud.delete_by_ids(
            [
                party_affiliation.id
                for party_affiliation in changes.to_delete
                if party_affiliation.id is not None
            ]
        )
        if deleted_count != len(changes.to_delete):
            raise HansardWriteCheckError(
                f"Deleted {deleted_count} party affiliation rows, planned {len(changes.to_delete)}"
            )
        crud.add_many(changes.to_insert)
        session.expire_all()
        remaining_changes = _get_planned_changes(session)
        if remaining_changes.to_insert or remaining_changes.to_delete:
            raise HansardWriteCheckError(
                "Party affiliations do not equal the file after the write"
            )
        session.commit()
        logger.info(
            f"Committed: {len(changes.to_insert)} rows inserted, {len(changes.to_delete)} rows deleted"
        )
        vacuum_analyze_written_tables(session, [PartyAffiliation.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Make the stored party history of every Membership in data/party_affiliations.json equal the file, inserting the spans it adds and deleting the spans it drops"
    )
    parser.add_argument(
        "plan", type=Path, help="the plan file: written by a dry run, read by --commit"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="build the plan again, refuse unless it equals the reviewed file, and write it",
    )
    arguments = parser.parse_args()
    apply_party_affiliations(arguments.plan, arguments.commit)

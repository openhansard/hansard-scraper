from sqlmodel import Session

from database.init import create_db_and_tables, engine
from populate.attendances import populate_attendances
from populate.hansard_sitting_dates import populate_hansard_sitting_dates
from populate.persons import populate_persons
from populate.sitting_details import populate_sitting_details
from populate.sittings import populate_sittings
from populate.speaker_links import populate_speaker_links


def script() -> None:
    create_db_and_tables()
    with Session(engine) as session:
        populate_hansard_sitting_dates(session)
        populate_sittings(session)
        populate_sitting_details(session)
        populate_attendances(session)
        populate_speaker_links(session)
        populate_persons(session)


if __name__ == "__main__":
    script()

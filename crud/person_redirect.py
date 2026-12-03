from sqlalchemy import text
from sqlmodel import Session, select

from database.person_redirect import PersonRedirect


class CRUDPersonRedirect:
    def __init__(self, session: Session):
        self.session = session

    def create_many(self, person_redirects: list[PersonRedirect]) -> None:
        if not person_redirects:
            return

        self.session.add_all(person_redirects)
        self.session.flush()

    def get_all(self) -> list[PersonRedirect]:
        statement = select(PersonRedirect)
        return list(self.session.exec(statement).all())

    def set_person_ids_bulk(self, old_person_id_to_person_id: dict[int, int]) -> None:
        if not old_person_id_to_person_id:
            return

        self.session.execute(
            text(
                "UPDATE person_redirect SET person_id = v.person_id "
                "FROM UNNEST(:old_person_ids, :person_ids) AS v(old_person_id, person_id) "
                "WHERE person_redirect.old_person_id = v.old_person_id"
            ),
            {
                "old_person_ids": list(old_person_id_to_person_id.keys()),
                "person_ids": list(old_person_id_to_person_id.values()),
            },
        )

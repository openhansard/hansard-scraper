from sqlmodel import Session, col, delete, select

from database.person import Person


class CRUDPerson:
    def __init__(self, session: Session):
        self.session = session

    def create(self, person: Person) -> int:
        self.session.add(person)
        self.session.flush()

        return person.id

    def get_all(self) -> list[Person]:
        statement = select(Person)
        return list(self.session.exec(statement).all())

    def set_canonical_name(self, person: Person, canonical_name: str) -> None:
        person.canonical_name = canonical_name

        self.session.add(person)
        self.session.flush()

    def set_basis(self, person: Person, basis: str) -> None:
        person.basis = basis

        self.session.add(person)
        self.session.flush()

    def delete_by_ids(self, person_ids: list[int]) -> None:
        if not person_ids:
            return

        statement = delete(Person).where(col(Person.id).in_(person_ids))
        self.session.execute(statement)
        self.session.flush()

"""add the report search word mask table

Revision ID: d7e2a9c4f1b6
Revises: a1d6f4c8b357
Create Date: 2026-12-23 15:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "d7e2a9c4f1b6"
down_revision: Optional[Union[str, Sequence[str]]] = "a1d6f4c8b357"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_TABLE_NAME = "report_search_word_mask"
_GRANT_SOURCE_VIEW_NAME = "report_search_word"
_COPY_GRANTS = sa.text(
    """
    SELECT CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(acl.grantee)) END,
        acl.privilege_type, acl.is_grantable
    FROM pg_class
    JOIN pg_namespace ON pg_namespace.oid = pg_class.relnamespace
    CROSS JOIN aclexplode(pg_class.relacl) AS acl
    WHERE pg_namespace.nspname = current_schema()
        AND pg_class.relname = :view_name
        AND acl.grantee <> pg_class.relowner
    """
)


# NOTE: the table is filled by the nightly refresh and holds no row until its first run; the API reads a lexeme with no row as no filter. The read-only role and the refresh role get what report_search_word gives them, and the refresh role also needs INSERT and UPDATE, and SELECT on report_search_word and report_search_fact, and the apply role UPDATE (docs/refresh.md)
def upgrade() -> None:
    op.create_table(
        _TABLE_NAME,
        sa.Column("lexeme", sa.String(), nullable=False),
        sa.Column("report_ids", sa.ARRAY(sa.Integer()), nullable=False),
        sa.Column("left_low", sa.ARRAY(sa.BigInteger()), nullable=False),
        sa.Column("left_high", sa.ARRAY(sa.BigInteger()), nullable=False),
        sa.Column("right_low", sa.ARRAY(sa.BigInteger()), nullable=False),
        sa.Column("right_high", sa.ARRAY(sa.BigInteger()), nullable=False),
        sa.PrimaryKeyConstraint("lexeme"),
    )
    connection = op.get_bind()
    grants = connection.execute(
        _COPY_GRANTS, {"view_name": _GRANT_SOURCE_VIEW_NAME}
    ).all()
    for grantee, privilege, is_grantable in grants:
        grant_option = " WITH GRANT OPTION" if is_grantable else ""
        connection.execute(
            sa.text(f"GRANT {privilege} ON {_TABLE_NAME} TO {grantee}{grant_option}")
        )


def downgrade() -> None:
    op.drop_table(_TABLE_NAME)

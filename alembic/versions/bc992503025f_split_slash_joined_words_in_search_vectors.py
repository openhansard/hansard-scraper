"""split words joined by a slash in the transcript search vector

Revision ID: bc992503025f
Revises: 12a74b358dfc
Create Date: 2026-12-07 12:00:00.000000

"""

import time
from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError

from alembic import op

revision: str = "bc992503025f"
down_revision: Optional[Union[str, Sequence[str]]] = "12a74b358dfc"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_LOCK_TIMEOUT = "10s"
_COPY_STATEMENT_TIMEOUT = "30min"
# NOTE: each lock wait of a swap try gives up well inside Postgres's deadlock_timeout (1s by default), so the migration leaves any wait cycle before Postgres checks for one; three waits make a try at most 0.3 s
_SWAP_LOCK_TIMEOUT = "100ms"
_SWAP_LOCK_TRIES = 1800
_SWAP_LOCK_RETRY_SECONDS = 1
_LOCK_NOT_AVAILABLE = "55P03"
# NOTE: Postgres's parser reads "Malay/Muslim" or "FY2020/2021" as one word of type file, so no search for Muslim or 2021 finds it; a space after a slash between letters or digits makes it two words, in the order printed. A run of letters, digits and slashes with no letter, such as 1/2, 24/7 or 12/2020, stays one word, so a search for 1/2 never finds "1, 2 and 3-room flats" (Royce, 7 Dec 2026). The regexp_replace runs only on text that holds a slash, because its lookbehinds made it four times slower over every row
_TRANSCRIPT_TSV_SPLIT = "to_tsvector('english'::regconfig, CASE WHEN strpos(transcript, '/') = 0 THEN transcript ELSE regexp_replace(transcript, '(?<=[[:alnum:]])(?<=[[:alpha:]][[:alnum:]/]*)/(?=[[:alnum:]])|(?<=[[:alnum:]])/(?=[[:alnum:]])(?=[[:alnum:]/]*[[:alpha:]])', '/ ', 'g') END)"
_TRANSCRIPT_TSV_JOINED = "to_tsvector('english'::regconfig, transcript)"
_TRANSCRIPT_TSV_SHAPE_PREFIX = "column transcript_tsv "
_COPY_INDEX_NAME_TO_INDEX_NAME = {
    "speech_new_pkey": "speech_pkey",
    "ix_speech_new_report_id": "ix_speech_report_id",
    "ix_speech_new_speaker_id": "ix_speech_speaker_id",
    "ix_speech_new_transcript_tsv_rum": "ix_speech_transcript_tsv_rum",
    "ix_speech_new_transcript_tsv": "ix_speech_transcript_tsv",
    "ix_speech_new_transcript_tsv_sitting_date_rum": "ix_speech_transcript_tsv_sitting_date_rum",
}
_COPY_CONSTRAINT_NAME_TO_CONSTRAINT_NAME = {
    "speech_new_report_id_fkey": "speech_report_id_fkey",
    "speech_new_speaker_id_fkey": "speech_speaker_id_fkey",
}
_SPEECH_SHAPE = sa.text(
    """
    SELECT 'owner ' || pg_get_userbyid(relowner) || ' ' || relpersistence::text || ' ' || relreplident::text || ' '
        || relrowsecurity || ' ' || coalesce(array_to_string(reloptions, ','), '')
    FROM pg_class WHERE oid = 'speech'::regclass
    UNION ALL
    SELECT 'privilege ' || CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(acl.grantee) END
        || ' ' || acl.privilege_type || ' ' || acl.is_grantable
    FROM pg_class, aclexplode(coalesce(relacl, acldefault('r', relowner))) AS acl
    WHERE pg_class.oid = 'speech'::regclass
    UNION ALL
    SELECT 'column ' || attname || ' ' || format_type(atttypid, atttypmod) || ' ' || attnotnull || ' '
        || attgenerated::text || ' ' || attidentity::text || ' ' || coalesce(pg_get_expr(adbin, adrelid), '')
        || ' ' || coalesce(array_to_string(attacl, ','), '')
    FROM pg_attribute LEFT JOIN pg_attrdef ON adrelid = attrelid AND adnum = attnum
    WHERE attrelid = 'speech'::regclass AND attnum > 0 AND NOT attisdropped
    UNION ALL
    SELECT 'index ' || pg_get_indexdef(indexrelid) FROM pg_index WHERE indrelid = 'speech'::regclass
    UNION ALL
    SELECT 'constraint ' || conname || ' ' || pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'speech'::regclass
    UNION ALL
    SELECT 'referenced by ' || conrelid::regclass::text || ' ' || conname FROM pg_constraint WHERE confrelid = 'speech'::regclass
    UNION ALL
    SELECT 'trigger ' || pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid = 'speech'::regclass AND NOT tgisinternal
    UNION ALL
    SELECT 'policy ' || polname FROM pg_policy WHERE polrelid = 'speech'::regclass
    UNION ALL
    SELECT 'publication ' || pubname FROM pg_publication_tables WHERE schemaname = 'public' AND tablename = 'speech'
    UNION ALL
    SELECT 'sequence ' || pg_get_serial_sequence('speech', 'id')
    """
)
_COPIED_COLUMNS = sa.text(
    """
    SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum)
    FROM pg_attribute
    WHERE attrelid = 'speech'::regclass AND attnum > 0 AND NOT attisdropped AND attgenerated = ''
    """
)
_COPY_GRANTS = sa.text(
    """
    SELECT CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(acl.grantee)) END,
        acl.privilege_type, acl.is_grantable
    FROM pg_class, aclexplode(relacl) AS acl
    WHERE pg_class.oid = 'speech'::regclass AND acl.grantee <> pg_class.relowner
    """
)
_COPY_COLUMN_GRANTS = sa.text(
    """
    SELECT quote_ident(attname), CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(acl.grantee)) END,
        acl.privilege_type, acl.is_grantable
    FROM pg_class
    JOIN pg_attribute ON attrelid = pg_class.oid
    CROSS JOIN aclexplode(attacl) AS acl
    WHERE pg_class.oid = 'speech'::regclass AND attnum > 0 AND NOT attisdropped AND acl.grantee <> pg_class.relowner
    ORDER BY attnum
    """
)
# NOTE: each side is summed as row hashes rather than joined or sorted, because under work_mem 2MB a full join of the two tables spilled 2.3 GB of temporary files and a sorted hash 0.8 GB (migration c93f77e499cc)
_ROWS_CHECKSUM = """
    SELECT count(*), sum(('x' || left(row_hash, 16))::bit(64)::bigint::numeric),
        sum(('x' || right(row_hash, 16))::bit(64)::bigint::numeric)
    FROM (SELECT md5(ROW({columns})::text) AS row_hash FROM {table}) AS row_hashes
"""


def _get_speech_shape() -> set[str]:
    return set(op.get_bind().execute(_SPEECH_SHAPE).scalars())


def _copy_grants() -> None:
    for grantee, privilege, is_grantable in op.get_bind().execute(_COPY_GRANTS).all():
        grant_option = " WITH GRANT OPTION" if is_grantable else ""
        op.execute(f"GRANT {privilege} ON speech_new TO {grantee}{grant_option}")
    # NOTE: LIKE copies no column grants, and production grants UPDATE (speaker_id) to hansard_refresh (docs/refresh.md); the 31 Oct copy 82478ba59541 lost it and the 13 Nov refresh failed on it
    for column, grantee, privilege, is_grantable in (
        op.get_bind().execute(_COPY_COLUMN_GRANTS).all()
    ):
        grant_option = " WITH GRANT OPTION" if is_grantable else ""
        op.execute(
            f"GRANT {privilege} ({column}) ON speech_new TO {grantee}{grant_option}"
        )


def _validate_copy(copied_columns: str) -> None:
    rows_checksum = tuple(
        op.get_bind()
        .execute(sa.text(_ROWS_CHECKSUM.format(columns=copied_columns, table="speech")))
        .one()
    )
    copy_rows_checksum = tuple(
        op.get_bind()
        .execute(
            sa.text(_ROWS_CHECKSUM.format(columns=copied_columns, table="speech_new"))
        )
        .one()
    )
    if rows_checksum != copy_rows_checksum:
        raise RuntimeError(
            f"speech {rows_checksum} and its copy {copy_rows_checksum} differ"
        )


def _try_lock_swap_tables() -> bool:
    try:
        with op.get_bind().begin_nested():
            op.execute("LOCK TABLE report, speaker, speech IN ACCESS EXCLUSIVE MODE")
    except OperationalError as error:
        if getattr(error.orig, "pgcode", None) != _LOCK_NOT_AVAILABLE:
            raise
        return False
    return True


def _lock_swap_tables() -> None:
    # NOTE: DROP TABLE speech takes ACCESS EXCLUSIVE on report and speaker too, to drop speech's foreign key triggers there, and a report page holds report while it waits for speech; a swap that held speech while it waited for report lost the whole copy to that deadlock on a toy database. All three are taken in a report page's order, in short tries rolled back to a savepoint, so the migration never waits long enough to be cancelled and readers queue behind a try for at most 0.3 s
    op.execute(f"SET LOCAL lock_timeout = '{_SWAP_LOCK_TIMEOUT}'")
    for _ in range(_SWAP_LOCK_TRIES):
        if _try_lock_swap_tables():
            op.execute(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'")
            return
        time.sleep(_SWAP_LOCK_RETRY_SECONDS)
    raise RuntimeError(
        f"report, speaker and speech were never all free of readers in {_SWAP_LOCK_TRIES} tries"
    )


def _get_shape_without_transcript_tsv(shape: set[str]) -> set[str]:
    return {line for line in shape if not line.startswith(_TRANSCRIPT_TSV_SHAPE_PREFIX)}


def _validate_swapped_shape(shape_before: set[str]) -> None:
    shape_after = _get_speech_shape()
    lost = sorted(
        _get_shape_without_transcript_tsv(shape_before)
        - _get_shape_without_transcript_tsv(shape_after)
    )
    added = sorted(
        _get_shape_without_transcript_tsv(shape_after)
        - _get_shape_without_transcript_tsv(shape_before)
    )
    if lost or added:
        raise RuntimeError(f"The copy lost {lost} and added {added}")
    if shape_before - shape_after == set():
        raise RuntimeError("The copy kept the old transcript_tsv expression")


def _swap_in_speech_copy(transcript_tsv_expression: str) -> None:
    # NOTE: speech is copied rather than altered in place, because SET EXPRESSION rewrites the table and its six indexes under an ACCESS EXCLUSIVE lock, which stops every report page and search for the whole rewrite; the copy holds a SHARE lock, so readers go on and only writers wait (migration c93f77e499cc, ADR 0010)
    op.execute(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'")
    op.execute(f"SET LOCAL statement_timeout = '{_COPY_STATEMENT_TIMEOUT}'")
    op.execute("LOCK TABLE speech IN SHARE MODE")
    shape_before = _get_speech_shape()
    copied_columns = op.get_bind().execute(_COPIED_COLUMNS).scalar_one()

    op.execute("CREATE TABLE speech_new (LIKE speech INCLUDING ALL EXCLUDING INDEXES)")
    op.execute(
        f"ALTER TABLE speech_new ALTER COLUMN transcript_tsv SET EXPRESSION AS ({transcript_tsv_expression})"
    )
    op.execute(
        f"INSERT INTO speech_new ({copied_columns}) SELECT {copied_columns} FROM speech"
    )
    op.execute("ALTER TABLE speech_new ADD CONSTRAINT speech_new_pkey PRIMARY KEY (id)")
    op.execute("CREATE INDEX ix_speech_new_report_id ON speech_new (report_id)")
    op.execute(
        "CREATE INDEX ix_speech_new_speaker_id ON speech_new (speaker_id, sitting_date, id) INCLUDE (report_id, speaker)"
    )
    op.execute(
        "CREATE INDEX ix_speech_new_transcript_tsv_rum ON speech_new "
        "USING rum (transcript_tsv rum_tsvector_ops, report_type rum_varchar_ops)"
    )
    op.execute(
        "CREATE INDEX ix_speech_new_transcript_tsv ON speech_new USING gin (transcript_tsv)"
    )
    op.execute(
        "CREATE INDEX ix_speech_new_transcript_tsv_sitting_date_rum ON speech_new "
        "USING rum (transcript_tsv rum_tsvector_addon_ops, report_type rum_varchar_ops, sitting_date) "
        "WITH (attach = 'sitting_date', to = 'transcript_tsv')"
    )
    op.execute(
        "ALTER TABLE speech_new ADD CONSTRAINT speech_new_report_id_fkey FOREIGN KEY (report_id) REFERENCES report (id)"
    )
    op.execute(
        "ALTER TABLE speech_new ADD CONSTRAINT speech_new_speaker_id_fkey FOREIGN KEY (speaker_id) REFERENCES speaker (id)"
    )
    _copy_grants()
    _validate_copy(copied_columns)
    # NOTE: analysed before the swap, because the statistics follow the table through the rename and readers wait while the swap holds its lock
    op.execute("ANALYZE speech_new")

    _lock_swap_tables()
    # NOTE: the sequence moves first, because dropping speech would drop the sequence it owns
    op.execute("ALTER SEQUENCE speech_id_seq OWNED BY speech_new.id")
    op.execute("DROP TABLE speech")
    op.execute("ALTER TABLE speech_new RENAME TO speech")
    for copy_index_name, index_name in _COPY_INDEX_NAME_TO_INDEX_NAME.items():
        op.execute(f"ALTER INDEX {copy_index_name} RENAME TO {index_name}")
    for (
        copy_constraint_name,
        constraint_name,
    ) in _COPY_CONSTRAINT_NAME_TO_CONSTRAINT_NAME.items():
        op.execute(
            f"ALTER TABLE speech RENAME CONSTRAINT {copy_constraint_name} TO {constraint_name}"
        )
    _validate_swapped_shape(shape_before)


def _vacuum_analyze_speech() -> None:
    # NOTE: the copy leaves speech with an empty visibility map, so index-only scans read the heap until VACUUM; VACUUM cannot run inside the migration's transaction
    with op.get_context().autocommit_block():
        op.execute("VACUUM (ANALYZE) speech")


def upgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "This migration checks the copy of speech it builds, so it runs online only"
        )
    # NOTE: no VACUUM here, because its autocommit block would commit the swap before Alembic writes this revision, and a failure after it would leave the split under the old revision; 7d44c2295c51 vacuums speech first instead
    _swap_in_speech_copy(_TRANSCRIPT_TSV_SPLIT)


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "This migration checks the copy of speech it builds, so it runs online only"
        )
    _swap_in_speech_copy(_TRANSCRIPT_TSV_JOINED)
    _vacuum_analyze_speech()

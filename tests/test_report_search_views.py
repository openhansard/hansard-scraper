import io
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, SQLModel

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from crud.report_search import REPORT_SEARCH_VIEW_NAMES, CRUDReportSearch
from enums import ReportType
from tests.bill_seed import seed_bill_report
from tests.report_search_views import (
    copy_report_search_fact_grants,
    drop_report_search_views,
    get_report_search_wildcard_word_statements,
    swap_report_search_fact,
    swap_report_search_word,
)

_ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"
_DOWN_REVISION = "711e4cf78235"
_REVISION = "d4a91c7e5b28"
_WIDEN_DOWN_REVISION = "9ab48fdf592a"
_WIDEN_REVISION = "f8a4c2e19b37"
_FACT_DOWN_REVISION = _WIDEN_REVISION
_FACT_REVISION = "a7c3e5f1b92d"
_FACT_WIDEN_DOWN_REVISION = _FACT_REVISION
_FACT_WIDEN_REVISION = "b6e1d9a4c0f2"
_WILDCARD_DOWN_REVISION = _FACT_WIDEN_REVISION
_WILDCARD_REVISION = "b3d7e1f90a26"
_INITIAL_VIEW_COUNT = 2
_SITTING_DATE = datetime(2025, 3, 5)
_FIRST_TEXT = "Housing grants help families."
_SECOND_TEXT = "Housing rules change slowly."
_THIRD_TEXT = "Hawker centres need rent relief."
_VIEW_NAMES = frozenset(REPORT_SEARCH_VIEW_NAMES)
_CURRENT_SCHEMA_STATEMENT = text("SELECT current_schema()")
_VIEW_EXISTS_STATEMENT = text("SELECT to_regclass(:name) IS NOT NULL")
_AGGREGATE_EXISTS_STATEMENT = text(
    "SELECT EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'tsvector_agg' "
    "AND pronamespace = current_schema()::regnamespace)"
)
_INDEX_NAMES_STATEMENT = text(
    "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema() "
    "AND tablename IN ('report_search', 'report_search_word', 'report_search_wildcard_word')"
)


def _seed_reports(session: Session) -> dict[str, int]:
    return {
        "first": seed_bill_report(
            session,
            "bill-1#",
            ReportType.BILL,
            _SITTING_DATE,
            "Housing Bill",
            [_FIRST_TEXT, _SECOND_TEXT],
        ),
        "second": seed_bill_report(
            session,
            "bill-2#",
            ReportType.BILL,
            _SITTING_DATE,
            "Hawker Rent",
            [_THIRD_TEXT],
        ),
        "textless": seed_bill_report(
            session, "bill-3#", ReportType.BILL, _SITTING_DATE, "Adjournment", []
        ),
    }


def _refresh(session: Session) -> None:
    CRUDReportSearch(session).refresh_views(REPORT_SEARCH_VIEW_NAMES)
    session.commit()


def _get_search_tsv(session: Session, report_id: int) -> str:
    return session.execute(
        text("SELECT search_tsv::text FROM report_search WHERE report_id = :report_id"),
        {"report_id": report_id},
    ).scalar_one()


def test_report_search_has_one_row_for_each_report_with_or_without_text(
    scratch_session: Session,
) -> None:
    report_ids = _seed_reports(scratch_session)

    _refresh(scratch_session)

    rows = scratch_session.execute(
        text("SELECT report_id, character_count FROM report_search ORDER BY report_id")
    ).all()
    assert rows == [
        (report_ids["first"], len(_FIRST_TEXT) + len(_SECOND_TEXT)),
        (report_ids["second"], len(_THIRD_TEXT)),
        (report_ids["textless"], 0),
    ]


def test_report_search_vector_weights_the_title_and_keeps_the_paragraph_order(
    scratch_session: Session,
) -> None:
    report_ids = _seed_reports(scratch_session)

    _refresh(scratch_session)

    first_vector = _get_search_tsv(scratch_session, report_ids["first"])
    assert "'bill':2A" in first_vector
    assert "'grant':" in first_vector
    assert "'rule':" in first_vector
    # NOTE: "housing" is in the title and in both paragraphs, so its title position comes first and the paragraph positions are the lowest weight
    assert "'hous':1A," in first_vector
    textless_vector = _get_search_tsv(scratch_session, report_ids["textless"])
    assert "'adjourn':1A" in textless_vector
    assert "D" not in textless_vector
    first_paragraph_position = scratch_session.execute(
        text(
            "SELECT (ts_rank_cd(search_tsv, to_tsquery('english', 'grant <-> help')) > 0) "
            "FROM report_search WHERE report_id = :report_id"
        ),
        {"report_id": report_ids["first"]},
    ).scalar_one()
    assert first_paragraph_position


def test_report_search_word_counts_the_reports_that_hold_each_word(
    scratch_session: Session,
) -> None:
    _seed_reports(scratch_session)

    _refresh(scratch_session)

    word_rows = scratch_session.execute(
        text("SELECT lexeme, report_count FROM report_search_word")
    ).all()
    lexeme_to_report_count: dict[str, int] = {
        word_row.lexeme: word_row.report_count for word_row in word_rows
    }
    assert lexeme_to_report_count["hous"] == 1
    assert lexeme_to_report_count["hawker"] == 1
    assert lexeme_to_report_count["adjourn"] == 1
    assert "the" not in lexeme_to_report_count


def test_report_search_word_keeps_ascending_report_ids_and_mention_counts(
    scratch_session: Session,
) -> None:
    report_ids = _seed_reports(scratch_session)
    third_report_id = seed_bill_report(
        scratch_session,
        "bill-4#",
        ReportType.BILL,
        _SITTING_DATE,
        "Housing Policy",
        ["Housing relief helps families."],
    )
    _refresh(scratch_session)

    word_rows = scratch_session.execute(
        text(
            "SELECT lexeme, report_count, report_ids, mention_counts "
            "FROM report_search_word ORDER BY lexeme"
        )
    ).all()
    lexeme_to_word = {
        word_row.lexeme: (
            word_row.report_count,
            word_row.report_ids,
            word_row.mention_counts,
        )
        for word_row in word_rows
    }
    assert lexeme_to_word["hous"] == (
        2,
        [report_ids["first"], third_report_id],
        [3, 2],
    )
    assert lexeme_to_word["famili"] == (
        2,
        [report_ids["first"], third_report_id],
        [1, 1],
    )
    expected_rows = scratch_session.execute(
        text(
            "SELECT word.lexeme, count(*)::integer AS report_count, "
            "array_agg(report_search.report_id ORDER BY report_search.report_id) AS report_ids, "
            "array_agg(cardinality(word.positions)::smallint ORDER BY report_search.report_id) AS mention_counts "
            "FROM report_search, unnest(report_search.search_tsv) AS word "
            "GROUP BY word.lexeme ORDER BY word.lexeme"
        )
    ).all()
    assert word_rows == expected_rows


def test_a_text_write_reaches_the_views_at_the_next_refresh(
    scratch_session: Session,
) -> None:
    report_ids = _seed_reports(scratch_session)
    _refresh(scratch_session)
    scratch_session.execute(
        text("UPDATE speech SET transcript = :transcript WHERE report_id = :report_id"),
        {"transcript": "Hawker rent again", "report_id": report_ids["first"]},
    )
    scratch_session.commit()
    stale_vector = _get_search_tsv(scratch_session, report_ids["first"])

    _refresh(scratch_session)

    assert "'hawker'" not in stale_vector
    assert "'hawker'" in _get_search_tsv(scratch_session, report_ids["first"])


def test_the_word_view_reads_the_report_view_directly_without_ts_stat(
    scratch_session: Session,
) -> None:
    definition = scratch_session.execute(
        text("SELECT pg_get_viewdef('report_search_word'::regclass)")
    ).scalar_one()

    assert "unnest(" in definition
    assert "report_search" in definition
    assert "ts_stat" not in definition


def test_a_refresh_under_the_search_path_postgres_17_sets_still_reads_the_report_view(
    scratch_session: Session,
) -> None:
    _seed_reports(scratch_session)
    _refresh(scratch_session)
    schema = scratch_session.execute(_CURRENT_SCHEMA_STATEMENT).scalar_one()
    scratch_session.execute(text("SET LOCAL search_path = pg_catalog, pg_temp"))

    scratch_session.execute(
        text(f'REFRESH MATERIALIZED VIEW CONCURRENTLY "{schema}".report_search_word')
    )
    scratch_session.commit()

    assert scratch_session.execute(
        text(f'SELECT count(*) FROM "{schema}".report_search_word')
    ).scalar_one()


def test_the_views_have_the_unique_and_gin_indexes_a_concurrent_refresh_needs(
    scratch_session: Session,
) -> None:
    index_names = set(scratch_session.execute(_INDEX_NAMES_STATEMENT).scalars())

    assert index_names == {
        "ix_report_search_report_id",
        "ix_report_search_search_tsv",
        "ix_report_search_wildcard_word_word",
        "ix_report_search_word_lexeme",
    }


def test_the_downgrade_drops_every_view_and_the_aggregate(
    scratch_engine: Engine,
) -> None:
    with scratch_engine.connect() as connection:
        transaction = connection.begin()
        schema = connection.execute(_CURRENT_SCHEMA_STATEMENT).scalar_one()
        try:
            drop_report_search_views(connection, schema)

            for view_name in REPORT_SEARCH_VIEW_NAMES:
                assert not connection.execute(
                    _VIEW_EXISTS_STATEMENT, {"name": view_name}
                ).scalar_one()
            assert not connection.execute(_AGGREGATE_EXISTS_STATEMENT).scalar_one()
        finally:
            transaction.rollback()
        for view_name in REPORT_SEARCH_VIEW_NAMES:
            assert connection.execute(
                _VIEW_EXISTS_STATEMENT, {"name": view_name}
            ).scalar_one()


def test_the_views_have_no_model_and_the_metadata_comparison_does_not_report_them(
    scratch_engine: Engine,
) -> None:
    assert not _VIEW_NAMES & {table.name for table in SQLModel.metadata.sorted_tables}

    with scratch_engine.connect() as connection:
        diffs = compare_metadata(
            MigrationContext.configure(connection), SQLModel.metadata
        )

    assert not [diff for diff in diffs if "report_search" in repr(diff)]


def test_a_view_refresh_without_the_unique_index_is_refused(
    scratch_engine: Engine,
) -> None:
    with scratch_engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("DROP INDEX ix_report_search_report_id"))
            with pytest.raises(DBAPIError, match="unique index"):
                connection.execute(
                    text("REFRESH MATERIALIZED VIEW CONCURRENTLY report_search")
                )
        finally:
            transaction.rollback()


def _get_sql(from_revision: str, to_revision: str, is_upgrade: bool) -> str:
    output = io.StringIO()
    config = Config(str(_ALEMBIC_INI), output_buffer=output)
    if is_upgrade:
        command.upgrade(config, f"{from_revision}:{to_revision}", sql=True)
    else:
        command.downgrade(config, f"{from_revision}:{to_revision}", sql=True)
    return output.getvalue()


def test_the_upgrade_builds_two_views_and_the_aggregate_in_public() -> None:
    upgrade_sql = _get_sql(_DOWN_REVISION, _REVISION, True)

    assert upgrade_sql.count("CREATE MATERIALIZED VIEW") == _INITIAL_VIEW_COUNT
    assert upgrade_sql.count("WITH DATA") == _INITIAL_VIEW_COUNT
    assert upgrade_sql.count("CREATE AGGREGATE") == 1
    assert upgrade_sql.count("CREATE UNIQUE INDEX") == _INITIAL_VIEW_COUNT
    assert upgrade_sql.count("USING gin (search_tsv)") == 1
    assert "ts_stat('SELECT search_tsv FROM \"public\".report_search')" in upgrade_sql
    assert "CREATE TABLE" not in upgrade_sql


def test_the_downgrade_drops_what_the_upgrade_creates() -> None:
    downgrade_sql = _get_sql(_REVISION, _DOWN_REVISION, False)

    assert downgrade_sql.count("DROP MATERIALIZED VIEW") == _INITIAL_VIEW_COUNT
    assert downgrade_sql.count("DROP AGGREGATE") == 1
    word_drop = downgrade_sql.index('"public".report_search_word')
    report_drop = downgrade_sql.index('"public".report_search;')
    assert word_drop < report_drop


def test_swap_report_search_word_preserves_grants_and_swaps_columns(
    scratch_engine: Engine,
) -> None:
    with scratch_engine.connect() as connection:
        transaction = connection.begin()
        schema = connection.execute(_CURRENT_SCHEMA_STATEMENT).scalar_one()
        try:
            connection.execute(text("GRANT SELECT ON report_search_word TO PUBLIC"))

            swap_report_search_word(connection, schema, is_upgrade=False)

            downgraded_columns = list(
                connection.execute(
                    text(
                        "SELECT attname FROM pg_attribute "
                        "WHERE attrelid = 'report_search_word'::regclass AND attnum > 0 AND NOT attisdropped "
                        "ORDER BY attnum"
                    )
                ).scalars()
            )
            assert downgraded_columns == ["lexeme", "report_count"]
            has_public_select = connection.execute(
                text(
                    "SELECT EXISTS ("
                    "SELECT 1 FROM pg_class, aclexplode(relacl) AS acl "
                    "WHERE oid = 'report_search_word'::regclass AND acl.grantee = 0 AND acl.privilege_type = 'SELECT'"
                    ")"
                )
            ).scalar_one()
            assert has_public_select

            swap_report_search_word(connection, schema, is_upgrade=True)

            upgraded_columns = list(
                connection.execute(
                    text(
                        "SELECT attname FROM pg_attribute "
                        "WHERE attrelid = 'report_search_word'::regclass AND attnum > 0 AND NOT attisdropped "
                        "ORDER BY attnum"
                    )
                ).scalars()
            )
            assert upgraded_columns == [
                "lexeme",
                "report_count",
                "report_ids",
                "mention_counts",
            ]
            has_public_select = connection.execute(
                text(
                    "SELECT EXISTS ("
                    "SELECT 1 FROM pg_class, aclexplode(relacl) AS acl "
                    "WHERE oid = 'report_search_word'::regclass AND acl.grantee = 0 AND acl.privilege_type = 'SELECT'"
                    ")"
                )
            ).scalar_one()
            assert has_public_select
            assert "ix_report_search_word_lexeme" in set(
                connection.execute(_INDEX_NAMES_STATEMENT).scalars()
            )
        finally:
            transaction.rollback()


def test_widening_migration_refuses_offline_sql_and_keeps_one_head() -> None:
    assert len(ScriptDirectory.from_config(Config(str(_ALEMBIC_INI))).get_heads()) == 1
    with pytest.raises(RuntimeError, match="online only"):
        _get_sql(_WIDEN_DOWN_REVISION, _WIDEN_REVISION, True)
    with pytest.raises(RuntimeError, match="online only"):
        _get_sql(_WIDEN_REVISION, _WIDEN_DOWN_REVISION, False)


def test_the_views_refresh_in_the_order_the_fact_and_word_rows_need() -> None:
    assert REPORT_SEARCH_VIEW_NAMES == (
        "report_search",
        "report_search_fact",
        "report_search_word",
        "report_search_wildcard_word",
    )


def test_report_search_fact_has_one_row_for_each_report_with_the_columns_the_ranking_reads(
    scratch_session: Session,
) -> None:
    report_ids = _seed_reports(scratch_session)
    _refresh(scratch_session)

    fact_rows = scratch_session.execute(
        text(
            "SELECT report_id, character_count, sitting_date, title, title_tsv "
            "FROM report_search_fact ORDER BY report_id"
        )
    ).all()

    expected_rows = scratch_session.execute(
        text(
            "SELECT report_search.report_id, report_search.character_count, report.sitting_date, "
            "report.title, report.title_tsv "
            "FROM report_search JOIN report ON report.id = report_search.report_id "
            "ORDER BY report_search.report_id"
        )
    ).all()
    assert fact_rows == expected_rows
    assert [fact_row.report_id for fact_row in fact_rows] == sorted(report_ids.values())
    assert [fact_row.character_count for fact_row in fact_rows] == [
        len(_FIRST_TEXT) + len(_SECOND_TEXT),
        len(_THIRD_TEXT),
        0,
    ]


def test_report_search_fact_keeps_a_deleted_report_and_an_old_title_until_the_next_refresh(
    scratch_session: Session,
) -> None:
    report_ids = _seed_reports(scratch_session)
    _refresh(scratch_session)
    scratch_session.execute(
        text("UPDATE report SET title = 'Rent Relief' WHERE id = :report_id"),
        {"report_id": report_ids["second"]},
    )
    scratch_session.execute(
        text("DELETE FROM speech WHERE report_id = :report_id"),
        {"report_id": report_ids["textless"]},
    )
    scratch_session.execute(
        text("DELETE FROM report WHERE id = :report_id"),
        {"report_id": report_ids["textless"]},
    )
    scratch_session.commit()

    stale_rows = {
        row.report_id: row.title
        for row in scratch_session.execute(
            text("SELECT report_id, title FROM report_search_fact")
        )
    }

    assert stale_rows[report_ids["second"]] == "Hawker Rent"
    assert report_ids["textless"] in stale_rows

    _refresh(scratch_session)

    fresh_rows = {
        row.report_id: row.title
        for row in scratch_session.execute(
            text("SELECT report_id, title FROM report_search_fact")
        )
    }
    assert fresh_rows[report_ids["second"]] == "Rent Relief"
    assert report_ids["textless"] not in fresh_rows


def test_the_fact_view_has_the_unique_index_a_concurrent_refresh_needs(
    scratch_session: Session,
) -> None:
    index_names = set(
        scratch_session.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema() "
                "AND tablename = 'report_search_fact'"
            )
        ).scalars()
    )

    assert index_names == {"ix_report_search_fact_report_id"}


def test_the_fact_view_reads_the_report_view_directly(
    scratch_session: Session,
) -> None:
    definition = scratch_session.execute(
        text("SELECT pg_get_viewdef('report_search_fact'::regclass)")
    ).scalar_one()

    assert "report_search" in definition


def test_the_fact_view_gets_the_grants_report_search_has(
    scratch_engine: Engine,
) -> None:
    with scratch_engine.connect() as connection:
        transaction = connection.begin()
        schema = connection.execute(_CURRENT_SCHEMA_STATEMENT).scalar_one()
        try:
            connection.execute(text("GRANT SELECT ON report_search TO PUBLIC"))

            copy_report_search_fact_grants(connection, schema)

            has_public_select = connection.execute(
                text(
                    "SELECT EXISTS ("
                    "SELECT 1 FROM pg_class, aclexplode(relacl) AS acl "
                    "WHERE oid = 'report_search_fact'::regclass AND acl.grantee = 0 AND acl.privilege_type = 'SELECT'"
                    ")"
                )
            ).scalar_one()
            assert has_public_select
        finally:
            transaction.rollback()


def test_the_fact_migration_refuses_offline_sql_and_keeps_one_head() -> None:
    assert len(ScriptDirectory.from_config(Config(str(_ALEMBIC_INI))).get_heads()) == 1
    with pytest.raises(RuntimeError, match="online only"):
        _get_sql(_FACT_DOWN_REVISION, _FACT_REVISION, True)
    with pytest.raises(RuntimeError, match="online only"):
        _get_sql(_FACT_REVISION, _FACT_DOWN_REVISION, False)


def test_report_search_fact_carries_the_parliament_and_report_type_the_filters_read(
    scratch_session: Session,
) -> None:
    _seed_reports(scratch_session)
    _refresh(scratch_session)

    fact_rows = scratch_session.execute(
        text(
            "SELECT report_search_fact.report_id, report_search_fact.parliament_number, report_search_fact.report_type "
            "FROM report_search_fact ORDER BY report_search_fact.report_id"
        )
    ).all()

    expected_rows = scratch_session.execute(
        text(
            "SELECT report.id, report.parliament_number, report.report_type "
            "FROM report JOIN report_search ON report.id = report_search.report_id ORDER BY report.id"
        )
    ).all()
    assert fact_rows == expected_rows
    assert {fact_row.report_type for fact_row in fact_rows} == {ReportType.BILL}


def test_swap_report_search_fact_preserves_grants_index_and_swaps_columns(
    scratch_engine: Engine,
) -> None:
    columns_statement = text(
        "SELECT attname FROM pg_attribute "
        "WHERE attrelid = 'report_search_fact'::regclass AND attnum > 0 AND NOT attisdropped "
        "ORDER BY attnum"
    )
    has_public_select_statement = text(
        "SELECT EXISTS ("
        "SELECT 1 FROM pg_class, aclexplode(relacl) AS acl "
        "WHERE oid = 'report_search_fact'::regclass AND acl.grantee = 0 AND acl.privilege_type = 'SELECT'"
        ")"
    )
    with scratch_engine.connect() as connection:
        transaction = connection.begin()
        schema = connection.execute(_CURRENT_SCHEMA_STATEMENT).scalar_one()
        try:
            connection.execute(text("GRANT SELECT ON report_search_fact TO PUBLIC"))

            swap_report_search_fact(connection, schema, is_upgrade=False)

            assert list(connection.execute(columns_statement).scalars()) == [
                "report_id",
                "character_count",
                "sitting_date",
                "title",
                "title_tsv",
            ]
            assert connection.execute(has_public_select_statement).scalar_one()

            swap_report_search_fact(connection, schema, is_upgrade=True)

            assert list(connection.execute(columns_statement).scalars()) == [
                "report_id",
                "character_count",
                "sitting_date",
                "title",
                "title_tsv",
                "parliament_number",
                "report_type",
            ]
            assert connection.execute(has_public_select_statement).scalar_one()
            assert "ix_report_search_fact_report_id" in set(
                connection.execute(
                    text(
                        "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema() "
                        "AND tablename = 'report_search_fact'"
                    )
                ).scalars()
            )
        finally:
            transaction.rollback()


def test_the_fact_widening_migration_refuses_offline_sql_and_keeps_one_head() -> None:
    assert len(ScriptDirectory.from_config(Config(str(_ALEMBIC_INI))).get_heads()) == 1
    with pytest.raises(RuntimeError, match="online only"):
        _get_sql(_FACT_WIDEN_DOWN_REVISION, _FACT_WIDEN_REVISION, True)
    with pytest.raises(RuntimeError, match="online only"):
        _get_sql(_FACT_WIDEN_REVISION, _FACT_WIDEN_DOWN_REVISION, False)


def _get_wildcard_word_rows(
    session: Session,
) -> dict[str, tuple[list[int] | None, list[int] | None]]:
    return {
        row.word: (row.clean_ids, row.other_ids)
        for row in session.execute(
            text("SELECT word, clean_ids, other_ids FROM report_search_wildcard_word")
        )
    }


def test_the_wildcard_word_list_splits_each_words_reports_into_clean_and_other(
    scratch_session: Session,
) -> None:
    plain_report_id = seed_bill_report(
        scratch_session,
        "bill-5#",
        ReportType.BILL,
        _SITTING_DATE,
        "Employment Bill",
        ["Employment rules change. Fund re-employment of workers."],
    )
    marked_report_id = seed_bill_report(
        scratch_session,
        "bill-6#",
        ReportType.BILL,
        _SITTING_DATE,
        "Pay Bill",
        ["Staff re-employment and the workers' fund, and a/b split, e.g. $5.00."],
    )
    _refresh(scratch_session)

    rows = _get_wildcard_word_rows(scratch_session)

    assert rows["employment"] == ([plain_report_id], [marked_report_id])
    assert rows["workers"] == ([plain_report_id], [marked_report_id])
    assert rows["re"] == (None, [plain_report_id, marked_report_id])
    assert rows["fund"] == ([plain_report_id], [marked_report_id])
    assert "the" not in rows
    assert all(
        (clean_ids or []) == sorted(clean_ids or [])
        and (other_ids or []) == sorted(other_ids or [])
        for clean_ids, other_ids in rows.values()
    )


def test_a_word_holding_a_letter_that_lowercases_to_ascii_is_never_clean(
    scratch_session: Session,
) -> None:
    report_id = seed_bill_report(
        scratch_session,
        "bill-7#",
        ReportType.BILL,
        _SITTING_DATE,
        "Trade Bill",
        ["Trade with İstanbul grew by 5K units."],
    )
    _refresh(scratch_session)

    rows = _get_wildcard_word_rows(scratch_session)

    assert rows["istanbul"] == (None, [report_id])
    assert rows["5k"] == (None, [report_id])
    assert rows["trade"] == ([report_id], None)


def test_a_word_the_exact_pattern_cannot_hold_lists_every_report_as_other(
    scratch_session: Session,
) -> None:
    report_id = seed_bill_report(
        scratch_session,
        "bill-7#",
        ReportType.BILL,
        _SITTING_DATE,
        "Cafe Bill",
        ["The café bill and a thirty-letter word abcdefghijklmnopqrstuvwxyzabcd."],
    )
    _refresh(scratch_session)

    rows = _get_wildcard_word_rows(scratch_session)

    assert rows["café"] == (None, [report_id])
    assert rows["abcdefghijklmnopqrstuvwxyzabcd"] == (None, [report_id])


def test_the_wildcard_word_list_reads_the_report_view_and_refreshes_under_the_postgres_17_search_path(
    scratch_session: Session,
) -> None:
    _seed_reports(scratch_session)
    _refresh(scratch_session)
    schema = scratch_session.execute(_CURRENT_SCHEMA_STATEMENT).scalar_one()
    definition = scratch_session.execute(
        text("SELECT pg_get_viewdef('report_search_wildcard_word'::regclass)")
    ).scalar_one()
    scratch_session.execute(text("SET LOCAL search_path = pg_catalog, pg_temp"))

    scratch_session.execute(
        text(
            f'REFRESH MATERIALIZED VIEW CONCURRENTLY "{schema}".report_search_wildcard_word'
        )
    )
    scratch_session.commit()

    assert "report_search" in definition
    assert scratch_session.execute(
        text(f'SELECT count(*) FROM "{schema}".report_search_wildcard_word')
    ).scalar_one()


def test_the_wildcard_migration_builds_one_view_and_keeps_one_head() -> None:
    upgrade_sql = "\n".join(get_report_search_wildcard_word_statements("public", True))
    downgrade_sql = "\n".join(
        get_report_search_wildcard_word_statements("public", False)
    )

    assert upgrade_sql.count("CREATE MATERIALIZED VIEW") == 1
    assert upgrade_sql.count("WITH DATA") == 1
    assert upgrade_sql.count("CREATE UNIQUE INDEX") == 1
    assert downgrade_sql.count("DROP MATERIALIZED VIEW") == 1
    assert len(ScriptDirectory.from_config(Config(str(_ALEMBIC_INI))).get_heads()) == 1


def test_the_wildcard_migration_refuses_offline_sql() -> None:
    with pytest.raises(RuntimeError, match="online only"):
        _get_sql(_WILDCARD_DOWN_REVISION, _WILDCARD_REVISION, True)
    with pytest.raises(RuntimeError, match="online only"):
        _get_sql(_WILDCARD_REVISION, _WILDCARD_DOWN_REVISION, False)

import csv
import io
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import text
from sqlmodel import Session

from services.report_search_mask import LexemeMaskColumns
from utils.phrase_masks import get_signed_half

# NOTE: the split is Postgres's own, the class of characters the exact-wording pattern of the API reads, so a word is cut here where the phrase check cuts it
_SEGMENTS_STATEMENT = text(
    """
    SELECT report_id, regexp_replace(lower(segment), '[^[:alnum:]]+', ' ', 'g') AS segment
    FROM (
        SELECT report.id AS report_id, coalesce(report.title, '') AS segment
        FROM report
        WHERE report.id BETWEEN :first_report_id AND :last_report_id
        UNION ALL
        SELECT speech.report_id, speech.transcript
        FROM speech
        WHERE speech.report_id BETWEEN :first_report_id AND :last_report_id
    ) AS segments
    """
)
_TOKEN_LEXEMES_STATEMENT = text(
    """
    SELECT token, (tsvector_to_array(to_tsvector('pg_catalog.english', token)))[1]
    FROM unnest(CAST(:tokens AS text[])) AS token
    """
)
_STAGING_TABLE_STATEMENT = text(
    "CREATE TEMP TABLE report_search_word_mask_staging "
    "(LIKE report_search_word_mask) ON COMMIT DROP"
)
_UPSERT_STATEMENT = text(
    "INSERT INTO report_search_word_mask "
    "SELECT * FROM report_search_word_mask_staging "
    "ON CONFLICT (lexeme) DO UPDATE SET report_ids = EXCLUDED.report_ids, "
    "left_low = EXCLUDED.left_low, left_high = EXCLUDED.left_high, "
    "right_low = EXCLUDED.right_low, right_high = EXCLUDED.right_high"
)
_EMPTY_STALE_STATEMENT = text(
    "UPDATE report_search_word_mask SET report_ids = '{}', left_low = '{}', "
    "left_high = '{}', right_low = '{}', right_high = '{}' "
    "WHERE cardinality(report_ids) > 0 AND lexeme NOT IN "
    "(SELECT lexeme FROM report_search_word_mask_staging)"
)
_EMPTY_ALL_STATEMENT = text(
    "UPDATE report_search_word_mask SET report_ids = '{}', left_low = '{}', "
    "left_high = '{}', right_low = '{}', right_high = '{}' "
    "WHERE cardinality(report_ids) > 0"
)
_COPY_STATEMENT = (
    "COPY report_search_word_mask_staging "
    "(lexeme, report_ids, left_low, left_high, right_low, right_high) "
    "FROM STDIN WITH (FORMAT csv)"
)
_COPY_LEXEME_BATCH_SIZE = 50


@dataclass(frozen=True)
class SegmentRow:
    report_id: int
    segment: str


@dataclass(frozen=True)
class TokenLexemeRow:
    token: str
    lexeme: Optional[str]


def _get_array_literal(values: list[int]) -> str:
    return "{" + ",".join(map(str, values)) + "}"


class CRUDReportSearchMask:
    def __init__(self, session: Session):
        self.session = session

    def get_lexemes_by_report_count_at_least(self, report_count: int) -> list[str]:
        statement = text(
            "SELECT lexeme FROM report_search_word WHERE report_count >= :report_count"
        )
        return list(
            self.session.execute(statement, {"report_count": report_count}).scalars()
        )

    def get_all_report_ids_from_report_search_fact(self) -> list[int]:
        statement = text("SELECT report_id FROM report_search_fact ORDER BY report_id")
        return list(self.session.execute(statement).scalars())

    def get_segment_rows_by_report_id_between(
        self, first_report_id: int, last_report_id: int
    ) -> list[SegmentRow]:
        return [
            SegmentRow(*row)
            for row in self.session.execute(
                _SEGMENTS_STATEMENT,
                {
                    "first_report_id": first_report_id,
                    "last_report_id": last_report_id,
                },
            ).all()
        ]

    def get_token_lexeme_rows_by_tokens(
        self, tokens: list[str]
    ) -> list[TokenLexemeRow]:
        return [
            TokenLexemeRow(*row)
            for row in self.session.execute(
                _TOKEN_LEXEMES_STATEMENT, {"tokens": tokens}
            ).all()
        ]

    # NOTE: the rows are copied into a temporary table and written over the old ones, with no DELETE and no lock a reader waits on, because the refresh run issues no DELETE and a TRUNCATE would hold the table from the API until the commit; a lexeme the build no longer holds keeps its row with empty arrays, which the API reads as no filter; COPY reads signed 64-bit halves, and the arrays hold them unsigned until here
    def replace_all_by_copy(
        self, lexeme_to_columns: dict[str, LexemeMaskColumns]
    ) -> None:
        self.session.execute(_STAGING_TABLE_STATEMENT)
        cursor = self.session.connection().connection.cursor()
        lexemes = list(lexeme_to_columns)
        for batch_start in range(0, len(lexemes), _COPY_LEXEME_BATCH_SIZE):
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            for lexeme in lexemes[batch_start : batch_start + _COPY_LEXEME_BATCH_SIZE]:
                columns = lexeme_to_columns[lexeme]
                writer.writerow(
                    (
                        lexeme,
                        _get_array_literal(columns.report_ids.tolist()),
                        _get_array_literal(
                            [get_signed_half(mask) for mask in columns.left_low]
                        ),
                        _get_array_literal(
                            [get_signed_half(mask) for mask in columns.left_high]
                        ),
                        _get_array_literal(
                            [get_signed_half(mask) for mask in columns.right_low]
                        ),
                        _get_array_literal(
                            [get_signed_half(mask) for mask in columns.right_high]
                        ),
                    )
                )
            buffer.seek(0)
            cursor.copy_expert(_COPY_STATEMENT, buffer)
        self.session.execute(_UPSERT_STATEMENT)
        self.session.execute(_EMPTY_STALE_STATEMENT)

    # NOTE: a row with empty arrays is read by the API as no filter, so an emptied table answers every phrase as it was answered before the masks
    def empty_all(self) -> None:
        self.session.execute(_EMPTY_ALL_STATEMENT)

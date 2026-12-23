from concurrent.futures import ThreadPoolExecutor

from sqlmodel import Session

from crud.report_search_mask import CRUDReportSearchMask
from logs import logger
from services.report_search_mask import (
    LexemeMaskColumns,
    get_lexeme_to_report_mask,
)

_MIN_REPORT_COUNT = 3_000
_REPORT_CHUNK_SIZE = 500


def _get_report_id_to_segments(
    session: Session, chunk_report_ids: list[int]
) -> dict[int, list[list[str]]]:
    report_id_to_segments: dict[int, list[list[str]]] = {
        report_id: [] for report_id in chunk_report_ids
    }
    for segment_row in CRUDReportSearchMask(
        session
    ).get_segment_rows_by_report_id_between(chunk_report_ids[0], chunk_report_ids[-1]):
        if segment_row.report_id in report_id_to_segments:
            report_id_to_segments[segment_row.report_id].append(
                segment_row.segment.split()
            )
    return report_id_to_segments


# NOTE: the next chunk is read on a second connection while this one is read through, because the read is a third of the build
def _get_chunk_report_id_to_segments(
    session: Session, report_ids: list[int], chunk_start: int
) -> dict[int, list[list[str]]]:
    with Session(session.get_bind()) as read_session:
        return _get_report_id_to_segments(
            read_session, report_ids[chunk_start : chunk_start + _REPORT_CHUNK_SIZE]
        )


# NOTE: the masks are rebuilt whole after the report search views, and written over the old rows in one transaction, so readers see the old rows until the commit; a lexeme that holds fewer reports than the floor gets no row, and the API reads a lexeme with no row, or with empty arrays, as no filter
def populate_report_search_masks(session: Session) -> int:
    lexemes = frozenset(
        CRUDReportSearchMask(session).get_lexemes_by_report_count_at_least(
            _MIN_REPORT_COUNT
        )
    )
    report_ids = CRUDReportSearchMask(
        session
    ).get_all_report_ids_from_report_search_fact()
    looked_up_tokens: set[str] = set()
    anchor_token_to_lexeme: dict[str, str] = {}
    gram_to_mask: dict[tuple[str, ...], int] = {}
    lexeme_to_columns: dict[str, LexemeMaskColumns] = {
        lexeme: LexemeMaskColumns() for lexeme in lexemes
    }
    chunk_starts = range(0, len(report_ids), _REPORT_CHUNK_SIZE)
    with ThreadPoolExecutor(max_workers=1) as executor:
        next_chunk = executor.submit(
            _get_chunk_report_id_to_segments, session, report_ids, 0
        )
        for chunk_start in chunk_starts:
            report_id_to_segments = next_chunk.result()
            if chunk_start + _REPORT_CHUNK_SIZE < len(report_ids):
                next_chunk = executor.submit(
                    _get_chunk_report_id_to_segments,
                    session,
                    report_ids,
                    chunk_start + _REPORT_CHUNK_SIZE,
                )
            new_tokens = {
                token
                for segments in report_id_to_segments.values()
                for tokens in segments
                for token in tokens
                if token not in looked_up_tokens
            }
            for token_lexeme_row in CRUDReportSearchMask(
                session
            ).get_token_lexeme_rows_by_tokens(sorted(new_tokens)):
                if token_lexeme_row.lexeme in lexemes:
                    anchor_token_to_lexeme[token_lexeme_row.token] = (
                        token_lexeme_row.lexeme
                    )
            looked_up_tokens.update(new_tokens)
            for report_id, segments in report_id_to_segments.items():
                for lexeme, report_mask in get_lexeme_to_report_mask(
                    segments, anchor_token_to_lexeme, gram_to_mask
                ).items():
                    lexeme_to_columns[lexeme].append(report_id, report_mask)
    CRUDReportSearchMask(session).replace_all_by_copy(
        {
            lexeme: columns
            for lexeme, columns in lexeme_to_columns.items()
            if len(columns.report_ids) > 0
        }
    )
    logger.info(
        f"Rebuilt the report search masks for {len(lexemes)} lexemes over {len(report_ids)} reports"
    )
    return len(lexemes)

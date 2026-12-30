#!/usr/bin/env bash
# Rebuild the database from a stored copy's raw SPRS rows, with no request to SPRS: the README's
# Setup steps 1 to 4 with step 1's search replaced by a copy of the two raw response tables, then
# the apply scripts in the order of docs/scripts.md. docs/rebuild.md describes a run.
#
# Usage: rebuild.sh [first_step] [last_step]
#        rebuild.sh --list   prints every numbered step and runs none, with no database connection
#   SOURCE_PSQL        command that runs psql against the database holding the raw rows (required for
#                      step 2), e.g. 'psql "$SOURCE_DATABASE_URL"' or 'docker exec -i copy_pg psql -U user -d hansard'
#   TARGET_PSQL        command that runs psql against the target (default: the compose database)
#   FROM_DATE TO_DATE  ISO dates limiting the sittings copied in step 2 (default: the whole record)
#   PYTHON             the Python command (default: poetry run python)
#   Inputs stored outside the repository; a step whose input is unset is skipped and logged:
#   BILLS_CAPTURES ACTS_CAPTURES REPEALED_ACTS_CAPTURES EGAZETTE_HARVEST ACTS_HARVEST
#   SELECT_COMMITTEE_LISTING ADDRESS_CHECK_RESULTS MINUTES_INDEX_CAPTURES MINUTES_FILES PICTURES_PLAN
#   ADDRESS_CHECK_SAMPLE with ADDRESS_CHECK_SAMPLE_CHECKED_AT (a second address-check results file, with
#   the ISO time its checks ran, as the 9 November 2026 sample needs)
# With FROM_DATE or TO_DATE set, the steps whose hand-kept files cite reports from across the record
# (apply_report_title_corrections, clean_attendance, apply_act_links, apply_hand_kept_act_links, apply_restored_acts, apply_bill_fixes,
# apply_hand_kept_lapsed_bills, refresh_select_committee_reports, apply_report_links, apply_budget_reports)
# are skipped and logged, with
# apply_repealed_act_commencements, which checks its dates against the stored Acts, so a range rebuild holds no Bills, Acts or report links.
set -uo pipefail

cd "$(dirname "$0")"
LIST_ONLY=0
if [ "${1:-}" = --list ]; then LIST_ONLY=1; set --; fi
listing() { [ "$LIST_ONLY" = 1 ]; }
FIRST_STEP=${1:-1}
LAST_STEP=${2:-99}
PYTHON=${PYTHON:-poetry run python}
TARGET_PSQL=${TARGET_PSQL:-docker-compose exec -T db psql -U user -d postgres}
export SEARCH_FROM_DATE=${FROM_DATE:-1955-01-01} SEARCH_TO_DATE=${TO_DATE:-2026-12-31}
PLAN_DIR=${PLAN_DIR:-rebuild-plans}
LOG_DIR=${LOG_DIR:-rebuild-logs}
listing || mkdir -p "$PLAN_DIR" "$LOG_DIR"

# The target must be a local database that is neither the protected port nor the test database.
listing || $PYTHON -c "
from database.init import engine
url = engine.url
assert url.host in ('localhost', '127.0.0.1'), url.host
assert url.port not in (None, 5432, 5435), url.port
print('target:', url.host, url.port, url.database)
" || exit 1

log() { echo "$(date '+%F %T') $*"; }
target_sql() { $TARGET_PSQL -v ON_ERROR_STOP=1 -At -c "$1"; }
source_sql() { $SOURCE_PSQL -v ON_ERROR_STOP=1 -At -c "$1"; }

STEP=0
in_range() { [ "$STEP" -ge "$FIRST_STEP" ] && [ "$STEP" -le "$LAST_STEP" ]; }
# step NAME CMD...: runs CMD when NAME's number is in range, logging to its own file; a failure stops the run.
step() {
  STEP=$((STEP + 1)); local name=$1; shift
  in_range || return 0
  if listing; then echo "$STEP $name"; return 0; fi
  local logfile; logfile=$(printf '%s/%02d-%s.log' "$LOG_DIR" "$STEP" "$name")
  log "STEP $STEP $name"
  "$@" >"$logfile" 2>&1
  local rc=$?
  log "STEP $STEP $name: rc=$rc"
  [ "$rc" = 0 ] || { log "STOPPED at step $STEP ($name); see $logfile"; exit "$rc"; }
}
# planned NAME MODULE ARGS...: the dry run writing the plan file, then --commit against it
planned() {
  local name=$1 module=$2; shift 2
  step "$name-plan" $PYTHON -m "scripts.$module" "$@" --plan-file "$PLAN_DIR/$name.json"
  step "$name-commit" $PYTHON -m "scripts.$module" "$@" --plan-file "$PLAN_DIR/$name.json" --commit
}
# dry_then_commit NAME MODULE ARGS...: the dry run, then --commit
dry_then_commit() {
  local name=$1 module=$2; shift 2
  step "$name-dry" $PYTHON -m "scripts.$module" "$@"
  step "$name" $PYTHON -m "scripts.$module" "$@" --commit
}
# skip REASON CMD...: logs the skipped step and keeps its number (a planned or dry-then-commit pair counts two)
skip() {
  local reason=$1; shift
  while :; do
    case "$1" in
      with_input) shift 2 ;;
      whole_record) shift ;;
      step) STEP=$((STEP + 1)); break ;;
      planned|dry_then_commit) STEP=$((STEP + 2)); break ;;
      *) echo "skip: unknown step kind $1"; exit 1 ;;
    esac
  done
  ! in_range || log "STEP $STEP $2: skipped, $reason"
}
# with_input VAR CMD...: runs the step when the input variable is set, else logs the gap
with_input() {
  local var=$1; shift
  if listing || [ -n "${!var:-}" ]; then "$@"; else skip "$var is not set" "$@"; fi
}
# whole_record CMD...: runs the step unless a date range is set
whole_record() {
  if listing || [ -z "${FROM_DATE:-}${TO_DATE:-}" ]; then "$@"; else skip "needs the whole record" "$@"; fi
}

# Setup step 1 with the raw tables copied, not searched. Refuses a target that already holds raw rows.
# A date range also takes the sittings whose reports data/party_affiliations.json cites, because
# load_party_affiliations refuses unless every cited report is stored.
copy_raw_tables() {
  [ -n "${SOURCE_PSQL:-}" ] || { echo "SOURCE_PSQL is not set"; return 1; }
  local table columns where cited_dates source_count loaded_count stored_count
  cited_dates=$($PYTHON -c "
import json, re
ids = re.findall(r'_(\d{4})(\d{2})(\d{2})_', json.dumps(json.load(open('data/party_affiliations.json'))))
print(', '.join(sorted({f\"'{int(d)}-{int(m)}-{y}'\" for y, m, d in ids})))
") || return 1
  for table in hansardwebsiteresponse hansardsittingdateresponse; do
    stored_count=$(target_sql "select count(*) from $table") || return 1
    [ "$stored_count" = 0 ] || { echo "refusing: $table already holds $stored_count rows"; return 1; }
    columns=$(source_sql "select string_agg(column_name, ', ' order by ordinal_position) from information_schema.columns where table_schema = 'public' and table_name = '$table'") || return 1
    where="(to_date(sitting_date, 'DD-MM-YYYY') between '$SEARCH_FROM_DATE' and '$SEARCH_TO_DATE' or sitting_date in ($cited_dates))"
    source_count=$(source_sql "select count(*) from $table where $where") || return 1
    echo "$table: copying $source_count rows"
    source_sql "\\copy (select $columns from $table where $where order by id) to stdout" \
      | target_sql "\\copy $table ($columns) from stdin" || return 1
    loaded_count=$(target_sql "select count(*) from $table")
    [ "$loaded_count" = "$source_count" ] || { echo "count mismatch: source $source_count, loaded $loaded_count"; return 1; }
    target_sql "select setval('${table}_id_seq', (select max(id) from $table))" >/dev/null
  done
}
# The report search views are built empty by the migration. Refresh them after the last write to speech text and report titles.
# NOTE: report_search_fact, report_search_word and report_search_wildcard_word read report_search, so they refresh in this order, in one transaction
refresh_report_search_views() {
  target_sql "REFRESH MATERIALIZED VIEW report_search; REFRESH MATERIALIZED VIEW report_search_fact; REFRESH MATERIALIZED VIEW report_search_word; REFRESH MATERIALIZED VIEW report_search_wildcard_word"
}
# Setup step 3 fetches any sitting the raw tables lack. Refuse it unless they leave nothing to fetch.
refuse_fetching_sittings() {
  local missing_dates textless
  missing_dates=$(target_sql "select count(*) from (select distinct sitting_date from hansardwebsiteresponse except select sitting_date from hansardsittingdateresponse where sitting_date is not null) x")
  textless=$(target_sql "select count(*) from hansardsittingdateresponse where html_full_content is null and sections is null")
  [ "$missing_dates" = 0 ] && [ "$textless" = 0 ] || { echo "refusing: script.py would fetch from SPRS ($missing_dates sitting dates without a raw row, $textless raw rows without text)"; return 1; }
}

# Setup
step create_tables $PYTHON -c "from database.init import create_db_and_tables; create_db_and_tables()"
step copy_raw_tables copy_raw_tables
step populate_reports $PYTHON -c "from database.init import get_session; from populate.reports import populate_reports; populate_reports(next(get_session()))"
step populate_speeches $PYTHON -c "from database.init import get_session; from populate.speeches import populate_speeches; populate_speeches(next(get_session()))"
step scrape_speakers_by_parliament $PYTHON -m scripts.scrape_speakers_by_parliament --commit
step load_colonial_la_speakers $PYTHON -m scripts.load_colonial_la_speakers --commit
step load_heads_of_state $PYTHON -m scripts.load_heads_of_state --commit
step refuse_fetching_sittings refuse_fetching_sittings
step sittings_attendance_links $PYTHON script.py
step load_party_affiliations $PYTHON -m scripts.load_party_affiliations --commit

# Core tables
whole_record step apply_report_title_corrections $PYTHON -m scripts.apply_report_title_corrections --commit
step fill_sitting_numbers $PYTHON -m scripts.fill_sitting_numbers --commit --plan "$PLAN_DIR/fill_sitting_numbers.json"
dry_then_commit apply_speaker_parliaments apply_speaker_parliaments --plan "$PLAN_DIR/apply_speaker_parliaments.json"
whole_record dry_then_commit clean_attendance clean_attendance --plan "$PLAN_DIR/clean_attendance.json"
dry_then_commit apply_constituency_names apply_constituency_names --plan "$PLAN_DIR/apply_constituency_names.json"
dry_then_commit apply_column_numbers apply_column_numbers
planned apply_printed_places apply_printed_places

# Parliamentary questions and offices
step apply_report_askers $PYTHON -m scripts.apply_report_askers --commit
step apply_report_participants $PYTHON -m scripts.apply_report_participants --commit
step apply_report_put_to $PYTHON -m scripts.apply_report_put_to --commit
step apply_attendance_offices $PYTHON -m scripts.apply_attendance_offices --commit

# Bills and Acts
with_input BILLS_CAPTURES planned apply_bills_supplement apply_bills_supplement --captures-directory "${BILLS_CAPTURES:-}"
with_input ACTS_CAPTURES planned apply_acts_supplement apply_acts_supplement --captures-directory "${ACTS_CAPTURES:-}"
with_input ACTS_CAPTURES dry_then_commit apply_acts_supplement_commencements apply_acts_supplement_commencements
with_input REPEALED_ACTS_CAPTURES planned apply_repealed_acts apply_repealed_acts --captures-directory "${REPEALED_ACTS_CAPTURES:-}"
with_input EGAZETTE_HARVEST planned apply_egazette_supplements apply_egazette_supplements --harvest-directory "${EGAZETTE_HARVEST:-}"
with_input ACTS_HARVEST whole_record planned apply_act_links apply_act_links --harvest-directory "${ACTS_HARVEST:-}"
whole_record dry_then_commit apply_hand_kept_act_links apply_hand_kept_act_links
whole_record planned apply_restored_acts apply_restored_acts
whole_record dry_then_commit apply_repealed_act_commencements apply_repealed_act_commencements
whole_record planned apply_bill_fixes apply_bill_fixes
whole_record planned apply_hand_kept_lapsed_bills apply_hand_kept_lapsed_bills
step apply_bill_speakers $PYTHON -m scripts.apply_bill_speakers --commit
planned apply_bill_assents apply_bill_assents
with_input SELECT_COMMITTEE_LISTING whole_record step refresh_select_committee_reports-dry $PYTHON refresh_select_committee_reports.py --listing-file "${SELECT_COMMITTEE_LISTING:-}"
with_input SELECT_COMMITTEE_LISTING whole_record step refresh_select_committee_reports $PYTHON refresh_select_committee_reports.py --listing-file "${SELECT_COMMITTEE_LISTING:-}" --commit

# Report links and attached files
whole_record step apply_report_links $PYTHON -m scripts.apply_report_links --commit --unplaced-file "$PLAN_DIR/report_links_unplaced.json"
step apply_attached_files $PYTHON -m scripts.apply_attached_files --commit
with_input ADDRESS_CHECK_RESULTS planned apply_attached_file_address_checks apply_attached_file_address_checks --results "${ADDRESS_CHECK_RESULTS:-}"
with_input ADDRESS_CHECK_SAMPLE planned apply_attached_file_address_checks-sample apply_attached_file_address_checks --results "${ADDRESS_CHECK_SAMPLE:-}" --checked-at "${ADDRESS_CHECK_SAMPLE_CHECKED_AT:-}"

# Divisions and minutes
with_input MINUTES_INDEX_CAPTURES planned apply_minutes_index apply_minutes_index --captures-directory "${MINUTES_INDEX_CAPTURES:-}"
with_input MINUTES_FILES planned apply_minutes_files apply_minutes_files --files-directory "${MINUTES_FILES:-}"
planned apply_minutes_addresses apply_minutes_addresses
planned apply_divisions apply_divisions
planned apply_division_questions apply_division_questions
planned apply_recorded_dissents apply_recorded_dissents
planned apply_minutes_divisions apply_minutes_divisions
planned apply_minutes_recorded_dissents apply_minutes_recorded_dissents
planned apply_minutes_attendance_offices apply_minutes_attendance_offices
planned apply_division_party_counts apply_division_party_counts
step apply_ministries $PYTHON -m scripts.apply_ministries --commit
step apply_put_forward $PYTHON -m scripts.apply_put_forward --commit
whole_record step apply_budget_reports $PYTHON -m scripts.apply_budget_reports --commit

# Leave and seats
step apply_seat_holdings $PYTHON -m scripts.apply_seat_holdings --commit
step apply_leave_periods $PYTHON -m scripts.apply_leave_periods --commit
step check_leave_sections $PYTHON -m scripts.check_leave_sections
step check_leave_readings $PYTHON -m scripts.check_leave_readings

# Report pictures, from a plan built as docs/rebuild.md describes
with_input PICTURES_PLAN step apply_report_pictures-dry $PYTHON -m scripts.apply_report_pictures --plan-file "${PICTURES_PLAN:-}"
with_input PICTURES_PLAN step apply_report_pictures $PYTHON -m scripts.apply_report_pictures --plan-file "${PICTURES_PLAN:-}" --commit

# Report search views, from the finished speech text and report titles
step refresh_report_search_views refresh_report_search_views

if listing; then echo "$STEP steps"; else log "REBUILD DONE ($STEP steps)"; fi

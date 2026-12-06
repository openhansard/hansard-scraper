# Rebuild from a stored copy

`rebuild.sh` fills an empty database from a stored copy of the raw responses from SPRS, Parliament's search system. This guide covers the inputs, the run, and the differences a maintainer or researcher should expect. The script copies `hansardwebsiteresponse` and `hansardsittingdateresponse`, then builds the derived tables with the current parser and hand-kept files.

The run follows [Setup steps 1 to 4](../README.md#setup), replacing step 1's search with the raw-table copy. It then runs the apply scripts in [docs/scripts.md](scripts.md) order. It sends no request to SPRS. Step 5 reads parliament.gov.sg's member list once, as it stands that day. No other step sends a network request.

---

## Running it

The script needs the dependencies in [Setup](../README.md#setup), an empty local target, and a stored copy accessible through `psql`. `DATABASE_URL` and `TARGET_PSQL` must name the same target. The example uses the compose database on port 5438 and a source container named `copy_pg`; replace the source command with the stored copy's connection.

For the whole record, set the available input paths from the table below before running:

```bash
export DATABASE_URL=postgresql://user:password@localhost:5438/postgres
export SOURCE_PSQL='docker exec -i copy_pg psql -U user -d hansard'
export TARGET_PSQL='docker-compose exec -T db psql -U user -d postgres'
unset FROM_DATE TO_DATE
bash rebuild.sh
```

The script has 65 numbered steps. `bash rebuild.sh N` resumes at step N; `bash rebuild.sh N M` runs steps N to M, inclusive. Each executed step writes its own file under `LOG_DIR`. A failed step stops the run and prints the log path. Keep the same target, inputs, and plan directory when resuming. If a commit step needs a missing plan, resume at its dry run.

Scripts that write a plan run their dry run first, then `--commit` against that plan. The wrapper does not pause for review between them. A step whose external input is unset is skipped and logged, so a completed run may still lack tables.

## Variables

Eight variables control the copy and execution:

| Variable | Holds or defaults to |
|---|---|
| `SOURCE_PSQL` | Command that runs `psql` against the stored copy. Required for step 2, which copies the raw tables. |
| `TARGET_PSQL` | Command that runs `psql` against the target. Default: `docker-compose exec -T db psql -U user -d postgres`. |
| `FROM_DATE` | First sitting date to copy, in ISO form (`YYYY-MM-DD`). Default: `1955-01-01`. |
| `TO_DATE` | Last sitting date to copy, inclusive, in ISO form. Default: `2026-12-31`. |
| `PYTHON` | Python command. Default: `poetry run python`. |
| `PLAN_DIR` | Directory for generated plans. Default: `rebuild-plans`. |
| `LOG_DIR` | Directory for step logs. Default: `rebuild-logs`. |
| `DATABASE_URL` | Target used by the Python scripts and checked by the startup guard. Default: `postgresql://user:password@localhost:5438/postgres`. |

Ten variables name inputs stored outside the repository. [docs/scripts.md](scripts.md) describes their formats and the scripts that read them.

| Variable | Input |
|---|---|
| `BILLS_CAPTURES` | Directory of Bills Supplement captures. |
| `ACTS_CAPTURES` | Directory of Acts Supplement captures. |
| `REPEALED_ACTS_CAPTURES` | Directory of Repealed Acts captures. |
| `EGAZETTE_HARVEST` | Directory of eGazette PDFs and their `fetches.json` ledger. |
| `ACTS_HARVEST` | Directory containing `acts.json` and the Act text files. |
| `SELECT_COMMITTEE_LISTING` | Saved Select Committee listing file. |
| `ADDRESS_CHECK_RESULTS` | Saved attached-file address check results. |
| `MINUTES_INDEX_CAPTURES` | Directory of Votes and Proceedings index captures. |
| `MINUTES_FILES` | Directory of minutes files and their `fetches.json` ledger. |
| `PICTURES_PLAN` | Pictures plan built against this target, as described below. |

## Guards

Three guards stop an unsafe or incomplete copy:

- The startup guard refuses a Python target outside `localhost` or `127.0.0.1`, with no explicit port, on protected port 5432, or on test port 5435. It does not inspect `TARGET_PSQL`, so that command must point to the same database.
- Step 2 refuses to copy into a raw table that already holds rows. It checks each copied row count against the source count.
- Step 8 refuses to proceed to step 9 (`script.py`) if a report's sitting lacks a raw response, or a raw sitting response lacks both text fields. Step 9 would otherwise fetch from SPRS. Resume at step 8 when rerunning step 9 so the check runs too.

## A date range

A range rebuild is for checking per-sitting tables and must never serve the site. Setting either `FROM_DATE` or `TO_DATE` selects range mode. The copy also includes the 25 sittings cited by `data/party_affiliations.json`, because `load_party_affiliations` refuses unless every cited report is stored.

For the first quarter of 2024, use a separate empty local database. This example assumes `rebuild_range` already exists on port 5438 and the source and external inputs are set:

```bash
export DATABASE_URL=postgresql://user:password@localhost:5438/rebuild_range
export TARGET_PSQL='docker-compose exec -T db psql -U user -d rebuild_range'
export FROM_DATE=2024-01-01 TO_DATE=2024-03-31
export PLAN_DIR=rebuild-range-plans LOG_DIR=rebuild-range-logs
unset PICTURES_PLAN
bash rebuild.sh
```

Range mode skips five scripts whose hand-kept files cite reports from across the record: `clean_attendance`, `apply_act_links`, `apply_hand_kept_act_links`, `refresh_select_committee_reports`, and `apply_report_links`. The log says "skipped, needs the whole record" when their inputs are set; an unset input is logged as missing instead.

The range database has no Bills, Acts, Legislative History entries, select committee reports, or report links. Attendance keeps rows the cleanup would delete or correct. `apply_bill_speakers` finds no Bills and writes nothing. Pictures also stay absent unless a plan is built for the range database.

## The pictures plan

`PICTURES_PLAN` must be built for the target database because the plan holds that database's report row ids. A plan from the stored copy cannot be reused.

Use a working copy of the `hansard-plans` repository's `table-build` files outside this repository. Keep its hand-kept `results/<sha>/` and `corrections.json`, which use picture hashes. Each script reads the target's connection string from the environment variable named by `--env-var` (never from the command line). Against the target, run these three scripts in order:

1. `inventory.py`
2. `anchors.py --out anchors.json`
3. `build_load_plan.py --anchors anchors.json --out load-plan.json`

Then set `PICTURES_PLAN` to the resulting plan and run `bash rebuild.sh 64 65`. These steps dry-run and commit `apply_report_pictures`, whose checks are in [docs/scripts.md](scripts.md).

## The 6 December 2026 run

The whole-record rebuild from the 3 December copy took 46 minutes for Setup, 41 minutes for 53 apply steps, and 10 seconds for pictures. The run covered all 55 tables. Its table comparison recorded 29 of 52 compared tables identical in every compared column, with a named cause for every difference in the other 23. The run-log gaps are listed below.

Differences came from code changes of 5 to 6 December, parser fixes never re-applied to some stored columns, a production write after the copy, missing minutes inputs, and run timestamps. Duplicate raw search hits also gave different `speech_number` values, and some keys contained database row ids. The 23 held reports, whose older parse production keeps, account for further differences. The vote-link and speech-kind explanations were inferred from commit dates and row patterns, rather than tested at the copy's commit.

The run found and fixed seven faults in hand-kept keys, saved-listing support, attendance cleanup and name matching, and minutes file planning. [docs/scripts.md](scripts.md) describes the resulting script rules; the [data loss register](data-loss-register.md) records parser changes and held reports. A first-quarter-2024 range run then passed every step apart from the five scripts that need the whole record.

## What a rebuild does not reproduce

Three parts of a stored database cannot be recovered from the raw response tables and these inputs alone:

- Run logs: the rebuild does not recreate the original `refresh_run`, `minutes_run`, `recheck_run`, or `report_recheck` rows. Its step logs describe the rebuild itself.
- Minutes fetched only by the daily job: the live-page capture and five files fetched on 25 November were absent from the local inputs. The rebuild therefore lacked their text, minutes attendance offices, and ministry placements. Those inputs must be recovered separately.
- Held reports' older parse: the rebuild parses every report with the current code. A database dump is needed to preserve older stored rows and hand edits. [docs/report/speech-fidelity-loop.md](report/speech-fidelity-loop.md) describes those holds.

# Rebuild from a stored copy

`rebuild.sh` fills an empty database from a stored copy of the raw responses from SPRS, Parliament's search system. This guide covers the inputs, the run, and the differences a maintainer or researcher should expect. The script copies `hansardwebsiteresponse` and `hansardsittingdateresponse`, then builds the derived tables with the current parser and hand-kept files.

Copying the raw tables inherits what the copy's crawl stored: 5,591 report ids with two raw rows, 9 reports SPRS no longer lists, text Parliament has since edited, and list columns filled by a one-off backfill. The rebuild tests whether the code reproduces the copy from its inputs; it says nothing about what a fresh crawl would build.

The run follows [Setup steps 1 to 4](../README.md#setup), replacing step 1's search with the raw-table copy. It then runs the apply scripts in [docs/scripts.md](scripts.md) order. It sends no request to SPRS. Step 5 reads parliament.gov.sg's member list once, as it stands that day. No other step sends a network request.

---

## Running it

The script needs the dependencies in [Setup](../README.md#setup), an empty local target, and a stored copy accessible through `psql`. `DATABASE_URL` and `TARGET_PSQL` must name the same target. The example uses the compose database on port 5438 and a source container named `copy_pg`; replace the source command with the stored copy's connection.

A stored copy comes from the private `openhansard/hansard-backups` repository or a dump of one's own. The input folders live outside this repository; the private `roycehoe/hansard-plans` repository holds most of them. Three inputs are in the backups repository's `archive-2026-12-28-rebuild-files` release instead: `minutes-files.tar.gz` (928 files, for `MINUTES_FILES`), `egazette-pdfs.tar.gz` (203 PDFs, for `EGAZETTE_HARVEST`), and `act-text-2026-11-13.tar.gz` (526 Acts, for `ACTS_HARVEST`). Each holds its own ledger or list. Unpack each into a folder of its own; the Act text unpacks into `harvest/`. The dump keeps file addresses and capture details in `minutes.file_url` and `archive_timestamp`, and addresses and hashes in `egazettesupplement.url` and `sha256`. The Wayback Machine, eGazette, and Singapore Statutes Online could serve the files again. A reader without the copy and the folders cannot run the script.

For the whole record, set the available input paths from the table below before running:

```bash
export DATABASE_URL=postgresql://user:password@localhost:5438/postgres
export SOURCE_PSQL='docker exec -i copy_pg psql -U user -d hansard'
export TARGET_PSQL='docker-compose exec -T db psql -U user -d postgres'
unset FROM_DATE TO_DATE
bash rebuild.sh
```

The script has 89 numbered steps. `bash rebuild.sh N` resumes at step N; `bash rebuild.sh N M` runs steps N to M, inclusive. `bash rebuild.sh --list` prints each step number and name on its own line, followed by the total (`89 steps`), without running steps, connecting to a database or creating folders. It ignores the input variables and `FROM_DATE`/`TO_DATE` and shows the full numbering for a whole-record run, with separate numbers for plan and commit steps. Each executed step writes its own file under `LOG_DIR`. A failed step stops the run and prints the log path. Keep the same target, inputs, and plan directory when resuming. If a commit step needs a missing plan, resume at its dry run.

Scripts that write a plan run their dry run first, then `--commit` against that plan. The wrapper does not pause for review between them. A step whose external input is unset is skipped and logged, so a completed run may still lack tables.

The last step, `refresh_report_search_views`, fills the `report_search`, `report_search_fact`, `report_search_word` and `report_search_wildcard_word` materialized views. Setup's `create_tables` step builds them empty, because the migration runs before any speech row exists. The step runs last so that the views hold the final speech text and report titles. It refreshes `report_search` first, because the others read it, and the fact view before the word views. The step does not fill `report_search_word_mask`; the first daily refresh does, and until then the API's phrase search keeps every report.

## Variables

Nine variables control the copy and execution:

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
| `CRAWL_CONTACT` | Contact email address or web page, as set in the README's Setup block. Step 5 refuses to read parliament.gov.sg without it. |

Twelve variables name inputs stored outside the repository. [docs/scripts.md](scripts.md) describes their formats and the scripts that read them.

| Variable | Input |
|---|---|
| `BILLS_CAPTURES` | Directory of Bills Supplement captures. |
| `ACTS_CAPTURES` | Directory of Acts Supplement captures. |
| `REPEALED_ACTS_CAPTURES` | Directory of Repealed Acts captures. |
| `EGAZETTE_HARVEST` | Directory of eGazette PDFs and their `fetches.json` ledger. |
| `ACTS_HARVEST` | Directory containing `acts.json` and the Act text files. |
| `SELECT_COMMITTEE_LISTING` | Saved Select Committee listing file. |
| `ADDRESS_CHECK_RESULTS` | Saved attached-file address check results. |
| `ADDRESS_CHECK_SAMPLE` | Second address check results file, for the 9 November 2026 sample of 300 addresses. |
| `ADDRESS_CHECK_SAMPLE_CHECKED_AT` | ISO time when the sample checks ran. |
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

Range mode skips ten scripts whose hand-kept files cite reports from across the record: `apply_report_title_corrections`, `clean_attendance`, `apply_act_links`, `apply_hand_kept_act_links`, `apply_restored_acts`, `apply_bill_fixes`, `apply_hand_kept_lapsed_bills`, `refresh_select_committee_reports`, `apply_report_links`, and `apply_budget_reports`. It also skips `apply_repealed_act_commencements`, which checks its dates against the Acts `apply_act_links` stores. The log says "skipped, needs the whole record" when their inputs are set; an unset input is logged as missing instead.

The range database has no Bills, Acts, Legislative History entries, select committee reports, or report links. `apply_bill_speakers` and `apply_bill_assents` find no Bills and write nothing. Pictures also stay absent unless a plan is built for the range database.

## The pictures plan

`PICTURES_PLAN` must be built for the target database because the plan holds that database's report row ids. A plan from the stored copy cannot be reused.

Use a working copy of the `hansard-plans` repository's `table-build` files outside this repository. Keep its hand-kept `results/<sha>/` and `corrections.json`, which use picture hashes. Each script reads the target's connection string from the environment variable named by `--env-var` (never from the command line). Against the target, run these three scripts in order:

1. `inventory.py`
2. `anchors.py --out anchors.json`
3. `build_load_plan.py --anchors anchors.json --out load-plan.json`

Then set `PICTURES_PLAN` to the resulting plan and run `bash rebuild.sh 87 88`. These steps dry-run and commit `apply_report_pictures`, whose checks are in [docs/scripts.md](scripts.md).

## The 6 December 2026 run

The whole-record rebuild from the 3 December copy took 46 minutes for Setup, 41 minutes for 53 apply steps, and 10 seconds for pictures. The comparison used that copy as restored on this machine. An overnight run on 5 to 6 December had migrated it and written three features into it, so it was not production as of 3 December. The run covered all 55 tables. Of the 52 compared tables, 27 had no differing row. Those include the two raw tables copied verbatim, the empty `person_redirect`, and the one-row `alembic_version`. That leaves 23 rebuilt tables with data identical in every compared column. The other 25 tables had at least one differing or one-sided row, with a named cause for every difference. After the minutes export below, a second comparison counted 29 tables with no differing row and 23 with one; the five exported minutes rows differ in `file_bytes` alone, because only the daily job keeps the bytes. The run-log gaps are listed below.

Differences came from code changes of 5 to 6 December, parser fixes never re-applied to some stored columns, a production write after the copy, minutes inputs initially absent from the local folders, and run timestamps. The 167 sitting markdown differences trace to three October 2026 parser commits never re-applied to the stored markdown: `e9952f6`, `ad0ff5b`, and `6c63239`. Duplicate raw search hits also gave different `speech_number` values, and some keys contained database row ids. The 23 held reports also differ. Two of them, 22647 and 22650, carry hand edits no file records, so a rebuild loses those edits. For 10 held reports, the stored parse was kept because the fresh parse has a known fault; [docs/progress.md](progress.md) lists them. The vote-link, speech-kind and sitting-markdown explanations were re-run at the copy's commit; the Goode office explanation rests on its commit date.

The run loaded both address check results files: 3,774 rows from `ADDRESS_CHECK_RESULTS` and 299 from `ADDRESS_CHECK_SAMPLE`. It supplied the sample's check time through `ADDRESS_CHECK_SAMPLE_CHECKED_AT`.

The daily minutes job fetched a live-page capture and five files on 26 November 2026 Singapore time (25 November at 21:30 UTC). The stored copy keeps the five files in `minutes.file_bytes`, with matching hashes and sizes, and the page in `minutes_index_capture`. The rebuild can read them from the copy without a fetch. The run exported them into a second pair of input folders: an index-captures folder with a `captures.json` manifest and a files folder with a `fetches.json` ledger. It then ran `apply_minutes_index`, `apply_minutes_files`, `apply_minutes_attendance_offices`, and `apply_ministries` against those inputs. `rebuild.sh` does not yet do that export. The export is the way to carry the daily job's later captures and files into a rebuild.

The run found and fixed seven faults in hand-kept keys, saved-listing support, attendance cleanup and name matching, and minutes file planning, and three more after review: the second address check file in `rebuild.sh`, the order raw hits are read in, and type errors in the re-keyed cleanup code. [docs/scripts.md](scripts.md) describes the resulting script rules; the [data loss register](data-loss-register.md) records parser changes and held reports. The first-quarter-2024 check ran 53 of the 65 steps available before commit `11fda30` added the second pair of address-check steps. It skipped the five whole-record steps and the two pictures steps. Its harness copied the speaker rows from the full rebuild instead of running step 5, so parliament.gov.sg was read once that day.

## What a rebuild does not reproduce

Four parts of a stored database need separate handling:

- Run logs: the rebuild does not recreate the original `refresh_run`, `minutes_run`, `recheck_run`, or `report_recheck` rows. Its step logs describe the rebuild itself.
- Minutes fetched only by the daily job: the stored copy keeps the later captures and file bytes. Export them into input folders as described above to rebuild their text, minutes attendance offices, and ministry placements. `rebuild.sh` does not yet perform that export.
- Revised reports: `rebuild.sh` copies only the two raw tables, so a rebuild gives every report its first-fetched text and the rows parsed from it. A report that `scripts/apply_report_revisions.py` gave its revised text comes back with the first text and its old rows, and differs in `report.content`, `report.markdown_content`, its speech rows and the passes that read them. The revised text is in `report_recheck`, which a rebuild does not recreate; restore that table from a dump and run the write with an empty held file to bring the revisions back ([ADR 0026](adr/0026-supervised-writes-follow-parliaments-revisions.md)).
- Held reports' older parse: the rebuild parses every report with the current code. A database dump is needed to preserve older stored rows and hand edits. [docs/report/speech-fidelity-loop.md](report/speech-fidelity-loop.md) describes those holds.

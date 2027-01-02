# Daily refresh

`refresh.py` adds the sittings, reports, and speech rows SPRS has published since the last stored sitting. This document describes what the daily job adds, what it leaves alone, and when it stops. It runs once a day as a scheduled job and records each run in the `refresh_run` table. The code is `populate/refresh_runs.py`, with its rules and alert text in `services/refresh.py`. The daily job never fetches a stored report again. A second scheduled job, the recheck job, checks stored reports against SPRS (see "The recheck job").

---

## What a run does

A run only adds rows, apart from three columns of a stored Bill (`title`, `last_sitting_date`, and `is_passed`) that move when a new report joins it, the three bounds columns of a stored `seat_holding` row that step 20 widens, `attached_file_id` of a stored `attached_file_pointer` row that step 18 ties to a file, and the `refresh_run` rows (step 1 marks a stale `RUNNING` row `FAILED` and step 29 records the run's own row). It never re-parses a stored report and never rewrites any other stored row, except that step 16 extends a stored printed office range, so a fix to the parser reaches stored rows only through a supervised write. New reports go through the parser on `master` as it stood when the image was built.

A run has 29 steps. It starts with these four:

1. Marks any `RUNNING` row older than 12 hours as `FAILED` ("Run ended without finishing"), then inserts its own `RUNNING` row and commits it.
2. Fails if another `RUNNING` row started less than 12 hours ago.
3. Reads the stored sitting dates, report ids, and the highest stored Parliament number, plus the report ids of the latest sitting date that has a stored report with text. It then commits, so no transaction stays open during the crawl. Before any other request, it checks that search works: it asks for the first page of search results for that sitting date. If the page holds hits but none of those report ids, as when every hit on it is a held hit, it reads every page for that date. It fails if the hits hold none of those report ids, an empty page included (see "Halts and how to clear each"). A database with no report with text has no such date, and the run skips the check.
4. Splits the probe range into calendar months. The range runs from the day after the last stored sitting to today, or from 14 days ago if that is earlier. Dates are Singapore dates. A rerun works out its start the same way from what is stored by then, so it does not request the months an earlier run committed again, apart from the dates after the last stored sitting.

For each calendar month in order, the run takes steps 5 to 23:

5. Searches SPRS over the month. It drops hits already stored and hits listed in `data/excluded_report_ids.json`.
6. Halts if a new hit carries a Parliament number above the highest stored one.
7. Fetches the topic text of each new hit, then asks for the sitting of each date in the month that has no stored sitting and either has a search hit, stored or new, or falls in the last 14 days. SPRS answers a date with no sitting with an error the gateway retries, about 34 seconds a date, so asking for every date adds that much each day of a recess against the job's time limit. The limit is 90 minutes, set by `timeout` on the job in the hansard repo's `.do/app.yaml` since 25 December 2026 (see "How long a run takes"). A date without a new search hit (a date in the window with no hit, or one whose hit is already stored) is asked once, with no retries, about 2 seconds a date: its error is skipped either way, and the next run asks again while the date is in the window. A date with a new hit keeps the retries, and its error fails the run.
8. Halts if any field of a fetched body is lost on its way to a row, or if a fetched sitting carries a new Parliament number.
9. Writes the raw report rows, the reports, their speech rows, the raw sitting rows, the sittings, and their attendance rows. A hit whose topic has no text is not stored (see "Halts and how to clear each"). Before it inserts a new report, the step sets the report's `printed_place` and `printed_place_rule` from the month's fetched sitting or, for a stored sitting, from the stored one, and logs how many new reports it could not place. A report whose sitting has no stored copy yet gets `NOT_PLACED`, and the next supervised `apply_printed_places` run places it.
10. Runs stage 8, the speaker links, on the new speech and attendance rows only.
11. Finds the askers of the new parliamentary question reports (`oral-answer`, `written-answer`, and `written-answer-na`) and inserts one `report_asker` row for each asker. It reads the speaker links that step 10 set, and it never deletes: the role has no DELETE and a new report has no rows.
12. Labels the participants of those reports and inserts one `report_participant` row for each person and role, and one `report_question_state` row for each state the record prints. It reads the askers that step 11 stored and raises if its asker, absent filer, and reader rows differ from them, which rolls back the month. It never deletes, for the same reason.
12b. Marks the new askers whose question another report holds, by the rule of `docs/adr/0024-count-a-repeated-question-once.md`, and inserts one `report_asker_repeat` row for each kept report. It reads the question states that step 12 stored. It looks at the new reports and at the same members' reports within 30 days of them, and at the report a new one cites by date. It never deletes or updates, so it leaves a credit that already has a mark alone. It also leaves a mark between two stored reports, which a new report can join, and a mark whose kept credit is itself marked. When a new report becomes the keeper of a stored group, it inserts the older mark to the new report and leaves the stored one, so a chain of two marks can result: the count is right, and `scripts/apply_report_asker_repeats.py` points every mark at the keeper. The step logs how many marks it left for that supervised run.
13. Reads the printed office of each new attendance entry and inserts one `attendance_office` row for each. It never deletes.
14. Reads the office each new parliamentary question report was put to and inserts one `report_put_to` row for each. It never deletes.
15. Places each printed office title of the month's new sittings and reports under its ministries and inserts one `office_title_ministry` row for each placement. A title already placed is left alone. A title the rule and the hand-kept list cannot place, or one that names a ministry missing from the `ministry` table, gets no row and goes to the alert. It never writes `ministry` or `ministry_see_also`, and it never deletes.
16. Adds the month's new sittings to the printed office ranges: it inserts a range for each new run of a title and extends a stored range by `UPDATE`. If a new sitting is dated earlier than the latest sitting that holds an office row, it writes no range for the month and sends the dates to the alert. It never deletes.
17. Places the month's new Bill reports in Bills, one report at a time, with the start-a-new-Bill test that `apply_act_links` uses. It inserts a new `bill` row (with its class, and with no number and no `bill_text_url`, which only a supervised `apply_act_links` run sets), `billreport` READING rows, and one `billkey` row with an Act count of 0 for a Bill it starts, and it updates only `title`, `last_sitting_date`, and `is_passed` of a Bill a report joins, adding no key row for it. It then inserts the `billreportspeaker` and `billstageline` rows of the placed reports. It leaves out, and logs, a report whose title lacks the word Bill, one dated before its open Bill's last sitting, one whose title's latest date two Bills share, and one dated on a keyed Bill's first sitting date whose SPRS id sorts below the key. It never deletes, because the role has no DELETE.
18. Inserts the attached files of the month's new sittings and the pointers of its new reports, then ties each new pointer to its speech row and, where exactly one stored file has its address, to that file (`attached_file` and `attached_file_pointer`). It inserts rows and sets `attached_file_id`, and never deletes. It reads the speech rows of step 9, so it runs after them.
19. Reads the permission list of each new sitting and inserts one `leave_period_printing` row for each entry, with a `leave_period` row for each period no stored row holds. The office on a printing comes from the sitting's attendance list. It never deletes and never updates a stored row.
20. Adds the `seat_holding` rows of the Members in the new sittings' attendance rows, and widens `first_sitting_date`, `last_sitting_date`, and `sitting_count` on a stored row. Those three columns are the only ones the run updates on this table, and it never deletes.
21. Reads the speech rows of the month's new reports and inserts one `division` row for each division it finds: a printed division line, or a spoken total with no printed line near it. Each row carries the question the division decided, read from the same speech rows (`question_text` and its source, see `docs/data-dictionary.md`); a division whose question no rule reads is stored with `question_source` `NOT_READ`. It never updates or deletes: the role has neither UPDATE nor DELETE on `division`, and a new report has no rows. A report with an opening or a total it could not read is named in an alert. In the same step it inserts one `recorded_dissent` row for each bracketed list of Members who rose for their dissent or abstention to be recorded, and a `recorded_dissent_member` row for each name, again inserting only; a line that opens like such a list but is not read is logged, with no alert. Also in the same step it inserts one `put_forward` row for each Member the month's new reports credit with presenting a Bill, moving a motion or a second reading, raising an adjournment matter or presenting a petition, read from the speech rows and the Bill stage lines. It inserts only, and it skips a report that already has rows, so a rerun adds nothing. A later sitting of a motion debate that opens with "Debate resumed", or whose mover's paragraph follows three other Members' speeches, adds no second row. After those rows it inserts one `amendment` row for each change moved to a Bill or a motion, an `amendment_person` row for each Member who stood in or whose name the amendment also stood in, and one `motion_result` row for each motion with a printed result. A motion debated over several days is paired with the report that decides it by the title of the debate. A sitting on or before 4 November 2026 (`HAND_READ_LAST_SITTING_DATE` in `populate/amendments.py`) is left to `data/hand_read_amendments.json` and `data/hand_read_motion_results.json`, and so is a later report they name. It inserts only, and it skips a row already stored. A new report whose amendments, movers or result the rules cannot read is named in an alert, and a person then adds it to the files. Also in the same step it inserts the `budget_report` and `budget_line` rows of the month's new `budget` reports and Supply Bill readings (see `docs/data-dictionary.md`). It reads every `budget` report of their sitting days, because the year and a vote on account are read across a day. It inserts only, and it skips a report that already has a row. This part never stops the run: a failure rolls its own rows back to a savepoint and sends an alert, and a new report with a sum line or list of heads the rule cannot read is named in another.
22. Halts if more than 5% of the month's new named speech rows have no registry link. A named row is one the attribution figures count as linked or named unlinked.
23. Commits the month. A halt or a failure rolls back only the month in progress.

After the last month, the run takes steps 24 to 29:

24. Computes the attribution figures, on every run, so a supervised write's links reach them by the next run.
25. Runs `VACUUM (ANALYZE)` on `speech`, `report`, and `attendance`, including on a run that added no rows. VACUUM marks the pages whose rows every transaction can see, and an index-only scan reads the table for each row on a page that is not marked. It then checks that each table's `vacuum_count` in `pg_stat_user_tables` rose (see "Halts and how to clear each").
26. Refreshes the materialized views `report_search`, `report_search_fact`, `report_search_word` and `report_search_wildcard_word` with `REFRESH MATERIALIZED VIEW CONCURRENTLY`, in that order, on every run, so a supervised text write reaches report search by the next night. `report_search` holds one row per report: its title and paragraph vectors joined, and its length in characters. `report_search_fact` holds one narrow row per report: its length, sitting date, title, title vector, Parliament number and report type, which the API's report search reads in place of `report_search` and `report`, and which it filters before it ranks. It sits before the word view, so a report new since the last refresh never has word rows without a fact row. `report_search_word` holds each word's report count, matching report ids, and per-report mention counts, and the API's report search reads it. `report_search_wildcard_word` holds each word that appears in a report's paragraphs or title, with the reports where it stands clean and the reports where it stands beside a mark, and the API's wildcard search reads it; it reads the speech text itself, so its refresh is the slowest of the four (3 min 37 s to 3 min 51 s on the 19 December 2026 desktop copy, about four times that on production). A concurrent refresh keeps all four views readable while it runs. The month rows are already committed, so a failure here fails the run and keeps them. The first three views refresh and commit here. The wildcard list refreshes and commits after step 27's report links, so a failure there leaves wildcard searches a day behind and keeps the other three views and the report links current. After the wildcard list commits, `refresh_report_search_masks` rebuilds the table `report_search_word_mask`, the bit masks the API's quoted-phrase search reads to drop reports that cannot hold a phrase (`populate/report_search_masks.py`; `docs/data-dictionary.md`). It reads `report_search_fact`, `report_search_word`, `report.title` and every `speech.transcript`, builds the masks in Python for each lexeme that 3,000 reports or more hold, copies them into a temporary table and writes them over the old rows in one transaction with no `DELETE`, commits, then runs `VACUUM (ANALYZE)` on the table. A failure there fails the run and keeps everything committed before it, and the API keeps reading the last masks. The nightly run adds reports and never changes a stored report's text, and a new report has no mask entry, so it is kept. A supervised write empties the masks before it commits (`scripts/run_write_chain.py`), so a report whose text it changes is never dropped; quoted-phrase searches then run without the masks until the next nightly run builds them. On the 23 December 2026 desktop copy the build alone took 205 s on one connection, after the four views' 222 s to 229 s, and the table held 136.7 MB after the second run against 131.8 MB freshly rebuilt. The views are built by migrations `d4a91c7e5b28`, `f8a4c2e19b37`, `a7c3e5f1b92d`, `b6e1d9a4c0f2` and `b3d7e1f90a26` and described in `docs/data-dictionary.md`.
27. Reads the whole corpus, inserts the `report_link` rows the plan has and the table lacks, and counts the stored rows that differ from the plan. It never deletes or updates, and a stale count above 0 sends an alert. The month rows are already committed, so a failure here fails the run and keeps them.
28. Sends the alerts, then the healthchecks.io ping: the plain URL on success, `/fail` on a halt or a failure.
29. Records the counts and marks the row `SUCCEEDED`. This step comes last, so a run killed before it stays `RUNNING`, and a later run marks the row `FAILED` at step 1. If the ping or this write raises, the run ends `FAILED` with the failure alert and the `/fail` ping, and the alerts of step 28 are not sent again.

The report link step is the last before the run finishes, so a supervised `python -m scripts.apply_report_links --commit` is the only path that removes a `report_link` row. Production order is the migration, then these grants, then the code, because the step fails every refresh without the table and grants. The `report.printed_place` columns follow the same order: the migration reaches production before the push, because step 9 inserts both columns. The grants do not change, since the run sets the columns on insert. The `speech.language_note` column of migration `67140e6704d3` follows the same order, because step 9 inserts it with each speech row. Its grants do not change either, because `hansard_refresh` and the API's read-only role hold table-level grants on `speech`, and those cover a new column.

`refresh.py` exits 0 on success, 2 on a halt, and 1 on a failure, after the failure's error propagates.

## Schedule

The run is an App Platform scheduled job, daily at 04:00 Singapore time (`0 4 * * *` in `Asia/Singapore`, which is `0 20 * * *` UTC). The component is in `hansard/.do/app.yaml`. The image is built from `Dockerfile` at the repo root, and the command is `sh refresh.sh`, which runs `python refresh.py`.

A push to `master` deploys the refresh job to production: the `refresh` job of the `hansard` DigitalOcean app has `deploy_on_push: true`. Run `poetry run pytest` before every push.

Enable the schedule only after the Parliament 15 backfill (see "The Parliament 15 backfill"). The backfill has run, and a plain run after it succeeded, so the stored data no longer blocks the schedule.

## How long a run takes

A run with nothing new took 28 to 40 minutes on production from 24 to 26 December 2026. Two new sittings should take about 48 to 56 minutes, an estimate from a rehearsal on a desktop copy with the sittings of 3 and 4 November 2026. DigitalOcean stops the job at 90 minutes. Months committed before the stop stay stored, the next run catches up, and the alerts of step 28 for that night are lost.

Each run saves how long its steps took in `refresh_run.step_seconds`, as each step ends, so a run that is stopped still shows the steps it finished. A failure to save the times is logged and does not fail the run. The keys are:

| Key | Steps |
|---|---|
| `SEARCH_CHECK` | 1 to 4 |
| `FETCH` | 5 to 8, all months added up |
| `WRITE` | 9 to 23, all months added up |
| `FIGURES` | 24 |
| `VACUUM` | 25 |
| `SEARCH_VIEWS` | 26, the first three views |
| `REPORT_LINKS` | 27 |
| `WILDCARD_VIEW` | 26, the wildcard list, which refreshes after step 27 |
| `SEARCH_MASKS` | 26, the phrase masks, which are built last |

The first step to end more than 60 minutes into a run sends the "Slow run" alert. The run checks the time only when a step ends, so a step that hangs sends no alert. The healthchecks.io check reports that run, 26 hours after the last ping.

To read the last runs:

```sql
SELECT id, started_at, finished_at - started_at AS took, status, step_seconds FROM refresh_run ORDER BY id DESC LIMIT 7;
```

## Running the job from the home desktop

Run the job by hand from the desktop at home when Parliament's bot filter blocks the scheduled job. The filter already blocks DigitalOcean addresses on Parliament's main site (see "The home minutes run") and accepts the desktop's. A blocked job sends the failure alert each morning, stores nothing new, and leaves the site's last-checked date where it was.

First check that no run is `RUNNING`, with the query in "How long a run takes". A supervised write must not be going either. Then run the pushed code from the home minutes run's worktree:

```bash
W=~/ghq/github.com/roycehoe/hansard-scraper-wt-minutes
git -C "$W" fetch origin && git -C "$W" checkout --detach origin/master
cd "$W"
set -a; . ~/.config/hansard/.env; set +a
DATABASE_URL="$PRODUCTION_REFRESH_DATABASE_URL" nice -n 10 ~/ghq/github.com/roycehoe/hansard-scraper/.venv/bin/python refresh.py
```

The run writes to production as `hansard_refresh`, and it sends the job's Telegram alerts. It does not ping the job's healthchecks.io check, because that file does not hold `HEALTHCHECKS_PING_URL`, so the check stays down. Finish before 04:00 or start after the scheduled job has ended, because a run that finds another one `RUNNING` fails. Nobody has run the job this way against production.

## The home minutes run

The home minutes run is `refresh_minutes.py`, which runs the minutes step (`populate/minutes.py`) from a desktop at home each morning. The scheduled job does not run it, because Parliament's bot filter answers requests from DigitalOcean addresses with `202` and `x-amzn-waf-action: challenge`, for the index page and for the files, and accepts the desktop's. The run sends the crawler's user agent with the 2-second gap (see "Crawl rate").

The step reads the live Votes and Proceedings index page (10 rows) and adds a `minutes` row for each sitting date that has reports and none yet (`NOT_YET_LISTED`). It moves a listed date to `LISTED`. For each `LISTED` row whose date has at least one stored report, it fetches the file, extracts its text, and stores the address, size, SHA-256, the file's bytes (`file_bytes`), and text. It reads the file's divisions, pairs them with the date's Hansard divisions, and stores the vote rows and the party breakdown of each division of the sitting in the file's own commit. In the same commit, before the divisions, the step stores the titled entries of the file's attendance list in `minutes_attendance_office` and files their new titles in `office_title_ministry`, and a title with no ministry goes to the "Unplaced office titles" alert. Before the divisions, it also stores the file's dissent and abstention lists in `minutes_recorded_dissent`, pairs each with the date's Hansard recorded dissents, adds a minutes-only `recorded_dissent` for a list with no pair, and stores the names in `recorded_dissent_member`, inserting only; a mention of dissenting or abstaining it could not read is logged.

A network failure or a non-200 answer on a file leaves the row `LISTED` for the next run and goes to one alert for the run. A file that is unreadable, a scan, not a PDF, or whose head prints another date becomes `NEEDS_REVIEW` with an alert. Parliament lists minutes weeks after a sitting and the page keeps 10 rows, so a run that cannot read the page loses nothing the next run's read cannot recover.

It writes the `minutes`, `minutes_index_capture`, `minutes_division`, `division`, `division_vote`, `division_party_count`, `minutes_recorded_dissent`, `recorded_dissent`, `recorded_dissent_member`, `minutes_attendance_office`, and `office_title_ministry` rows and one `minutes_run` row per run, logs in as `hansard_refresh` with the grants in "Write role SQL", and sends the seven minutes alerts and the "Unplaced office titles" alert in "Alerts". It writes no `refresh_run` row, because the site's footer reads the latest `SUCCEEDED` row as the scheduled job's last check (see "The `refresh_run` contract the API reads"). It records each run in `minutes_run` instead (see "`minutes_run` columns").

The run leaves out the file of every sitting from 14 days before its Singapore date to that date. The job fetches a held hit (a new report that came back with no text, which is never stored) again on every run while its sitting is in that window, and the step pairs a file's divisions with the Hansard divisions of the reports already stored. A held hit is never stored, so the run cannot name its date and leaves out the whole window instead. Parliament lists a file weeks after its sitting, so this rarely delays one.

A commit run that ends `SUCCEEDED` then checks the stored minutes against Parliament, after the step's alerts. Neither check writes a row.

Each such run opens one stored file. It takes the rows that have an address, a format and a size, in id order, one a day, and requests the address. It sends the "Stored minutes file" alert when the request fails, when the answer is not 200, or when the bytes are not a PDF or Word file of the stored format and size, or their SHA-256 differs from the stored one. The SHA-256 catches a file Parliament changed without changing its size. With 626 such rows on 11 December 2026, each file comes round about every 21 months.

The first `SUCCEEDED` run of a Singapore month also compares Parliament's whole minutes index with the stored addresses, before it opens its file. The index page shows 10 rows, so the run reads the id of the page's search action (`searchVoting`) from the page's scripts and posts that action once, which answers with every row. It sends one "Minutes index differs" alert that names each sitting date where the index:

- no longer lists a date that has a stored address
- lists a date that has no stored address
- lists more than one file
- lists a file id other than the one in the stored address
- lists a file uploaded after `fetched_at`, the time the stored copy was read

The database holds no upload date, so the last test reads `fetched_at`. For a file read from a Web Archive copy, `fetched_at` is when the run read the copy, so a file Parliament replaced under the same id between the capture and that read does not show.

A monthly check that cannot read the index sends the "Minutes index not compared" alert, and the run opens no file and sends Parliament nothing more. The next monthly check is a month later. `python refresh_minutes.py --check-index` runs the comparison by hand through a read-only connection, logs each difference and sends no alert. A check that fails with any other error sends the "Minutes run failed" alert and exits 1, and the run's `minutes_run` row stays `SUCCEEDED`.

Without `--commit`, the script reads the index page once, reads the database through a read-only connection, logs the rows it would add or move and the files it would fetch, and writes nothing. With `--commit`, it stores a `minutes_run` row as `RUNNING` before its first request, runs the step and sends the alerts. A run ends its row `SUCCEEDED`. A failure, such as an index page that answers 200 but cannot be read, ends the row `FAILED`, sends one more alert, `Hansard minutes run failed. {error}`, and exits 1. An index page that cannot be reached, or that answers other than 200, ends the row `HALTED`, sends the "Minutes index not read" alert and exits 0. A row the run cannot store, as when the table or a grant is missing, sends the failure alert and stops the run before any request.

A commit run retries the step when it cannot reach the database, which is how it tells that the desktop's network is down. It waits 4 to 5 minutes and then 8 to 9 minutes (`tenacity`, exponential backoff with jitter), and starts no retry more than 20 minutes after it began, which leaves the last attempt at least 10 minutes of the service's 30. A refused login, a missing grant or a bug fails the run at once. A page or file Parliament does not serve while the database answers is handled as above, with no new retry.

A retry keeps the run's one `minutes_run` row and leaves alone what an earlier attempt committed. A review alert or an unplaced title from a file committed then goes out when the run ends. After an attempt has stored that row, a retry requests the index page and each file once, where the first request allows five sends, so the step sends one address at most 7 requests.

The failure alert goes out when the retries are used up. If the network is still down then, neither the alert nor the healthchecks.io ping can leave the desktop, a stored row stays `RUNNING`, and healthchecks.io reports the check down when its ping is 26 hours late. The two checks after a `SUCCEEDED` run are not retried.

```bash
set -a; . ~/.config/hansard/.env; set +a
DATABASE_URL="$PRODUCTION_READONLY_DATABASE_URL" python refresh_minutes.py          # a dry run
DATABASE_URL="$PRODUCTION_READONLY_DATABASE_URL" python refresh_minutes.py --check-index  # compare the whole index
DATABASE_URL="$PRODUCTION_REFRESH_DATABASE_URL" python refresh_minutes.py --commit  # the run the timer starts
```

`~/.config/hansard/.env` is the desktop's login file. The run reads `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, and `TELEGRAM_CHAT_ID`. A commit run raises `HansardSettingError` before it requests or writes anything while either Telegram variable is unset, because the step never reads a `NEEDS_REVIEW` file again and its alert is the only notice of one. The dry run needs neither variable. The service pings a healthchecks.io check of its own, `HEALTHCHECKS_MINUTES_PING_URL`, with the script's exit code, as `refresh.sh` does for the job, so a crash before the script's own alert code still marks the check down at once. A run that never starts, because the desktop was off or the worktree is missing, shows when the check has had no ping for 26 hours. The home run has its own check because a ping to the job's check would count the home run as the job.

`systemd/hansard-minutes.timer` starts `systemd/hansard-minutes.service` daily at 05:30 Singapore time, after the job, which starts at 04:00 and can take until 05:30 before its time limit stops it. A start missed while the desktop was off runs when it next boots. The service runs `refresh_minutes.py --commit` under `nice` from its own worktree, `hansard-scraper-wt-minutes` beside the main checkout, which it checks out at `origin/master` before each run. It therefore runs the code last pushed or fetched from the desktop, never an edit in progress in the main checkout.

To switch the run on, from the main checkout:

1. Add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to `~/.config/hansard/.env`, with the job's values.
2. Create a second healthchecks.io check as in "Env vars and accounts", and add its ping URL to `~/.config/hansard/.env` as `HEALTHCHECKS_MINUTES_PING_URL`.
3. Push `master`, so `origin/master` holds `refresh_minutes.py`.
4. `git worktree add --detach ../hansard-scraper-wt-minutes origin/master`
5. Run the dry run above from the worktree, and read what it would write.
6. `cp systemd/hansard-minutes.service systemd/hansard-minutes.timer ~/.config/systemd/user/`, then `systemctl --user daemon-reload` and `systemctl --user enable --now hansard-minutes.timer`.
7. `systemctl --user list-timers hansard-minutes.timer` shows the next start, and `journalctl --user -u hansard-minutes` shows each run's log.

A user timer runs while nobody is logged in only when the user has linger on (`loginctl enable-linger`).

## The home Select Committee run

The home Select Committee run is `refresh_select_committee_reports.py`, which `systemd/hansard-select-committee.timer` starts each Monday at 05:45 Singapore time from the desktop at home. The scheduled job does not run it, because Parliament's firewall answers requests from DigitalOcean addresses with `202` and a challenge.

It posts to `https://sprs.parl.gov.sg/selectcommittee/search` for the committee type "Select Committee on Bills", 20 reports a page, through the crawl pacer (see "Crawl rate"). It inserts a `select_committee_report` row for each report whose Parliament id is not stored and each missing `select_committee_report_bill` link its matching rules produce. It never updates or deletes a row and never downloads a PDF.

With `--commit`, it sends one alert when the run made a link or inserted a report with no Bill, naming each. A run with nothing new sends nothing. A list that cannot be reached, or that answers other than 200, sends the "Select Committee list not read" alert and exits 0; the next Monday reads it again. Any other failure sends `Select Committee report run failed. {error}` and exits 1.

Correcting a stored link needs the old row deleted by hand with the owner role, because the run only inserts and `hansard_refresh` has no DELETE.

```bash
set -a; . ~/.config/hansard/.env; set +a
DATABASE_URL="$PRODUCTION_READONLY_DATABASE_URL" python refresh_select_committee_reports.py          # a dry run
DATABASE_URL="$PRODUCTION_REFRESH_DATABASE_URL" python refresh_select_committee_reports.py --commit  # the run the timer starts
```

The service pings its own healthchecks.io check, `HEALTHCHECKS_SELECT_COMMITTEE_PING_URL`, with the script's exit code. To switch it on: add that variable to `~/.config/hansard/.env`, run the dry run from the `hansard-scraper-wt-minutes` worktree, then `cp systemd/hansard-select-committee.service systemd/hansard-select-committee.timer ~/.config/systemd/user/`, `systemctl --user daemon-reload` and `systemctl --user enable --now hansard-select-committee.timer`.

## The recheck job

The recheck job is `recheck.py`, which runs `populate/report_rechecks.py` daily at 02:30 Singapore time (`30 18 * * *` UTC) as a scheduled job of its own, the `recheck` job in `hansard/.do/app.yaml`. It is built from the same `Dockerfile` as the daily job, and its command is `sh recheck.sh`. It fetches stored reports from SPRS again and compares each with its stored text, which it never changes. It records each check in `report_recheck` and each run in `recheck_run` (see "`recheck_run` columns" and "`report_recheck` columns"). It logs in as `hansard_refresh`, with the recheck grants in "Write role SQL".

A run reads every raw report row with text (a `hansardwebsiteresponse` row whose `content` is not empty), one per report id, and the time of each report's latest check. It then commits, so no transaction stays open during the crawl. It sorts the reports into four groups:

1. Reports whose sitting falls in the last 14 days (the window reports), least recently checked first. A report never checked comes before every checked one.
2. Recent reports that are due: the sitting is 15 to 120 days old, and the report has not been checked in the last 30 days. A check counts by its Singapore date, so a report checked on 1 November is due again on 1 December. A report never checked comes first, then the oldest latest check.
3. Other reports never checked, newest sitting first.
4. Other reports already checked, oldest latest check first. A recent report checked in the last 30 days waits here.

Reports of the sittings listed in `data/recheck_first_sittings.json` go ahead of all four groups until each has been checked on or after the entry's `recheck_from` date, least recently checked first. The file lists the five 2025 sittings (569 reports) that SPRS's two copies print differently, because a report of those sittings may have been stored from the outdated copy. At about 250 checks a night they take about three nights, and the window reports wait behind them. Once a listed sitting's reports are all checked, its entry does nothing and can go.

After them come the window reports. After those, the recent reports take one place in four and the rotation (groups 3 and 4, in that order) takes the other three, so the order runs one recent report, three rotation reports, one recent report, and so on. When one list runs out, the other carries on alone. Ties break on the report id. On the first pass through the corpus, the third group holds most reports, so the rotation works back from the newest sittings.

The recent group exists because Parliament revises reports after the window closes. The revisions seen by 11 December 2026 landed one to two months after the sitting ([ADR 0028](adr/0028-recheck-recent-sittings-monthly.md)). A report's sitting date sets its group, and a report the revisions write has changed is still in it, because the job reads the raw rows, which that write leaves alone. Because the recent group takes one place in four after the window, the rotation keeps the other three, however many recent reports are due. The run's request count and its gap stay as they were.

What it costs, measured on a copy of the record to the 4 November 2026 sitting (46,840 reports with text) and checked by replaying the nights of 11 December 2025 to 11 December 2026 at 262 checks a night, with each sitting stored about 10 days after it sat:

- On 11 December 2026, 1,125 reports of the copy have a sitting in the last 120 days, so one pass takes about 38 checks a night. The busiest 120 days since December 2024 held 1,702, about 57 a night. A quarter of an empty night is about 65 checks, or about 1,950 in 30 nights, so a pass fits even then. The largest single sitting holds 198 reports, and those come due together and spread over three or four nights.
- Over the year the recent group took 32 checks a night on average. A recent report came back after a median of 33 nights, 95% of them within 36 nights, and none later than 40. It slips past 30 nights when the window reports fill a whole night, as they do in a busy sitting fortnight.
- The window reports took 43 checks a night on average, and every place on some nights. The rotation's share fell from 219 checks a night on average to 187, so one pass of the other 45,715 reports takes about 244 nights instead of about 209. The figure of about 179 nights quoted before (46,837 reports at 262 a night) left out the window's share.

The job sends one topic request per report, 5 seconds apart. Its component sets `CRAWL_GAP_SECONDS=5`, and `recheck.py` refuses to start with a smaller gap, the dry run included, by raising `HansardSettingError` before any request or row. A run takes no new report once it has crawled for 22 minutes, or while the Singapore clock is inside the quiet window from 03:45 to 04:45, so it never crawls beside the daily job at 04:00. A run that stops for either reason ends `SUCCEEDED`, and because of the order, the next run takes the window reports and then carries on where this one stopped.

SPRS answers from two copies of its site, and one is out of date: it lacks some ministers' Corrections by Written Statement and holds older text for some reports of the five 2025 sittings above. Its load balancer keeps a session on one copy through a cookie. So a run checks every report through one session on the current copy ([ADR 0032](adr/0032-recheck-the-current-copy-of-sprs.md)):

1. Before its first report, the run opens sessions and asks each for `written-statement-2628`, which the current copy prints and the outdated copy answers `400` for. It stops once it has a session on each copy, usually within 3 sessions, and tries at most 8.
2. If none of the 8 is on the current copy, the run halts. If none is on the outdated copy, Parliament may have repaired it. The run logs that and carries on with the current copy.
3. The run asks the current session for the same report again after every 50 reports, and right after two kinds of read: a `CHANGED`, and a `SAME` for a report whose latest stored check is `CHANGED`. That `SAME` matters because the revisions write returns such a report to its first fetch, which may be the outdated text. A session that has left the current copy is replaced. The report whose read led to the check is not stored, and is asked for again at the end of the run. Up to 50 other reports read `SAME` since the last good check keep that outcome.
4. When a report is `CHANGED`, the run reads it on the outdated copy too and keeps that text in `outdated_copy_content`. `fetched_content` always holds the current copy's text.

Live reads on 2 January 2027 found both copies in 2 sessions, and each session was still on its copy after 4 idle minutes. The copy checks count towards the 22 minutes, so they take the place of reports: about 8 a night, 3 more requests for each `CHANGED` report, and 1 more for each report that reads `SAME` after a `CHANGED`.

Before its first report, a run also compares report counts. It asks SPRS's search how many reports it lists from the first to the last stored sitting of the current Parliament, the highest stored Parliament number. It asks three times and keeps the highest total, because SPRS answers from copies that differ, and one total can miss late reports. These three searches use no session, so each can reach either copy. When that total is above the stored count for the same dates, the run sends the "More reports on SPRS" alert and carries on. A total at or below the stored count sends nothing. The span ends at the last stored sitting, so a sitting the daily job has not stored yet raises no alert. A run that starts inside the quiet window asks nothing. The three requests count towards the 22 minutes and take the place of about three checks.

The run stores neither count, so the alert repeats each night while SPRS lists more. No script finds or adds the missing reports, and the daily job searches only from 14 days ago or the day after the last stored sitting, so an older one needs a supervised write. A report listed in `data/excluded_report_ids.json` is never stored, so one from the current Parliament would keep the alert on. The 11 listed on 11 December 2026 are all dated before 2012.

The budget is checked before each request, not during one. If SPRS stalls the last request through its retries, the run can pass DigitalOcean's 30-minute limit and be killed. The row then stays `RUNNING` and no alert goes out. The healthchecks.io check goes down about 2 hours later, the next run marks the row `FAILED` as stale, and DigitalOcean's job log shows the last report the run checked.

Each check compares the SHA-256 hash of the fetched text with that of the stored text and has one of three outcomes:

- `SAME`: the fetched text is the stored text.
- `CHANGED`: the fetched text differs. The check row keeps the fetched text and what the outdated copy printed, and the stored text stays as it was.
- `NO_TEXT`: SPRS served the report with no text. The stored text stays as it was.

A `CHANGED` check's text reaches the stored report only through the supervised monthly write `scripts/apply_report_revisions.py` ([ADR 0026](adr/0026-supervised-writes-follow-parliaments-revisions.md)), which sets `report.content` and leaves the raw row as first fetched. The job compares each fetch with the raw row, so a report that write revised keeps coming back `CHANGED`. It still alerts once per new version. The write skips a report that already holds the text of its latest check, takes a later version of a report it revised before, and returns a report to the first fetch when its latest check is `SAME`. The write carries only what this job has seen. Under the order above, a report whose sitting is 15 to 120 days old comes back about once a month (a median of 33 nights), so a revision that lands one to two months after the sitting, as those seen so far did, reaches the monthly write within about two months of Parliament making it. A revision made later than 120 days after the sitting waits for the rotation, about 244 nights a pass.

The run commits each check as it stores it, one `report_recheck` row per check, and sends that check's alert right after the commit. A run killed partway keeps every check it stored. A `CHANGED` check alerts when its text also differs from the text the report's latest earlier check fetched, so one alert goes out per new version. A `NO_TEXT` check alerts unless the report's latest earlier check was also `NO_TEXT`, so a report alerts once while it stays without text. A `SAME` check sends nothing. The texts are in "Alerts".

The run holds each `NO_TEXT` check in memory until a check with text comes after it or the crawl ends, and then stores the held checks with their alerts. A halt or a failure drops the held checks, and the next run asks for those reports again.

A topic request that SPRS answers `400` with no `x-amzn-waf-action` header does not halt the run. Before the run kept to one copy, it got this answer when a read landed on the outdated copy, which lacks some corrections, such as written statement 2768 on 21 December 2026. The run asks for such a report up to 3 times in a row. If every answer is `400`, it moves on and stores no check for it. Once the rest of the list is done, it asks once more for each report it moved past, which gives SPRS the whole crawl to recover. A report that still answers `400` is left unchecked, its id goes in the log, and the next run asks for it again. The run sends no alert for it.

Nine checks halt a run. Apart from the `400` above, the job stops at the first answer other than 200 so that its requests do not lead Parliament's bot filter to block the daily job too. A halt keeps every check stored before it, ends the row `HALTED` with the reason in `halt_reason`, and sends the "Recheck halted" alert and the `/fail` ping. The next run asks again.

- SPRS answers the report count search with a status other than 200 that the gateway does not retry, or with no total.
- None of 8 sessions reaches SPRS's current copy.
- SPRS answers a topic request with a status other than 200 that the gateway does not retry and that is not the `400` above, such as `202` with `x-amzn-waf-action: challenge`. The reason gives the status and the `x-amzn-waf-action` and `x-cache` headers.
- SPRS answers `403` (see "Crawl rate").
- A request fails after its retries, on the network or with a `429` or `5xx`, or SPRS answers 200 with a body the gateway cannot read.
- A field of a fetched body is lost on its way to a row (see "Field mapping" under "Halts and how to clear each").
- 10 reports in a row answer `400` after all 3 attempts. A streak that long points to a change at SPRS, not 10 reports it happens not to serve.
- 10 answers in a row have no text. The run stores none of them, because a streak that long points to a change in SPRS's format rather than 10 withdrawn reports.
- A 6th report in the run comes back in a new version, one whose check would alert. A report whose changed version already alerted on an earlier run does not count. The run halts before it stores that check, because so many new versions may mean SPRS serves some reports in a form that differs from the stored text.

Any other error is a failure, such as a database error, another `RUNNING` row that started less than 12 hours ago, or a 200 answer with no body. The row is `FAILED`, `failure_reason` holds the error type and message, and the run sends the "Recheck failed" alert and the `/fail` ping. A run that cannot store its own row sends the alert and the ping too.

`recheck.py` exits 0 on success, 2 on a halt, and 1 on a failure or a refusal to start. `recheck.sh` then pings the job's own healthchecks.io check, `HEALTHCHECKS_RECHECK_PING_URL`, with that exit code, as `refresh.sh` does for the daily job. The run itself sends the plain ping on success and `/fail` on a halt or a failure.

A run that writes refuses to start while `TELEGRAM_BOT_TOKEN` or `TELEGRAM_CHAT_ID` is unset, by raising `HansardSettingError` before any request or row. Each check row stops a later run from alerting the same version again, so an alert that is not sent is never sent later. The dry run needs neither variable:

```bash
set -a; . ~/.config/hansard/.env; set +a
CRAWL_GAP_SECONDS=5 DATABASE_URL="$PRODUCTION_READONLY_DATABASE_URL" python recheck.py --dry-run
```

The dry run does not compare report counts. It opens a session on SPRS's current copy as a run does, reads through a read-only connection, fetches the first 10 newer-system (`sprs3`) and the first 10 older-system (`sprs2`, sittings before 10 September 2012) reports in the job's order, logs each outcome, and writes nothing. It logs in as `hansard_readonly`, which cannot write, and sends no alert and no ping. An answer that would halt a run stops the dry run with its error, and so does a report that answers `400` all 3 times.

## Crawl rate

Every request to SPRS goes through the crawl pacer in `gateway/http.py`. It sends one request at a time, at least 2 seconds apart, retries included, with the user agent `hansard-scraper (+CRAWL_CONTACT)`. `gateway/http.py` raises `HansardSettingError` before the first request when `CRAWL_CONTACT` is unset, so a crawl always names whoever runs it.

When SPRS answers a request with `429` or a `5xx` and a `Retry-After` header, the pacer waits the number of seconds the header gives, or until the HTTP date it gives, instead of its usual backoff of 2, 4, 8 and 16 seconds. It never waits less than the gap. If the header asks for more than 120 seconds, the request is not retried and fails as it does after its last retry. A header it cannot read leaves the usual backoff in place.

A `403` is never retried. `gateway/http.py` raises `HansardForbiddenError` at once, with the URL, and the run sends no further request. The daily job records the run as `FAILED` and sends the failure alert, `Hansard refresh failed. HansardForbiddenError: Parliament answered 403 for {url}`. The recheck job records its run as `HALTED` instead. Only the eGazette fetch script reads a `403` as an answer: eGazette answers `403` for a file name it does not hold, so the script records that no file sits at that name. The script takes each file's path from the eGazette listing (`https://www.egazette.gov.sg/gazettes/`, one request per run) rather than guessing it. The 2026 gap after Bill 14 was a naming artefact: from late July 2026 eGazette names its files `26bills15.pdf` and `26acts20.pdf`, not `15.pdf`, and the old script read the `403` for the guessed name as the end of the series.

The gap is the `CRAWL_GAP_SECONDS` setting, 2 by default, which is the crawl rate the project commits to. `settings.py` refuses a value below 2. The daily job keeps the default, and the recheck job sets 5.

A daily run sends four kinds of request:

- one search page for the latest stored sitting date with text, to check that search works, and that date's other pages only when the first holds none of its stored reports (step 3)
- the search pages for its date range
- one topic request per new hit
- one sitting request per date in the range with no stored sitting that has a search hit or falls in the last 14 days, retried up to four times when SPRS has no sitting for it, but only for a date with a new search hit

The recheck job sends three report count searches, 2 to 8 requests to find SPRS's two copies, then one topic request per report it checks, with one more after every 50 reports, three more for each changed report, and one more for each report that reads `SAME` after a `CHANGED`, all 5 seconds apart. The home minutes run sends these through the same pacer:

- one request for the minutes index page
- one per listed minutes file whose sitting has stored reports
- one stored minutes file a day
- once a month, the index page again, its scripts until one names the search action, and one post of that action (7 requests on 11 December 2026)

## Env vars and accounts

| Variable | Holds |
|---|---|
| `DATABASE_URL` | The connection string of the write role `hansard_refresh` (see "Write role SQL") |
| `TELEGRAM_BOT_TOKEN` | The bot token for alerts |
| `TELEGRAM_CHAT_ID` | The chat the bot posts to |
| `HEALTHCHECKS_PING_URL` | The ping URL of the healthchecks.io check |
| `HEALTHCHECKS_MINUTES_PING_URL` | The ping URL of the home minutes run's own check, read by its systemd service (see "The home minutes run") |
| `HEALTHCHECKS_RECHECK_PING_URL` | The ping URL of the recheck job's own check, with period 1 day and grace 2 hours, read by `recheck.sh` (see "The recheck job") |
| `CRAWL_GAP_SECONDS` | The gap between requests to SPRS, in seconds (see "Crawl rate"). Unset on the daily job, which keeps the default of 2, and 5 on the recheck job |
| `CRAWL_CONTACT` | The contact the user agent names (see "Crawl rate"). `contact@openhansard.sg` on the daily and recheck jobs, set in hansard's `.do/app.yaml`, and on the home runs, set in `~/.config/hansard/.env` |
| `HEALTHCHECKS_SELECT_COMMITTEE_PING_URL` | The ping URL of the home Select Committee run's own check, read by its systemd service (see "The home Select Committee run") |

Each alert target does nothing while its variables are unset. The Telegram alert needs both the token and the chat id.

Set up the two alert accounts:

1. Create a bot with @BotFather and keep its token. Send the bot a message, then read the chat id from the bot's `getUpdates` response.
2. Create a healthchecks.io check with period 1 day and grace 2 hours, so it reports a missed run 26 hours after the last ping. Add its Telegram integration.

The run sends the plain ping on success and the `/fail` ping on a halt, a failure, or a run that cannot start. `refresh.sh` then pings with refresh.py's exit code, so a crash before the run's own alert code, such as an import error or a bad `DATABASE_URL`, also sends a failure ping. The check goes down at once on a `/fail` ping or a nonzero exit code, and after 26 hours with no ping. A halt or a failure also shows up as a Telegram alert.

## Halts and how to clear each

Four checks can halt a run. A halt keeps the months committed before it and writes nothing of the month in progress. The run's row is `HALTED`, `refresh_run.halt_reason` holds the reason, and the halt alert repeats it.

- **New Parliament number.** A new hit or a fetched sitting carries a Parliament number above the highest stored one. Load its members with `scripts/load_parliament_speakers.py --parliament N` (a dry run, then `--commit`), then run `python refresh.py --allow-parliament N` once, supervised, as in the backfill below. The flag accepts that one number for that one run.
- **Field mapping.** A field present in a fetched body is missing from the row built from it, which means SPRS changed a field. Run `scripts/validate_api_field_mapping.py` by hand to see the field, fix the schema or the mapping, then run again.
- **File list shape.** A fetched sitting's annexure or vernacular list does not parse into the shape the run reads, for example an entry with no `filePath`. The halt message names the sitting and the first fault. Fix `schemas/attached_file_list.py` or `services/attached_file.py`, then run again. The month in progress stored nothing.
- **Unlinked share.** More than 5% of the month's new named speech rows have no registry link. The halt message and `halt_reason` list the unmatched labels with their row counts. Add those members to the registry, then run again.

On the first supervised run, read the log's "No sitting response" lines. Each one is a probed date with no sitting, and SPRS should answer it in a shape the run reads as nothing published. If a line shows an answer that looks like a real sitting, stop and check the gateway.

A failure is any other error. The row is `FAILED` and `failure_reason` holds the error type and message. A failure keeps the months committed before it, and their rows stay stored; once a month has committed rows, `failure_reason` starts with "After the data commit". The next run retries. A run also ends `FAILED` when it fetched the topics of more than 5 new non-atbp hits and every one came back with no text. A run that fetched 5 or fewer, such as one whose only new hit is a held hit fetched again, does not fail this check. The months a failed run committed earlier stay committed.

A search that cannot be checked is a failure too. SPRS can answer a broken search with an empty list, which would otherwise read as a day with nothing new, so step 3 searches for a sitting whose reports are already stored. If the search holds none of them, the run raises `HansardRefreshFailureError` ("Could not check for new reports"), stores nothing, and leaves the site's last-checked date where it was. One stored id is enough to pass, because SPRS delists and renames reports ([coverage gaps](coverage-gaps.md)), so a count of hits could fail every run through a recess. To clear it, search SPRS by hand from the home desktop for the date the alert names. If search shows the sitting's reports again, the next run passes by itself. If SPRS no longer lists any of the stored ids, or has changed its search answer, the run fails every day until the code is changed to match.

A VACUUM that fails, or that Postgres skips, is a failure too. Postgres skips a table the role cannot `MAINTAIN` with only a warning, which the run never sees, so the run compares each table's `vacuum_count` before and after, and raises `HansardRefreshRunError` naming the table when it did not rise. A skip means the `MAINTAIN` grant in "Write role SQL" is missing on that table. The new rows are committed by then and stay, and the next run vacuums again.

A failed refresh of the report search views is a failure too. The usual cause is a missing `MAINTAIN` grant on `report_search`, `report_search_fact`, `report_search_word` or `report_search_wildcard_word`, which Postgres refuses with an error naming the view. The new rows are committed by then and stay. A view that failed keeps its last state, so report search, or only wildcard search when the wildcard list is the one that failed, trails until the next run refreshes it. After a large supervised text write, run `REFRESH MATERIALIZED VIEW CONCURRENTLY report_search;`, then the same for `report_search_fact`, `report_search_word` and `report_search_wildcard_word`, as the table's owner, to bring them up to date sooner, and first run `UPDATE report_search_word_mask SET report_ids = '{}', left_low = '{}', left_high = '{}', right_low = '{}', right_high = '{}';` so no stale mask drops a report whose text the write changed. A write through `scripts/run_write_chain.py` refreshes the four views itself, in that order, after its last commit (see "Supervised writes from a GitHub Actions workflow"), so a deleted or retitled report reaches the report search count and ranking at once and not at the next 04:00 run.

A spelling in `data/person_name_spellings.json` that reads as two members of one Parliament is a failure too. The run raises `HansardDataFileError`: "data/person_name_spellings.json gives '<spelling>' to '<member>' in Parliament N, where it reads as [...]", with both members in the brackets. The check compares whole names with the rosters, with the spellings of Mohamed read as one and the words in any order. It can start to fail when a new roster row matches a listed spelling, or when the file changes. Every run builds the name lookups, even one with nothing new, so every run fails and stores nothing until the clash is gone. If the new roster row is misspelt or a duplicate, correct it. If two members do share the name, no rule can tell which one the record means, so remove the spelling's entry from the file, push, and run `python -m scripts.apply_leave_periods --commit` as `CLAUDE.md` asks after a change to that file. The person page then no longer shows that spelling once stage 9 runs again. A name that belongs to the person but is not a spelling of it takes the kind `OTHER_NAME`, which stays on the page and is never looked up.

Two cases are known and accepted:

- A run swept as stale by another run keeps committing its months. Each month only adds rows, updates the three Bill columns of step 17 and widens the seat bounds of step 20, and the swept run cannot overwrite its `FAILED` status when it ends.
- A killed supervised run leaves its row `RUNNING`, which blocks the next run for 12 hours. Mark it failed by hand:

  ```sql
  UPDATE refresh_run SET status = 'FAILED', failure_reason = 'Run ended without finishing', finished_at = now() WHERE id = <id> AND status = 'RUNNING';
  ```

  The write role's `UPDATE` grant on `refresh_run` covers it.

A hit whose topic has no text yet is not stored, because a raw row cannot be filled in later. Each run fetches it again while its sitting is within the 14-day window. An atbp report is the exception. SPRS serves no text for one, so the run stores it without text, as stage 2 does.

The recheck job's halts are listed in "The recheck job". A halt at the report count stores no check, and the next run asks again. A halt at a report stores no check for the report it stopped at, so the next run reaches that report first again in its group, and a report SPRS answers the same wrong way every time halts every run. Each such halt names the report. Ask SPRS for that report by hand from the home desktop to see its answer. A window report clears once its sitting is more than 14 days old. An older report keeps halting the job, because the job skips only a report that answers `400` with no bot-filter header. A halt on a 6th new version clears by itself, because the next run does not count a version it has already alerted.

## Alerts

Every alert goes to the one Telegram chat, cut to 4,000 characters. The seven minutes alerts come from the home minutes run, after its step, and the job sends none of them. The five recheck alerts (Changed report, Report without text, More reports on SPRS, Recheck halted, and Recheck failed) come from the recheck job.

| Alert | Text | Sent |
|---|---|---|
| Summary | `2 sittings, 14 reports, 1,203 rows, 98.9% linked` | After a successful run, or a halted or failed run that committed rows, that stored at least one raw report row or raw sitting row. The linked share is over the new named rows, and the message leaves it off when the run added none. |
| Changed report | `Report {report id} of {sitting date} changed on SPRS since it was stored. The stored text was kept.` | By the recheck job, right after it commits a `CHANGED` check whose text also differs from the text the report's latest earlier check fetched, so once per new version. |
| Report without text | `Report {report id} of {sitting date} has no text on SPRS any more. The stored text was kept.` | By the recheck job, right after it commits a `NO_TEXT` check, unless the report's latest earlier check was also `NO_TEXT`. |
| More reports on SPRS | `SPRS lists 5,128 reports from 05 September 2025 to 04 November 2026 and 5,127 are stored: 1 more on SPRS.` | By the recheck job, before its first report, when the highest of three totals is above the stored count. It repeats each night until the counts match. |
| Unlinked labels | Up to three lines, each only when it has labels. `Speaker labels that hold the whole name of a member in the registry: {labels}. The resolver missed a member who is already in the registry. Fix the rule in services/speaker_link.py and do not add the member again.` comes first. `Speaker labels with no registry match: {labels}. Add the members to the registry, then link them with scripts/apply_speaker_links.py.` holds every other label. `Chair forms, left unlinked on purpose: {labels}.` holds "The Chairman", "Mr Chairman", "Mr Deputy Speaker" and the like, with no advice. | After a successful run, or a halted or failed run that committed rows, whose new rows hold labels with no registry link, at or under the 5% limit. A label holds a whole name when some run of its words is one whole name on the roster of the Parliament of a report that holds it (as printed, inverted or in another order, the test an untitled bracket gets). Each line shows up to 20 labels, most rows first, then "and N more". "Hon. Member" forms are not in the alert, because the attribution figures set them aside. The run does not store which labels it listed. |
| Late sittings | `Sittings arrived after a later sitting: {dates}. Their office rows are stored and the ranges of their months were left alone. Run python -m scripts.apply_attendance_offices --commit.` | After a successful run, or a halted or failed run that committed rows, that stored a sitting dated earlier than the latest sitting with an office row. Up to 20 dates, in date order, then "and N more". |
| Unplaced office titles | `Printed office titles with no ministry: {titles}. Add them to data/office_title_ministries.json, then run python -m scripts.apply_ministries --commit.` | After a successful run, or a halted or failed run that committed rows, whose new sittings or reports print a title with no ministry placement. Up to 20 titles in alphabetical order, then "and N more". A title that stays unplaced alerts on each run that prints it again, until it is on the hand-kept list. The home minutes run sends it too, once per run, for the titles of the files it stored. |
| Stale report links | `{n} report links differ from the record. Rewrite them with python -m scripts.apply_report_links --commit.` | After a successful run, or a halted or failed run that committed rows, when step 27 counted at least one stored report link that differs from the plan. A run that stops before step 27 counts none. |
| Unread division openings | `{n} new reports hold a division opening the parser could not read (report ids ...)...` | After a successful run, or a halted or failed run that committed rows, when a new report holds a printed division opening, or a spoken total, that no rule read. |
| Unread Budget lines | `{n} new reports hold a sum line or list of heads the Budget rule could not read (report ids ...)...` | After a successful run, or a halted or failed run that committed rows, when a new report of a main Budget holds a line that reads like a vote but matches no wording of `services/budget.py`, a list of heads it cannot read in full, or a question on listed heads with no list before it. |
| Failed Budget step | `The Budget step failed ({error names}) and added nothing for those reports...` | After a successful run, or a halted or failed run that committed rows, when the Budget part of step 21 raised. Read the run log, then run `python -m scripts.apply_budget_reports --commit`. |
| Held report | `Report {report id} of {sitting date} still has no text after 14 days and will not be fetched again.` | After a successful run, or a halted or failed run that committed rows, for a held hit whose sitting date is 13 or 14 days before the run's date. The two-day span keeps one missed run from losing the alert, so a hit can alert twice. |
| Many held reports | `{n} new reports came back with no text, above the limit of 5. SPRS may have changed its format.` | After a successful run, or a halted or failed run that committed rows, that holds more than 5 new hits without text. It repeats each day while those hits stay held in the 14-day window. |
| Minutes to review | `Minutes of 10 January 2018 need review: {note}` | After a home minutes run, for each minutes file the step set to `NEEDS_REVIEW`. |
| Minutes index not read | `Minutes index page not read: The minutes index page answered 202 (x-amzn-waf-action: challenge, x-cache: Error from cloudfront). The run did not fail, and the next run reads the page again.` | After a home minutes run, when the index page failed on the network or answered other than 200. The run exits 0. The two headers show whether Parliament's bot filter or its server gave the answer: `None` means the answer did not carry that header. |
| Minutes not fetched | `Minutes files listed but not fetched: 11 January 2018 (the file answered 404); 12 January 2018 (the request failed). Each stays LISTED and the next run tries it again.` | After a home minutes run, once for the run, when a listed minutes file with stored reports and outside the 14-day window failed on the network or answered other than 200. The row stays `LISTED`. A file that keeps failing alerts on each run until it is fetched. Up to 20 dates in date order, then "and N more". |
| Stored minutes file | `The stored minutes file of 12 January 2005 did not open as stored: {reason}. {address}` | By the home minutes run, when the day's stored file fails on the network, answers other than 200, or is not the stored format, size or SHA-256. |
| Minutes index differs | `Parliament's minutes index differs from the stored files on 1 sitting dates: 03 February 2026 (another file listed, id {file id}). Nothing was changed.` | By the home minutes run, after the monthly comparison, when any sitting date differs. Up to 20 dates in date order, then "and N more". |
| Minutes index not compared | `Minutes index not compared: {reason}. Run python refresh_minutes.py --check-index to try again.` | By the home minutes run, when the monthly comparison cannot read the index. |
| Slow run | `Hansard refresh has taken 65 minutes so far. DigitalOcean stops it at 90. Longest steps: SEARCH_VIEWS 25 min, WILDCARD_VIEW 16 min, FETCH 15 min.` | Once a run, when the first step ends more than 60 minutes after the run started. The run goes on. |
| Halt | `Hansard refresh halted. {reason}` | On every halt. |
| Failure | `Hansard refresh failed. {error}` | On every failure, including a run that cannot start. For an error the code raises on purpose, `{error}` is its type and message. For any other error it is the type alone, so a database host or user name never reaches the chat. |
| Minutes run failed | `Hansard minutes run failed. {error}` | When the home minutes run fails, for an index page that answers 200 but cannot be read or for any other error. `{error}` follows the Failure row's rule. |
| Recheck halted | `Hansard recheck halted. {reason}` | On every halt of the recheck job. |
| Recheck failed | `Hansard recheck failed. {error}` | On every failure of the recheck job, including a run that cannot start. `{error}` follows the Failure row's rule. |

## `refresh_run` columns

`refresh_run` holds one row per run. Every count column is `integer NOT NULL` and counts only what that run did. A halted or failed run's counts hold what its committed months stored.

| Column | Type | Meaning |
|---|---|---|
| `id` | integer | Primary key |
| `website_responses_added` | integer | Raw report rows stored |
| `sitting_date_responses_added` | integer | Raw sitting rows stored |
| `sittings_added` | integer | Sitting rows stored |
| `reports_added` | integer | Report rows stored |
| `speeches_added` | integer | Speech rows stored |
| `speeches_linked` | integer | New speech rows linked to a speaker |
| `speeches_named_unlinked` | integer | New speech rows with a speaker label and no link |
| `attendances_added` | integer | Attendance rows stored |
| `attendances_linked` | integer | New attendance rows linked to a speaker |
| `reports_held_without_text` | integer | New hits not stored because their topic had no text |
| `reports_without_speech_rows` | integer | New reports the parser built no speech row for |
| `reports_rechecked` | integer | Always 0, because the daily job fetches no stored report again. The recheck job's count is `recheck_run.reports_rechecked` |
| `reports_changed` | integer | Always 0, for the same reason. The recheck job's count is `recheck_run.reports_changed` |
| `latest_sitting_date_with_text` | date, NULL | The latest sitting date of any stored report with text, after the run |
| `figures` | jsonb, NULL | The attribution figures, on every run that reaches the end (see "The `refresh_run` contract the API reads") |
| `step_seconds` | jsonb, NULL | The seconds each step took, saved as each step ends (see "How long a run takes"). NULL on runs before 27 December 2026 |
| `halt_reason` | text, NULL | Why the run halted |
| `failure_reason` | text, NULL | The error type and message, up to 1,000 characters |
| `started_at` | timestamptz | When the run started |
| `finished_at` | timestamptz, NULL | When the run ended. NULL while it runs |
| `status` | text | One of the four statuses below |

| Status | Meaning |
|---|---|
| `RUNNING` | The run has started and not ended. The next run marks a row still `RUNNING` after 12 hours as `FAILED` |
| `SUCCEEDED` | The data is committed, the three tables are vacuumed, the alerts and the ping are sent, and the counts are recorded |
| `HALTED` | A halt check stopped the run. Months committed before it stay stored |
| `FAILED` | An error stopped the run |

`reports_rechecked` and `reports_changed` stay in the table because the API's refresh endpoint still returns both.

## `minutes_run` columns

`minutes_run` holds one row per commit run of the home minutes run. A dry run writes none.

| Column | Type | Meaning |
|---|---|---|
| `id` | integer | Primary key |
| `halt_reason` | text, NULL | Why the index page was not read: the network error, or the status and the two bot filter headers |
| `failure_reason` | text, NULL | The error type and message, up to 1,000 characters |
| `started_at` | timestamptz | When the run started |
| `finished_at` | timestamptz, NULL | When the run ended. NULL while it runs |
| `status` | text | One of the four statuses below |

| Status | Meaning |
|---|---|
| `RUNNING` | The run has started and not ended. A run that systemd stops at its 30-minute limit stays `RUNNING`, and no later run changes it |
| `SUCCEEDED` | The run read the index page and the step ended. A file left `LISTED` or set to `NEEDS_REVIEW` does not stop it |
| `HALTED` | The index page could not be reached or answered other than 200, so the run stored nothing |
| `FAILED` | An error stopped the run. Files committed before it stay stored |

No page of the site reads the table. The maintainers ruled on 3 December 2026 that the site shows nothing about the minutes run (inbox item `minutes-line`), so the API's role has no grant on it.

## `recheck_run` columns

`recheck_run` holds one row per run of the recheck job. A dry run writes none. Every count column is `integer NOT NULL` and counts the checks the run stored. The run writes its counts when it ends, so a halted or failed run's counts hold the checks stored before it stopped, and a killed run's counts stay 0. Count a killed run's checks by its id: `SELECT outcome, count(*) FROM report_recheck WHERE recheck_run_id = <id> GROUP BY outcome`.

| Column | Type | Meaning |
|---|---|---|
| `id` | integer | Primary key |
| `reports_rechecked` | integer | Checks stored |
| `window_reports_rechecked` | integer | Checks stored of reports whose sitting falls in the last 14 days |
| `reports_changed` | integer | `CHANGED` checks stored |
| `reports_without_text` | integer | `NO_TEXT` checks stored |
| `halt_reason` | text, NULL | Why the run halted |
| `failure_reason` | text, NULL | The error type and message, up to 1,000 characters |
| `started_at` | timestamptz | When the run started |
| `finished_at` | timestamptz, NULL | When the run ended. NULL while it runs |
| `status` | text | One of the four statuses below, held by the check `ck_recheck_run_status` |

| Status | Meaning |
|---|---|
| `RUNNING` | The run has started and not ended. The next run marks a row still `RUNNING` after 12 hours as `FAILED` |
| `SUCCEEDED` | The crawl ended at the end of the list, after 22 minutes, or in the quiet window from 03:45 to 04:45, then the ping was sent and the counts recorded |
| `HALTED` | A halt check stopped the run. Checks stored before it stay stored |
| `FAILED` | An error stopped the run. Checks stored before it stay stored |

## `report_recheck` columns

`report_recheck` holds one row per check the recheck job stored. The run never updates or deletes a row, and the index `ix_report_recheck_report_id_checked_at` serves the read of each report's latest check.

| Column | Type | Meaning |
|---|---|---|
| `id` | integer | Primary key |
| `report_id` | text | The SPRS report id of the report checked |
| `fetched_content_hash` | text, NULL | The SHA-256 hash of the fetched text. NULL for `NO_TEXT` |
| `fetched_content` | text, NULL | The fetched text, for `CHANGED` only |
| `outdated_copy_content` | text, NULL | What SPRS's outdated copy printed for a `CHANGED` report, empty when that copy did not serve it. NULL for every other outcome, for a check made before the column existed, and when the run had no session on the outdated copy |
| `checked_at` | timestamptz | When the run checked the report |
| `outcome` | text | One of the three outcomes below |
| `recheck_run_id` | integer | The run that stored the check, a foreign key to `recheck_run.id` |

| Outcome | Meaning |
|---|---|
| `SAME` | The fetched text is the stored text |
| `CHANGED` | The fetched text differs from the stored text, and the row keeps it |
| `NO_TEXT` | SPRS served the report with no text |

Four check constraints hold each row to its outcome:

- `ck_report_recheck_outcome` allows only the three outcomes.
- `ck_report_recheck_fetched_content_hash` makes `fetched_content_hash` NULL for `NO_TEXT` and for no other outcome.
- `ck_report_recheck_fetched_content` makes `fetched_content` hold text for `CHANGED` and for no other outcome.
- `ck_report_recheck_outdated_copy_content` keeps `outdated_copy_content` NULL for every outcome but `CHANGED`.

This query lists the changed reports that the two copies print differently. Parliament's edits read the same on both copies, as all 15 of December 2026 did:

```sql
SELECT report_id, checked_at FROM report_recheck WHERE outdated_copy_content <> fetched_content ORDER BY checked_at;
```

No page of the site reads either table, so the API's role has no grant on them.

## Figures and the register

`CLAUDE.md` asks every write to the speech table to end with a `docs/figures/` file. A scheduled job cannot commit one, so every run stores the same figures as `scripts/attribution_text_share.py` in `refresh_run.figures`. Supervised writes still commit their file.

The register (`docs/data-loss-register.md`) has rows for what the refresh keeps or skips. Their counts grow run by run in the `refresh_run` columns `reports_held_without_text`, `reports_without_speech_rows`, and `speeches_named_unlinked`, and in `recheck_run.reports_changed`, and a supervised update of the register reads them from there.

## Running it locally

Run it only against the scratch database:

```bash
DATABASE_URL=postgresql://user:password@localhost:5435/hansard_launch python refresh.py
```

A local run sends live requests to SPRS at the crawl rate, so start one only when that is the point. Unset `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and `HEALTHCHECKS_PING_URL` first, so it sends no alert and no ping. The tests (`poetry run pytest`) send no request.

The recheck job sends live requests too. A run that writes refuses to start without both Telegram variables, so locally run the dry run, with `HEALTHCHECKS_RECHECK_PING_URL` unset:

```bash
CRAWL_GAP_SECONDS=5 DATABASE_URL=postgresql://user:password@localhost:5435/hansard_launch python recheck.py --dry-run
```

## The Parliament 15 backfill

The Parliament 15 backfill is separate from the scheduled refresh and runs later, in five supervised steps. All of it runs supervised with the owner role, not `hansard_refresh`. The member load inserts into `speaker`, and stage 9 inserts into `person` and sets `speaker.person_id`, and the write role has no grant for any of that.

1. `python scripts/load_parliament_speakers.py --parliament 15`, a dry run. Review the members it lists, then run it again with `--commit`.
2. `python -m scripts.load_heads_of_state --commit`, supervised. It adds the President's Parliament 15 row, and stage 9 then gives that row its `person_id`.
3. Stage 9 for the new speakers: `populate_persons` in `populate/persons.py`.
4. `python refresh.py --allow-parliament 15`, supervised.
5. `python scripts/attribution_text_share.py --output docs/figures/YYYY-MM-DD-backfill-15.txt` on production, because the replica holds no Parliament 15 rows. Add a register row, as `CLAUDE.md` requires.

Two things affect the backfill run. The Prime Minister and President terms run to the present. A bare "The Prime Minister" row in Parliament 15 links, and a "The President" row in the Parliament 15 President's Address links once `scripts/load_heads_of_state.py` has run. The sitting probe covers every date from 9 April 2025, about 560 requests at the crawl rate, plus the topic requests.

The backfill ran on production. Before it, `scripts/load_heads_of_state.py` inserted one `speaker` row, Tharman Shanmugaratnam for Parliament 15, and stage 9 set its `person_id`. `refresh.py --allow-parliament 15` then took four runs, `refresh_run` ids 1 to 4. Runs 1 and 2 stored nothing. Across the four runs (counted on 19 October 2026), `hansardwebsiteresponse` went from 47,439 to 52,250 rows, `hansardsittingdateresponse` from 1,719 to 1,758, and `speech` from 1,051,922 to 1,115,831. The 63,909 speech rows dated from 1 September 2025 are all new, and 62,050 of them are linked.

Run 3's row is `FAILED` with zero counts, because the orchestrator closed it by hand after it committed September 2025, so its rows are counted in no `refresh_run` row. Run 4 holds October 2025 to October 2026 and is `SUCCEEDED`. Run 5, a plain `python refresh.py`, is `SUCCEEDED` with 0 rows added and 300 reports re-checked.

`hansard_replica` holds no Parliament 15 rows, and the backfill leaves it alone. `scripts/attribution_text_share.py` only reads. Step 5 ran on production, not on the replica. Its figures file is `docs/figures/2026-10-19-backfill-15.txt`, and the entry in `docs/progress.md` ("Measuring progress") gives its figures.

## Write role SQL

The maintainers run this. The build never does.

```sql
CREATE ROLE hansard_refresh LOGIN PASSWORD '<set by the maintainers>';
GRANT CONNECT ON DATABASE <database> TO hansard_refresh;
GRANT USAGE ON SCHEMA public TO hansard_refresh;
GRANT SELECT ON hansardwebsiteresponse, hansardsittingdateresponse, report, speech, sitting, attendance, speaker, refresh_run TO hansard_refresh;
GRANT INSERT ON hansardwebsiteresponse, hansardsittingdateresponse, report, speech, sitting, attendance, refresh_run TO hansard_refresh;
GRANT UPDATE (speaker_id) ON speech, attendance TO hansard_refresh;
GRANT SELECT, INSERT ON report_asker, report_asker_repeat, report_participant, report_question_state, report_link TO hansard_refresh;
GRANT SELECT, INSERT ON attendance_office, report_put_to, office_title_ministry TO hansard_refresh;
GRANT SELECT, INSERT, UPDATE ON office_printed_range TO hansard_refresh;
GRANT SELECT ON ministry, ministry_see_also TO hansard_refresh;
GRANT SELECT, INSERT ON bill, billreport, billkey, billreportspeaker, billstageline TO hansard_refresh;
GRANT UPDATE (title, last_sitting_date, is_passed) ON bill TO hansard_refresh;
GRANT SELECT, INSERT ON minutes, minutes_index_capture TO hansard_refresh;
GRANT SELECT, INSERT ON minutes_division, division_vote TO hansard_refresh;
GRANT SELECT, INSERT ON division_party_count TO hansard_refresh;
GRANT SELECT ON partyaffiliation TO hansard_refresh;
GRANT UPDATE (status, index_source, index_capture_id, printed_label, printed_parliament, file_url, archive_timestamp, file_format, sha256, size_bytes, file_bytes, fetched_at, extracted_text, status_note) ON minutes TO hansard_refresh;
GRANT UPDATE ON refresh_run TO hansard_refresh;
GRANT MAINTAIN ON speech, report, attendance TO hansard_refresh;
GRANT MAINTAIN ON report_search, report_search_fact, report_search_word, report_search_wildcard_word TO hansard_refresh;
GRANT SELECT, INSERT, UPDATE, MAINTAIN ON report_search_word_mask TO hansard_refresh;
GRANT SELECT ON report_search_fact, report_search_word TO hansard_refresh;
GRANT USAGE ON SEQUENCE hansardwebsiteresponse_id_seq, hansardsittingdateresponse_id_seq, report_id_seq, speech_id_seq, sitting_id_seq, sittingattendance_id_seq, refresh_run_id_seq TO hansard_refresh;
GRANT USAGE ON SEQUENCE report_asker_id_seq, report_asker_repeat_id_seq, report_participant_id_seq, report_question_state_id_seq, report_link_id_seq TO hansard_refresh;
GRANT USAGE ON SEQUENCE attendance_office_id_seq, office_printed_range_id_seq, report_put_to_id_seq, office_title_ministry_id_seq TO hansard_refresh;
GRANT USAGE ON SEQUENCE bill_id_seq, billreport_id_seq, billkey_id_seq, billreportspeaker_id_seq, billstageline_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON attached_file, attached_file_pointer TO hansard_refresh;
GRANT UPDATE (attached_file_id) ON attached_file_pointer TO hansard_refresh;
GRANT USAGE ON SEQUENCE attached_file_id_seq, attached_file_pointer_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON select_committee_report, select_committee_report_bill TO hansard_refresh;
GRANT USAGE ON SEQUENCE select_committee_report_id_seq, select_committee_report_bill_id_seq TO hansard_refresh;
GRANT SELECT ON select_committee_report, select_committee_report_bill TO <the API's read-only role>;
GRANT SELECT, INSERT ON leave_period, leave_period_printing, seat_holding TO hansard_refresh;
GRANT UPDATE (first_sitting_date, last_sitting_date, sitting_count) ON seat_holding TO hansard_refresh;
GRANT USAGE ON SEQUENCE leave_period_id_seq, leave_period_printing_id_seq, seat_holding_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON division TO hansard_refresh;
GRANT USAGE ON SEQUENCE division_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON recorded_dissent, recorded_dissent_member, minutes_recorded_dissent TO hansard_refresh;
GRANT USAGE ON SEQUENCE recorded_dissent_id_seq, recorded_dissent_member_id_seq, minutes_recorded_dissent_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON put_forward TO hansard_refresh;
GRANT USAGE ON SEQUENCE put_forward_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON amendment, amendment_person, motion_result TO hansard_refresh;
GRANT USAGE ON SEQUENCE amendment_id_seq, amendment_person_id_seq, motion_result_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON budget_report, budget_line TO hansard_refresh;
GRANT USAGE ON SEQUENCE budget_report_id_seq, budget_line_id_seq TO hansard_refresh;
GRANT SELECT ON budget_report, budget_line TO <the API's read-only role>;
GRANT USAGE ON SEQUENCE minutes_id_seq, minutes_index_capture_id_seq TO hansard_refresh;
GRANT USAGE ON SEQUENCE minutes_division_id_seq, division_vote_id_seq, division_party_count_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON minutes_attendance_office TO hansard_refresh;
GRANT USAGE ON SEQUENCE minutes_attendance_office_id_seq TO hansard_refresh;
GRANT SELECT ON minutes_attendance_office TO <the API's read-only role>;
GRANT SELECT, INSERT ON minutes_run TO hansard_refresh;
GRANT UPDATE (status, halt_reason, failure_reason, finished_at) ON minutes_run TO hansard_refresh;
GRANT USAGE ON SEQUENCE minutes_run_id_seq TO hansard_refresh;
GRANT SELECT, INSERT ON recheck_run, report_recheck TO hansard_refresh;
GRANT UPDATE (reports_rechecked, window_reports_rechecked, reports_changed, reports_without_text, status, halt_reason, failure_reason, finished_at) ON recheck_run TO hansard_refresh;
GRANT USAGE ON SEQUENCE recheck_run_id_seq, report_recheck_id_seq TO hansard_refresh;
GRANT SELECT (id, website_responses_added, sitting_date_responses_added, sittings_added, reports_added, speeches_added, speeches_linked, speeches_named_unlinked, attendances_added, attendances_linked, reports_held_without_text, reports_without_speech_rows, reports_rechecked, reports_changed, latest_sitting_date_with_text, figures, started_at, finished_at, status) ON refresh_run TO <the API's read-only role>;
GRANT SELECT (id, link_type, printed_citation, source_report_id, target_report_id) ON report_link TO <the API's read-only role>;
```

The office migration and these grants come before any push of the daily job, because a missing grant fails the month. The role needs `UPDATE` on `office_printed_range` only to extend a stored range, and `SELECT` alone on `ministry` and `ministry_see_also`, which only a supervised run writes. The office tables are small, so `_vacuum_analyze_tables` leaves them out, and the role has no `MAINTAIN` on them.

Production order for `report_search_word_mask`: migration `d7e2a9c4f1b6`, which copies the grants of `report_search_word` onto the table, then the `GRANT SELECT, INSERT, UPDATE, MAINTAIN` and the `GRANT SELECT` on `report_search_fact` and `report_search_word` above for `hansard_refresh` (the migration's copy gives it only `MAINTAIN`), then `GRANT UPDATE ON report_search_word_mask TO hansard_apply;` (the copy gives it `SELECT` and `MAINTAIN`, and the write chain empties the masks) and the API's `SELECT` in the hansard repository's `docs/api-database-role.md`, then the push of the scraper, then the first run, which fills the table. The role also needs `TEMP` on the database for the staging table, which Postgres gives every role unless it was revoked. Until the first run has filled the table the API reads no row and drops no report, so a search answers as it did before the masks. The scraper goes first and the hansard push after it, because the API reads a table the scraper's migration creates.

Undo order for `report_search_word_mask`: the API has no fallback on this table, so a masked quoted-phrase search on Report matches returns a 500 once the table is gone or a grant is missing. Revert the hansard API change first and let it deploy, then run `alembic downgrade a1d6f4c8b357`, which drops the table only.

Production order for the report search views: migration `d4a91c7e5b28`, then the `MAINTAIN` grant on `report_search` and `report_search_word` above, then the push to `master`. A push before the migration and the grant fails every run at step 26, because a push deploys the job. The migration builds both views with data; the report view took 43 s on the 3 December 2026 copy. The API's read grant on both views is in the hansard repository's `docs/api-database-role.md`. Migration `f8a4c2e19b37` widens `report_search_word` under a temporary name outside the 03:30 to 05:00 SGT refresh window, swaps it in under short `100ms` lock tries, and copies and checks grants via `aclexplode` (`hansard_api`, `hansard_refresh`, `hansard_apply`, and default-privilege roles); run it before the hansard API change that selects `report_ids` and `mention_counts`. Migration `a7c3e5f1b92d` builds `report_search_fact` from `report_search` and `report` with data, then copies every grant `report_search` holds (the API's `SELECT` and the refresh and apply roles' `MAINTAIN`) onto it, so it needs no grant by hand; run it before the hansard API change that reads the view. Migration `b6e1d9a4c0f2` adds `parliament_number` and `report_type` to `report_search_fact` the way `f8a4c2e19b37` widened the word view: it builds the wider view under a temporary name, copies the grants, swaps it in under short `100ms` lock tries, keeps the unique index so the view still refreshes concurrently, and checks the owner, grants, index and columns after the swap. Run it as `doadmin` outside the 03:30 to 05:00 SGT refresh window, before the hansard API change that filters on the two columns; its downgrade restores the narrow view. After it, check `has_table_privilege('hansard_refresh', 'report_search_fact', 'MAINTAIN')` and the same for `hansard_apply` before the push, because a push before the grant fails every run at step 26. Migration `b3d7e1f90a26` builds `report_search_wildcard_word` with data in one transaction under a 30-minute statement timeout; the build took 3 min 26 s on the 19 December 2026 desktop copy, and 12 min 5 s on production in the 20 December 2026 trial. Run it outside 03:30 to 05:00 SGT. It copies every grant on `report_search` onto the new view, so the API's read role, `hansard_refresh` and `hansard_apply` hold there what they hold on `report_search`; check the view's grants before the push to `master`, because a push before them fails every run at step 26. Run it before the hansard API change that reads the word list. It is a new view, so no reader waits on it, and `alembic downgrade` drops it.

Production order for attached files: the outstanding migrations, then migration `81ba3804b972`, then the three grants above, then the push to `master`, then the backfill (`python -m scripts.apply_attached_files --commit`). A push before the tables and grants fails every run, because a push deploys the job, and the setting that hides an unreleased endpoint does not cover the job. The backfill comes after the push, or runs again after the first daily run on the new code, because the daily path sees only its own run's rows.

The refresh job does not write `attached_file_address_check`, so `hansard_refresh` needs no grant on it. Only a supervised run of `scripts/apply_attached_file_address_checks.py` writes it. The API's read grant is in the hansard repository's `docs/api-database-role.md`.

Production order for Select Committee reports: migration `f5d2b8a7c316`, then the three Select Committee grants above, then the push to `master`. A push deploys the job, and the job would write `THIRD_READING_ORDER` stage lines that the production `billstage` type lacks.

Production order for hand-kept record pairs: migrations `c4a8e2d7f913` and `e2f6b9a1d405`, then the push to `master`, then the `Apply` workflow, which runs the pushed commit, with `scripts.apply_bill_fixes --plan-file write-chain/bill-fixes.json` (it joins Bill 691 to 627, which the last listed pair needs) and the follow-ons `scripts.apply_bill_speakers --report-id 37085 37046 36611; scripts.apply_put_forward --report-id 37085 37046 36611; scripts.apply_hand_kept_lapsed_bills --plan-file write-chain/lapsed-bills.json`. Run the migrations with `PGOPTIONS='-c lock_timeout=2s'` while no `Apply` run is going, because `ALTER TABLE bill` waits for every open read of `bill` and the site's reads then wait behind it. The first migration adds the `HAND_KEPT_PAIR` value of `reportlinkrule` and the second adds `bill.passed_bill_id`. A push before them fails the daily run that adds a new Bill, because the insert names the new column, and the report link step, because it inserts rows of the new rule. No grant changes: `hansard_refresh` already holds `INSERT` on `report_link`, `hansard_apply` holds every table privilege, and the API's `SELECT` on `bill` is table-wide, so it covers the new column. The API's column grant on `report_link` does not list `rule`, so the new value reaches no reader. The daily run inserts the 67 pairs of `data/hand_kept_report_pairs.json` at its next report link step, and `python -m scripts.apply_report_links --commit` writes the same rows.

Production order for the earlier names of repealed Acts: migration `f3a7c1d9e8b2` (with any earlier migration still pending), which adds the `HAND_KEPT_EARLIER_NAME` value of `repealedacturlsource`, then the push to `master`, then the `Apply` workflow with `scripts.apply_bill_fixes --plan-file write-chain/bill-fixes.json`. A push before the migration fails the next `apply_bill_fixes` or `apply_act_links` write, which stores the new value. No grant changes: `hansard_apply` writes every column of `bill`, and the API does not read `repealed_act_url_source`. The daily run does not set `repealed_act_url`.

Production order for minutes titles: migration `c7e2a9d4f1b6`, then the three minutes attendance office grants above, then `apply_minutes_attendance_offices` and `apply_ministries`, then the push to `master`. A push before the table and grants fails the home minutes run on its next stored file, and `apply_ministries` before the migration fails on the see-also columns.

Production order for the minutes run row: migration `4e3d2c747f49`, then the four minutes run grants above, then the push to `master`. The desktop timer runs `origin/master`, so a push before the table and grants stops every home minutes run before its first request. The job writes no `minutes_run` row and is not affected.

Production order for the recheck job: migration `e3c3159b49d8`, which adds `recheck_run` and `report_recheck` (with any earlier migration still pending), then the three recheck grants above, then the recheck check below, then the push to `master`, then the hansard push that adds the `recheck` job to the app spec. The nightly job reads neither table, so a push before the tables does not stop it, but the recheck job's first run fails without them. The site's role, `hansard_api`, gets no grant on either table, because no page reads them. Its grants are explicit, so leaving it out needs no SQL. Default privileges give `hansard_readonly` and `hansard_backup` `SELECT` on both tables.

Production order for the outdated copy's text: migration `c3f7a9e1d2b6`, which adds `report_recheck.outdated_copy_content`, then the push to `master`. A push before the migration fails every recheck run and every `apply_report_revisions` run, because both read the column. No grant changes, because the recheck grants cover the whole table. Before a downgrade, revert the push.

Production order for recorded dissents: migration `e7d2a5c9b314` (with any earlier migration still pending), then the two recorded dissent grants above, then the recorded dissent check below, then the first fills (`python -m scripts.apply_recorded_dissents`, then `python -m scripts.apply_minutes_recorded_dissents`, each a dry run and then `--commit` with its plan file), then the push to `master`. A push before the tables and grants fails every daily run at the month's last step, and the desktop minutes run on its next file, because a push deploys the job and the timer runs `origin/master`. The fills come before the push so that the daily job, which only inserts, never meets a stored report or minutes file with no rows.

Production order for put forwards: migration `a5c2e8f4b719` (with any earlier migration still pending), then the two put forward grants above and the `hansard_apply` grants SQL again, then the put forward check below, then the push to `master`, then the fill through the Apply workflow (`scripts.apply_put_forward`, which runs the pushed commit, after `apply_bill_speakers`, the office printed ranges and `apply_ministries`) before the next 04:00 run. The API's read grant on `put_forward` is in the hansard repository's `docs/api-database-role.md`, not here. A push before the table and grants fails every daily run at the month's last step. The fill rebuilds the whole table: `write_put_forward_plan` deletes every stored row and inserts the plan, and `hansard_apply` holds `DELETE`. A daily run that lands first does no harm, because it only inserts rows for reports in its own window and the fill replaces them.

Production order for amendments and motion results: migration `b8e4d1c7a290` (with any earlier migration still pending), then the two amendment grants above and the `hansard_apply` grants SQL again, then the amendment check below, then the push to `master`, then the fill through the Apply workflow with `scripts.apply_put_forward`, which adds the motions that were filed and never moved, and then `scripts.apply_amendments`. Both run the pushed commit. The API's read grant on the three tables is in the hansard repository's `docs/api-database-role.md`, and it comes before the hansard push that reads them. A push before the tables and grants fails every daily run at the month's last step. `scripts.apply_amendments` deletes every stored row of the three tables and inserts the plan. It reads every sitting after the hand-read ones again, so a daily run that lands first loses nothing. To undo it, revert the hansard change first and let it deploy, then revert the scraper push, then run `alembic downgrade` to the migration before `b8e4d1c7a290`, which drops the three tables. The rows can be rebuilt from the two data files.

Production order for the Budget tables: migration `1537cdb1440d` (with any earlier migration still pending), then the three Budget grants above and the `hansard_apply` grants SQL again, then the Budget check below, then the push to `master`, then the fill through the Apply workflow (`scripts.apply_budget_reports`, which runs the pushed commit). A push before the table and grants does not fail the daily run. On a day with a new `budget` report or Supply Bill reading, the Budget part of step 21 rolls back and alerts instead. The fill deletes every stored row and inserts the plan, so a daily run that lands first does no harm. The downgrade of `1537cdb1440d` takes an `ACCESS EXCLUSIVE` lock on `report`, which stops readers while it waits and runs, so run it only when no long query is open.

Production order for `refresh_run.step_seconds`: migration `7c1e5a9d3f42`, then the push to `master`. A push before it fails every daily run at step 1 and every `Apply` run, because the code selects the new column. No grant changes.

Production order for `budget_report.period_printed`: migration `59eef13a85ed`, then the push to `master`, then the Apply workflow with `scripts.apply_budget_reports`, which fills the column on stored rows. A push before the migration does not fail the daily run, but on a day with a new `budget` report or Supply Bill reading the Budget part of step 21 rolls back and alerts. No grant changes, because every role holds table-level grants on `budget_report`. The migration takes an `ACCESS EXCLUSIVE` lock on `budget_report` for a moment, so run it with `PGOPTIONS='-c lock_timeout=2s'`.

The table and sequence names are those on the scratch copy. `attendance` owns `sittingattendance_id_seq`. Confirm each name on the remote with `\d <table>` first.

A push to `master` deploys this stage, and every run fails until the tables and these grants exist, so the migrations and the grants come first. The maintainers run this after the grants and before the push. Every row must be true. The build never runs it.

```sql
SELECT table_name AS object, 'SELECT' AS privilege, has_table_privilege('hansard_refresh', table_name, 'SELECT') AS is_granted
FROM unnest(ARRAY['bill', 'billreport', 'billkey', 'billreportspeaker', 'billstageline', 'select_committee_report', 'select_committee_report_bill']) AS table_name
UNION ALL
SELECT table_name, 'INSERT', has_table_privilege('hansard_refresh', table_name, 'INSERT')
FROM unnest(ARRAY['bill', 'billreport', 'billkey', 'billreportspeaker', 'billstageline', 'select_committee_report', 'select_committee_report_bill']) AS table_name
UNION ALL
SELECT 'bill.' || column_name, 'UPDATE', has_column_privilege('hansard_refresh', 'bill', column_name, 'UPDATE')
FROM unnest(ARRAY['title', 'last_sitting_date', 'is_passed']) AS column_name
UNION ALL
SELECT sequence_name, 'USAGE', has_sequence_privilege('hansard_refresh', sequence_name, 'USAGE')
FROM unnest(ARRAY['bill_id_seq', 'billreport_id_seq', 'billkey_id_seq', 'billreportspeaker_id_seq', 'billstageline_id_seq', 'select_committee_report_id_seq', 'select_committee_report_bill_id_seq']) AS sequence_name;
```

The maintainers run this check after the three minutes attendance office grants, the same way. Every row must be true.

```sql
SELECT 'minutes_attendance_office' AS object, privilege, has_table_privilege('hansard_refresh', 'minutes_attendance_office', privilege) AS is_granted
FROM unnest(ARRAY['SELECT', 'INSERT']) AS privilege
UNION ALL
SELECT 'minutes_attendance_office_id_seq', 'USAGE', has_sequence_privilege('hansard_refresh', 'minutes_attendance_office_id_seq', 'USAGE');
```

The maintainers run this check after the four minutes run grants, the same way. Every row must be true.

```sql
SELECT 'minutes_run' AS object, privilege, has_table_privilege('hansard_refresh', 'minutes_run', privilege) AS is_granted
FROM unnest(ARRAY['SELECT', 'INSERT']) AS privilege
UNION ALL
SELECT 'minutes_run.' || column_name, 'UPDATE', has_column_privilege('hansard_refresh', 'minutes_run', column_name, 'UPDATE')
FROM unnest(ARRAY['status', 'halt_reason', 'failure_reason', 'finished_at']) AS column_name
UNION ALL
SELECT 'minutes_run_id_seq', 'USAGE', has_sequence_privilege('hansard_refresh', 'minutes_run_id_seq', 'USAGE');
```

The maintainers run this check after the two recorded dissent grants, the same way. Every row must be true, including the last six, which confirm that default privileges gave the backup role, `hansard_backup`, read access to the new tables and sequences, so the weekly dump holds them.

```sql
SELECT table_name AS object, privilege, has_table_privilege('hansard_refresh', table_name, privilege) AS is_granted
FROM unnest(ARRAY['recorded_dissent', 'recorded_dissent_member', 'minutes_recorded_dissent']) AS table_name, unnest(ARRAY['SELECT', 'INSERT']) AS privilege
UNION ALL
SELECT sequence_name, 'USAGE', has_sequence_privilege('hansard_refresh', sequence_name, 'USAGE')
FROM unnest(ARRAY['recorded_dissent_id_seq', 'recorded_dissent_member_id_seq', 'minutes_recorded_dissent_id_seq']) AS sequence_name
UNION ALL
SELECT table_name || ', hansard_backup', 'SELECT', has_table_privilege('hansard_backup', table_name, 'SELECT')
FROM unnest(ARRAY['recorded_dissent', 'recorded_dissent_member', 'minutes_recorded_dissent']) AS table_name
UNION ALL
SELECT sequence_name || ', hansard_backup', 'SELECT', has_sequence_privilege('hansard_backup', sequence_name, 'SELECT')
FROM unnest(ARRAY['recorded_dissent_id_seq', 'recorded_dissent_member_id_seq', 'minutes_recorded_dissent_id_seq']) AS sequence_name;
```

The maintainers run this check after the two put forward grants, the same way. Every row must be true, including the last two, which confirm that default privileges gave the backup role, `hansard_backup`, read access to the new table and sequence, so the weekly dump holds them.

```sql
SELECT 'put_forward' AS object, privilege, has_table_privilege('hansard_refresh', 'put_forward', privilege) AS is_granted
FROM unnest(ARRAY['SELECT', 'INSERT']) AS privilege
UNION ALL
SELECT 'put_forward_id_seq', 'USAGE', has_sequence_privilege('hansard_refresh', 'put_forward_id_seq', 'USAGE')
UNION ALL
SELECT 'put_forward, hansard_backup', 'SELECT', has_table_privilege('hansard_backup', 'put_forward', 'SELECT')
UNION ALL
SELECT 'put_forward_id_seq, hansard_backup', 'SELECT', has_sequence_privilege('hansard_backup', 'put_forward_id_seq', 'SELECT');
```

The maintainers run this check after the two amendment grants, the same way. Every row must be true, including those for `hansard_backup`, which confirm that default privileges gave the backup role read access, so the weekly dump holds the new tables.

```sql
SELECT table_name AS object, privilege, has_table_privilege('hansard_refresh', table_name, privilege) AS is_granted
FROM unnest(ARRAY['amendment', 'amendment_person', 'motion_result']) AS table_name, unnest(ARRAY['SELECT', 'INSERT']) AS privilege
UNION ALL
SELECT sequence_name, 'USAGE', has_sequence_privilege('hansard_refresh', sequence_name, 'USAGE')
FROM unnest(ARRAY['amendment_id_seq', 'amendment_person_id_seq', 'motion_result_id_seq']) AS sequence_name
UNION ALL
SELECT table_name || ', hansard_backup', 'SELECT', has_table_privilege('hansard_backup', table_name, 'SELECT')
FROM unnest(ARRAY['amendment', 'amendment_person', 'motion_result']) AS table_name
UNION ALL
SELECT sequence_name || ', hansard_backup', 'SELECT', has_sequence_privilege('hansard_backup', sequence_name, 'SELECT')
FROM unnest(ARRAY['amendment_id_seq', 'amendment_person_id_seq', 'motion_result_id_seq']) AS sequence_name;
```

The maintainers run this check after the three Budget grants, the same way. Every row must be true, including those for `hansard_backup`, which confirm that default privileges gave the backup role read access, so the weekly dump holds the new tables.

```sql
SELECT table_name AS object, privilege, has_table_privilege('hansard_refresh', table_name, privilege) AS is_granted
FROM unnest(ARRAY['budget_report', 'budget_line']) AS table_name, unnest(ARRAY['SELECT', 'INSERT']) AS privilege
UNION ALL
SELECT sequence_name, 'USAGE', has_sequence_privilege('hansard_refresh', sequence_name, 'USAGE')
FROM unnest(ARRAY['budget_report_id_seq', 'budget_line_id_seq']) AS sequence_name
UNION ALL
SELECT table_name || ', hansard_backup', 'SELECT', has_table_privilege('hansard_backup', table_name, 'SELECT')
FROM unnest(ARRAY['budget_report', 'budget_line']) AS table_name
UNION ALL
SELECT sequence_name || ', hansard_backup', 'SELECT', has_sequence_privilege('hansard_backup', sequence_name, 'SELECT')
FROM unnest(ARRAY['budget_report_id_seq', 'budget_line_id_seq']) AS sequence_name;
```

The maintainers run this check after the three recheck grants, the same way. Every row must be true, including the last two, which confirm that `hansard_api` cannot read either table.

```sql
SELECT table_name AS object, privilege, has_table_privilege('hansard_refresh', table_name, privilege) AS is_granted
FROM unnest(ARRAY['recheck_run', 'report_recheck']) AS table_name, unnest(ARRAY['SELECT', 'INSERT']) AS privilege
UNION ALL
SELECT 'recheck_run.' || column_name, 'UPDATE', has_column_privilege('hansard_refresh', 'recheck_run', column_name, 'UPDATE')
FROM unnest(ARRAY['reports_rechecked', 'window_reports_rechecked', 'reports_changed', 'reports_without_text', 'status', 'halt_reason', 'failure_reason', 'finished_at']) AS column_name
UNION ALL
SELECT sequence_name, 'USAGE', has_sequence_privilege('hansard_refresh', sequence_name, 'USAGE')
FROM unnest(ARRAY['recheck_run_id_seq', 'report_recheck_id_seq']) AS sequence_name
UNION ALL
SELECT table_name || ', hansard_api', 'no SELECT', NOT has_table_privilege('hansard_api', table_name, 'SELECT')
FROM unnest(ARRAY['recheck_run', 'report_recheck']) AS table_name;
```

The role gets no DELETE or TRUNCATE on any table. It gets no `UPDATE` on `hansardwebsiteresponse`, `hansardsittingdateresponse`, or `speaker`, `UPDATE` on three columns of `bill` only (`title`, `last_sitting_date`, and `is_passed`), `UPDATE` on `minutes` limited to the columns above (every column but `id` and `sitting_date`), `UPDATE` on the four columns of `minutes_run` a run ends with, `UPDATE` on the eight columns of `recheck_run` a run ends with, no `UPDATE` on `report_recheck`, and no `CREATE`, so it cannot run migrations. Migrations stay supervised, with the owner role. `SELECT ... FOR UPDATE` on `refresh_run` needs the `UPDATE` grant the role has, and on `recheck_run` the column `UPDATE` grant it has. `MAINTAIN` lets the role run `VACUUM` and `ANALYZE` on the three tables, and `REFRESH MATERIALIZED VIEW` on the three report search views, and also `REINDEX` and `CLUSTER`, which the refresh never runs. The grant is in place on production, made as `doadmin`, the tables' owner. The figures pass reads every report and speech row, which the `SELECT` grants cover.

The home minutes run logs in with this role too. The grants on `minutes`, `minutes_index_capture`, `minutes_division`, `minutes_recorded_dissent`, `minutes_attendance_office`, `minutes_run`, and `division_party_count` are for it alone, because the job writes none of those tables, and both runs write `division`, `division_vote`, `recorded_dissent` and `recorded_dissent_member`. The recheck job logs in with this role as well, and the grants on `recheck_run` and `report_recheck` are for it alone.

The API's role gets a column grant on `refresh_run` that leaves out `halt_reason` and `failure_reason`, because a failure reason can carry database host and user names. It also leaves out `step_seconds`, which the site has no use for. The API's reader never selects those three columns.

## Supervised writes from a GitHub Actions workflow

A fix to stored rows reaches production through a supervised write, which the daily jobs never do. `.github/workflows/apply.yml` runs one from the pushed commit, so no write login lives on a laptop and no worktree drifts from `master`. The workflow runs `scripts/run_write_chain.py`.

The workflow runs by hand from the Actions tab, on `master`. Start no run between 03:30 and 05:30 Singapore time: the nightly job starts at 04:00, and both refresh the same search views, so one waits for the other, which can add about 16 minutes to the job. Its inputs are:

- `command`: the write, as `scripts.apply_x arguments`. The command must start with a `scripts.apply_` module. A plan file goes under `write-chain/`, for example `scripts.apply_speaker_links write-chain/plan.json`.
- `follow_ons`: the passes the write needs, separated by `;`, in the same form. `CLAUDE.md` says which ones a write needs.

The `plan` job logs in with the read-only role, runs the dry run, takes the figures before the write, and uploads `write-chain/`. The `apply` job waits for approval on the `production` environment, whose one reviewer is Royce's GitHub account. It then downloads the plan, checks that no `refresh_run` is `RUNNING`, commits the write, runs each follow-on as a dry run and then a commit, refreshes `report_search`, `report_search_fact`, `report_search_word` and `report_search_wildcard_word` in that order, and stops at the first failure. The refresh runs after every committed chain, because the chain cannot tell a write that changes a report's text, title or existence from one that does not, and `hansard_apply` holds `MAINTAIN` on all four views (`REVOKE` leaves it). It uploads the figures after the write. The figures file is committed afterwards, as `CLAUDE.md` asks.

A follow-on's plan reads the rows the write leaves, so a follow-on has no dry run in the `plan` job. The approval covers the write's plan only, and the log of each follow-on's dry run is in the `apply` job.

The session that started the run approves it with Royce's login when Royce said go in chat to that specific write and the dry run matches the rehearsal, or the counts Royce was shown before the go. Otherwise the run waits while the session asks Royce in chat. The reviewer stays because GitHub gives `HANSARD_APPLY_DATABASE_URL` only to an approved run, so nobody else with write access to the repository can start a write alone. The comment records what matched:

```bash
R=openhansard/hansard-scraper
RUN=<run id>
ENVIRONMENT_ID=$(gh api repos/$R/actions/runs/$RUN/pending_deployments --jq '.[0].environment.id')
gh api -X POST repos/$R/actions/runs/$RUN/pending_deployments \
  -F "environment_ids[]=$ENVIRONMENT_ID" -f state=approved \
  -f comment="<Royce's go, and the counts or plan hash that matched>"
```

The `apply` job logs in as `hansard_apply`. It can write every table except the raw responses, the run logs and the captures of outside pages, and it holds no DDL. A migration, a new table's grants and the speaker loads stay with the owner role. The maintainers run this SQL, and the build never does. Run it again after a migration adds or replaces a table or materialized view (including `report_search_word` if a migration drops and recreates it without copying its grants).

```sql
CREATE ROLE hansard_apply LOGIN PASSWORD '<set by the maintainers>';
GRANT CONNECT ON DATABASE <database> TO hansard_apply;
GRANT USAGE ON SCHEMA public TO hansard_apply;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO hansard_apply;
GRANT INSERT, UPDATE, DELETE, MAINTAIN ON ALL TABLES IN SCHEMA public TO hansard_apply;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO hansard_apply;
REVOKE INSERT, UPDATE, DELETE ON
    hansardwebsiteresponse, hansardsittingdateresponse, report_recheck,
    refresh_run, recheck_run, minutes_run, minutes_index_capture,
    actssupplementcapture, billssupplementcapture, repealedactscapture,
    alembic_version, report_search, report_search_fact, report_search_word,
    report_search_wildcard_word
FROM hansard_apply;
```

The repository secrets are `HANSARD_READONLY_DATABASE_URL`, for the `plan` job, and `HANSARD_APPLY_DATABASE_URL`, held in the `production` environment so that only an approved run reads it.

## The `refresh_run` contract the API reads

The API reads `refresh_run` with the read grant in "Write role SQL". The contract has three parts.

- **Columns.** As in "`refresh_run` columns": `id` integer primary key; the count columns, each `integer NOT NULL`: `website_responses_added`, `sitting_date_responses_added`, `sittings_added`, `reports_added`, `speeches_added`, `speeches_linked`, `speeches_named_unlinked`, `attendances_added`, `attendances_linked`, `reports_held_without_text`, `reports_without_speech_rows`, `reports_rechecked`, `reports_changed`; `latest_sitting_date_with_text` `date` NULL; `figures` `jsonb` NULL; `halt_reason` `text` NULL; `failure_reason` `text` NULL; `started_at` `timestamptz NOT NULL`; `finished_at` `timestamptz` NULL; `status` `text NOT NULL`, with the check `status IN ('RUNNING', 'SUCCEEDED', 'HALTED', 'FAILED')`; index `ix_refresh_run_started_at`.
- **`figures` shape.** `{"measured_at": "<ISO 8601 UTC>", "groups": [{"group", "report_count", "reports_with_rows_count", "zero_row_report_count", "linked_row_count", "named_unlinked_row_count", "adr_excluded_row_count", "no_speaker_row_count", "row_count", "linked_character_count", "body_character_count", "body_in_zero_row_reports", "report_types": [{"report_type", "report_count", "zero_row_report_count", "collapse_report_count", "collapse_character_count", "body_total", "category_to_row_count", "category_to_character_count"}]}]}`. The groups are "Parliaments 0 to 11", then every Parliament above 11 present in the data. The group fields are the stable contract. Per group, named linked is `linked_row_count / (linked_row_count + named_unlinked_row_count)`, all linked is `linked_row_count / row_count`, and text share is `linked_character_count / body_character_count`.
- **Footer rules.** "Includes sittings up to {date}" is `latest_sitting_date_with_text` of the latest `SUCCEEDED` row. "Last checked {date}" is that row's `finished_at` as a Singapore date. Halted and failed runs move neither. Figures come from the latest `SUCCEEDED` row whose `figures` is not null. While no `SUCCEEDED` row exists, the API shows no footer line and keeps its current figures.

An example `figures` value, from a test run on saved fixtures, cut to one group and one of that group's four report types:

```json
{
  "measured_at": "2026-10-18T16:26:45.710325+00:00",
  "groups": [
    {
      "group": "Parliament 14",
      "report_count": 30,
      "reports_with_rows_count": 30,
      "zero_row_report_count": 0,
      "linked_row_count": 55,
      "named_unlinked_row_count": 11,
      "adr_excluded_row_count": 0,
      "no_speaker_row_count": 9,
      "row_count": 75,
      "linked_character_count": 14525,
      "body_character_count": 16489,
      "body_in_zero_row_reports": 0,
      "report_types": [
        {
          "report_type": "written-answer",
          "report_count": 14,
          "zero_row_report_count": 0,
          "collapse_report_count": 0,
          "collapse_character_count": 0,
          "body_total": 9375,
          "category_to_row_count": {"linked": 33, "named_unlinked": 2},
          "category_to_character_count": {"linked": 8976, "named_unlinked": 399}
        }
      ]
    }
  ]
}
```

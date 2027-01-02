# 0032. Recheck reports on SPRS's current copy

Status: accepted, 2 January 2027. Royce first approved a fix described as reading each changed report on both copies and storing nothing while they disagree. The same day they approved this change, which differs on the point given under "Decision". Migration `c3f7a9e1d2b6` ran on production that day, before the push. It amends [ADR 0023](0023-recheck-every-stored-report.md).

Context. SPRS answers from two copies of its site behind one load balancer, and one copy is out of date. It answers `400` for ministers' Corrections by Written Statement of 2025 such as `written-statement-2628`, and it holds older text for some reports of the sittings of 7 March, 22 and 25 September and 4 and 6 November 2025. The recheck job sent each request without a cookie, so each read landed on either copy. Two faults followed. 11 of the 26 revisions found for the January 2027 write were differences between the copies and not edits by Parliament. And a report stored from the outdated copy, such as `budget-2620#`, read `SAME` whenever the check landed on that copy again.

Decision. The recheck job reads every report through one session that it has checked is on the current copy. When a report reads `CHANGED`, the job also reads it on the outdated copy, stores the current copy's text in `fetched_content` as before, and stores the outdated copy's text in `outdated_copy_content`. Reports of the five sittings go first in the queue, from `data/recheck_first_sittings.json`. `docs/refresh.md`, "The recheck job", gives the steps.

- The job stores a `CHANGED` check while the copies disagree. Storing nothing would leave `budget-2620#` and `bill-765#` with outdated text for as long as the outdated copy stays up, because the two copies never agree on them.
- The current copy is the one that prints the corrections. Nothing in SPRS's answers dates either copy.
- One nullable column was chosen over a fourth outcome, because `apply_report_revisions.py` and the site's API both read `CHANGED` rows and their `fetched_content`. Neither needs a change.
- The report count keeps its three searches without a session, because it already takes the highest total.

Consequences. The monthly write can tell Parliament's edits from differences between the copies with one query. The copy checks take the place of about 8 reports a night. If Parliament takes the corrections down from the current copy too, every run halts at its first step with one alert a night until the check uses another report. If Parliament repairs the outdated copy, every run spends 8 requests looking for it until the second session is removed from the code.

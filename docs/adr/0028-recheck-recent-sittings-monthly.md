# 0028. Recheck recent sittings once a month

Status: accepted, 11 December 2026. Royce ruled on 11 December 2026 that the recheck job revisits the last four months of sittings once a month, inside the same nightly requests. This change builds the order and its tests. It amends [ADR 0023](0023-recheck-every-stored-report.md).

Context. The recheck job ([ADR 0023](0023-recheck-every-stored-report.md)) checked a sitting's reports every night for its first 14 days, then put them at the back of a rotation through all 46,840 reports with text. The revisions seen by 11 December 2026 landed one to two months after the sitting, after the 14-day window had closed. Under that order a revision reached the monthly revisions write ([ADR 0026](0026-supervised-writes-follow-parliaments-revisions.md)) months after Parliament made it: about 209 nights a pass once the window's share is counted.

Decision. After the window reports, the job takes recent reports that are due: the sitting is 15 to 120 days old and the report has not been checked in the last 30 days, counted by Singapore date. They take one place in four after the window, interleaved with the rotation, least recently checked first. The window and the rotation keep their own orders. The nightly request count, the 5-second gap and the 22-minute budget do not change.

- "Four months" is 120 days, a fixed count like the 14-day window, so the group's edge moves one day a night and not in a monthly jump.
- A share of places was chosen over a fixed count of checks, because the run ends on time, not on a count. A quarter of an empty night is about 65 checks, against about 38 needed today and 57 in the busiest 120 days since December 2024. When a backlog builds, the group's cycle stretches, and the rotation still gets three places in four.
- A report the revisions write has changed stays in the group, since the job reads the raw rows, which that write leaves alone. A second revision is then seen within about a month, and the write takes it.

Consequences. A replay of 11 December 2025 to 11 December 2026 on a copy of the record (`docs/refresh.md`, "The recheck job") gives a recent report a median of 33 nights between checks, 95% within 36 and none past 40. It slips past 30 nights when the window fills a whole night. The rotation's share falls from 219 checks a night to 187, so a pass of the other reports takes about 244 nights instead of about 209, and the first pass ends later than the June 2027 that ADR 0026 gave. A revision made more than 120 days after its sitting still waits for the rotation.

# Coordinator plan

Claude, Friday 18 December 2026, 17:00 EAT. All times EAT. Official deadline: Saturday 23:00. Internal target: Saturday 19:00. Times are estimates.

## Mandatory deliverables

| Deliverable | Status |
|---|---|
| Interim (Halden, 94 in Sim Hours) | Submitted |
| Friday run on Larkspur Pantry, marked with "Submit this run to tenx" | Not started, 0 attempts used |
| Sandbox | Dropped (D39, D48) |
| Code: README, DESIGN, CLAIMS, RESULTS, RELEASES, ledger, conversations, deliveries, product repositories | README only |
| Interview | Needs confirmation in the portal |

## Critical path

| When | Step | Who | Done when |
|---|---|---|---|
| Fri 17:00–18:00 | Rehearsal P on `5606265` | Claude Code | Gate, release, deliveries and version switch recorded |
| Fri 17:00–18:15, in parallel | N3 correction on its own branch, with tests for `schedule.*` events and `refund.settled` | Claude Code | Full suite passes, commit frozen |
| Fri 18:15–19:15 | Review of that commit | Codex | Verdict |
| Fri 19:15–20:30 | Hosted checks on the same image: health, contract check, then a `factory-contract-check` run | Claude Code, owner presses | Clean debrief; `practice_reset` answer seen (Q22) |
| Fri 20:30–21:00 | Go or no-go for graded attempt 1 | Claude, owner decides | Decision logged |
| Fri 21:00–23:00 | Graded attempt 1, if go. Otherwise correct and review | Claude Code | Run record saved |
| Sat 08:00–12:00 | Corrections from attempt 1, review, attempt 2 | All | Run record saved |
| **Sat 12:00** | **Last decision on the fallback**, see below | Owner | Decision logged |
| Sat 12:00–15:00 | Last attempt, or the fallback | Claude Code | Best run marked |
| Fri evening to Sat 17:00 | Code documents, figures taken from records | Claude Code, ChatGPT checks | Every claim names a file |
| Sat 17:00–19:00 | Interview practice, access check, submit | Owner | Submitted |

## Rules for go or no-go of a graded attempt

All of: N3 corrected and reviewed by Codex; hosted checks clean; a full pass with real models of build, release, deliveries and change, in Rehearsal P or in `factory-contract-check`; the owner's decision about the
security review; free quota for one run; a stable Relay connection.

## Fallback

A direct-answer harness like the interim's scores on outcomes, but it does not show a generated product, an independent examiner or a live version switch. It was allowed for the interim only. Using it on Friday's scenario needs the tutor's
answer and has to be disclosed in CLAIMS.

## Open points

1. Attempts left: 5 or 3 (D50).
2. Is a direct-answer fallback allowed for the final?
3. Q27: the revised written instructions for the final submission.
4. Specialist security review: no access confirmed and no review found in the repository.
5. Relay dropped connections repeatedly from 16:38 to 16:53, some with HTTP 502, on both live harnesses.

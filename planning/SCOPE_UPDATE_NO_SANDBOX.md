# Scope update: no sandbox

Thursday 17 December 2026, written about 17:30 EAT.

- **Tutor clarification** (lead tutor, Slack, 14:53 EAT, passed on by the coordinator): no sandbox will be provided, and the submission will be similar to the interim.
- **Coordinator decision:** stop sandbox development, keep the branch, go on with the corrections. First priorities are the end-to-end rehearsal, the independent
  examination, the safe release and the live change.
- **Unresolved:** the revised official instructions. Until they are published, existing documentation and submission requirements stay. S3 to S6 in
  `REQUIREMENTS.md` are on hold, not deleted.

Work that exists: branch `sandbox-compatibility`, commit `539f42b`, local only and not merged.

## What this changes

| Item | Now |
|---|---|
| Step 5 of the Thursday plan (60 to 90 min) | Removed |
| Q9 and Q10 (sandbox limits and records) | No longer needed |
| Landlock on an unknown computer | No longer a risk: we run on this computer, where it works |
| Gateway model names and prices | No longer needed. Our own free models do all the work, so **their daily limits are the main constraint** |
| Cost of paid calls | Less urgent, because we use free models only. Still a requirement until the revised instructions say otherwise |

## Remaining work

Times are estimates. Basis: full suite 7.5 min, earlier rehearsals 20 to 49 min. The review time is a guess.

| EAT | Step | Done when |
|---|---|---|
| 17:50 | Candidate with the five corrections goes to Codex | Commit and evidence handed over |
| 17:50 to 18:45 | Codex reviews. Meanwhile: prepare the rehearsal and draft the documents | PASS |
| 18:45 to 20:45 | Rehearsal with real models: build, examination, release, shift, live change. Two or three attempts | One full pass |
| 20:45 to 21:30 | Operator kill switch, approval limit per case; Codex looks at the money part | Tests pass, PASS |
| 21:30 to 22:00 | Contract check in pipeline mode, freeze | 9 of 9 |
| Friday 09:00 | The scenario opens | - |

**There is almost no slack.** One BLOCK from the review, or two failed rehearsals, uses it up. If time runs short, cut in this order: the cost of paid calls, mutation tests,
repeated runs of each check. Do not cut the review, the gate or the live change.

## Decision point at 18:00

The plan asked for one full pass with real models by 18:00. **Not met:** the rehearsal waits for the review. Proposal: move the decision to 20:45, after the first rehearsals.
A direct-answer fallback like the interim would score on outcomes but would not show R3, R5 and R8, and would have to be disclosed.

## Model limits

Stop rehearsals with at least half of the builder quota left. Gemini calls made after 11:00 EAT today still count when the scenario opens on Friday at 09:00.

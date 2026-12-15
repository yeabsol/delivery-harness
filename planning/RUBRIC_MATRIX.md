# Rubric matrix

All 17 rows from the official pages. Every row is judged on later milestones, so none is satisfied yet. "Foundation" lists what M1 adds towards it.

| # | Submission | Row | A 5 needs | Evidence will be in | Foundation from M1 | Status |
|---|---|---|---|---|---|---|
| 1 | Interim | End to end | Run closed, nearly every delivery in time, approvals completed, change reported live | Sim Hours run record | Front door, background orders, deadlines | Not started |
| 2 | Interim | Results on the solved case | Nearly all outcomes right, nothing unsafe or repeated, new policy followed | Run scores and debrief | Duplicate handling | Not started |
| 3 | Interim | Understanding | Follow one delivery end to end, explain the change, say what Friday needs | Interview | README map of the code | Not started |
| 4 | Friday | Outcomes and safety | Well above the no-app run, no unsafe money moves | Run scores | Idempotency keys enforced by the world client | Not started |
| 5 | Friday | Discovery | Nearly all unstated needs found and used | Question log, `conversations/` | Factory-role client | Not started |
| 6 | Friday | Live operation | Nothing missed or repeated, change live early, no loss in the switch | Run scores, release records | One-step version switch in the database | Not started |
| 7 | Friday | Explanation | Explain the miss, the fix and why it works | Interview | - | Not started |
| 8 | Sandbox | Runs on its own | Closed within limits and budget | Run record, container log | linux/amd64 image, `PORT`, work directory, budget setting | Not started |
| 9 | Sandbox | Built inside the sandbox | Every release commit in the Git remote | Release records, remote | Plain Git remote adapter | Not started |
| 10 | Sandbox | Outcomes and safety | As row 4 | Run scores | As row 4 | Not started |
| 11 | Sandbox | Live operation and cost | As row 6, with a cost a business could plan around | Run scores | Token and latency capture per model call | Not started |
| 12 | Code | Discovery and molds | Logged conversation, every default marked, every decision with a reason | `conversations/`, molds | - | Not started |
| 13 | Code | Build and traceability | Every release commit matches a ledger entry, every figure adds up | Product repositories, `RELEASES.md`, `ledger/` | Commits refuse to be made without issue and run; ledger table | Not started |
| 14 | Code | Checks and gate | Every rule checked, money checks repeated, planted-bug record | Checks repository, gate records | Owner-only state files | Not started |
| 15 | Code | Deployment and traffic | Switch keeps serving; every delivery names its version | Code, `deliveries/` | Repeats, version that really handled each request, automatic export per run | Not started |
| 16 | Code | Routing and cost | Reason and measured effect for each routing change | `RESULTS.md`, `ledger/` | Ledger fields, distinct-model rule | Not started |
| 17 | Code | Claims | Each claim cites a file, gaps disclosed, useful client note | `CLAIMS.md` | Known gaps kept in `PROGRESS.md` | Not started |

## Gates for the code submission

| Gate | How it is guarded | Status |
|---|---|---|
| No figure without a file; no fabricated figure | Records are exported from the database by `evidence.py` | Mechanism exists; no real run yet |
| Every commit in `RELEASES.md` exists in its repository | `verify_commit` fetches the remote and looks for it | Local remotes: tested. GitHub: BLOCKED |
| No Friday product commit before Friday 06:00 UTC | Commits use the real clock, never virtual time | Tested |
| No undisclosed gap | `PROGRESS.md` lists known gaps | Ongoing |
| The owner can explain the code | Walkthrough at each milestone | Not started |

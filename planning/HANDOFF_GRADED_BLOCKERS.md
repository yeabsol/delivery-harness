# The five blockers of a graded run

Thursday 17 December 2026. Branch `graded-blockers`, made from `8d53235`. Codex gave `8d53235` PASS WITH NOTES for Rehearsal M and named these blockers for a graded run. They reached us
through the coordinator; no script for them has arrived. **The graded run stays blocked until Codex has reviewed the corrections.** Rehearsal M uses `8d53235` unchanged.

| # | Blocker | Required | Status |
|---|---|---|---|
| 1 | A service with the required field `target` allowed a refund for loan B from an event that names loan A | Match identifiers across services. Hold mismatches and records that nothing connects to the event | Open |
| 2 | Another channel could authorise a payment | Enforce the client's channel and approver | Open |
| 3 | A refund service in cents and an approval service in dollars got the same 18000, although the text said 180.00 USD | Check and convert the units of both services | Open |
| 4 | `{"reset": true, "data": false}` and a bare `503` counted as a successful reset | Reject them | Open |
| 5 | A model request that had its place in the quota left after the operator's stop, while the client was starting | Ask for the stop when the request leaves | Open |

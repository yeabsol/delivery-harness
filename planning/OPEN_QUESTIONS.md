# Open questions

Numbers Q1 to Q12 match section 3 of [PLAN.md](PLAN.md). Nothing here may be treated as a confirmed fact.

## For the tutors or Sim Hours

| # | Question | What the harness does meanwhile | Needed by |
|---|---|---|---|
| Q11 | Answered 15 Dec: a retry keeps its `webhook-id`. | Returns the first result: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md) | - |
| Q12 | Partly answered 15 Dec: the contract is published and Halden Trail is open. Still open: will Wednesday's deadline move? | Plans for Wednesday. | Now |
| Q13 | Settled 15 Dec: every request is signed. Handshake calls may share an id or not; both work. | Applies the first-result rule to tool calls only. | - |
| Q24 | Answered 15 Dec for calls: `tool` and `args`, from the relay's own `tools/list`. Still open: what does a `probe`'s `request` contain, and what must `status` and `body` say? | Refuses probes with a code: [RELAY.md](RELAY.md) | Before an app is served (M2) |
| Q25 | How long may the first build take in real time? The help page "Play" says the run's Phase card shows the real deadline, if there is one. | Nothing yet. M2 needs a build that fits. | Read it when the first practice run opens |
| Q26 | Does `halden-trail` started from the practice library leave the assignment's attempts untouched? The help pages suggest so. | Starts no Halden run | Before the first Halden run |
| Q14 | Answered 15 Dec: the secret is shown once at registration, before the health check. | Reads the secret from a file at each request. | - |
| Q15 | Answered 15 Dec: the contract is published. The world's exact tool schemas are read at run time. | Follows it: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md) | - |
| Q16 | Answered 16 Dec: Check contract accepts `rejected` when no release is live. | `rejected`, without `served_by_version` | - |
| Q17 | How does the world report an outage: HTTP 503, or an error inside the tool result? | Handles both. | First practice call |
| Q18 | Answered 15 Dec: Sim Hours supplies no models for the hosted Halden and Friday runs. | Uses our own keys. A `model_gateway` in an order is still accepted and its key stored safely. | - |
| Q23 | Which submission pages accept attached files? The interim and Friday pages say there is nothing to upload. | Files are prepared for every submission. | Before the interim |
| Q21 | Partly answered 15 Dec: `deliver` does not name its run, and an endpoint has at most one open run. Still open: may one product appear in two runs? | Uses the run whose release was live on arrival. | First practice run |
| Q22 | Partly answered 15 Dec: every changing service call takes an `idempotency_key`, and `practice_reset` is a control operation. Still open: are reads marked, which live response confirms completion of `practice_reset`, and how may an uncertain reset be retried? | Calls without a key field require read-only evidence. `practice_reset` is treated as repeatable. | Before the first practice reset |
| Q9 | **Closed 17 Dec: no sandbox will be provided (D39).** Was: opening time, attempts, limits, models, and whether several Linux users are allowed | Image runs as one unprivileged user. | Thursday 12:00 |
| Q10 | **Closed 17 Dec (D39).** Was: sandbox records: several repositories, issues on a plain Git remote, and getting logs back | Keeps issues as files on a separate `issues` branch. | Thursday 12:00 |
| Q27 | What are the revised final submission instructions, now that there is no sandbox? "Similar to the interim" does not say what must be handed in. | Keeps all existing requirements. | Friday |

## Graded-release blocker

**BLOCKED — transaction ownership (Rehearsal N, N3).** An interpreted identifier is not proof of ownership. The authorized
specialist workflow must verify that a proposed payment's target is independently corroborated by the trusted event or an
authoritative service record. Conflicting, missing or ambiguous ownership must hold the action, including across retries and
version changes. No specialist sign-off exists for this candidate. Evidence: `306a1f7:evidence/rehearsal-n/README.md`.

## For the owner

| # | Question | Needed for |
|---|---|---|
| Q6 | Answered, and confirmed as sufficient on 15 Dec: machine account `yeabsol-harness`, token limited to `repo`, expires 14 Jan 2027 | - |
| Q3 | Answered 15 Dec: keys work, and the Gemini project is on the free tier with no billing account | - |
| Q19 | Done 15 Dec: the Relay endpoint `yeabsol-factory-relay` is registered and Check health passed | - |
| Q7 | Must repositories be public? (also for the tutors) | M4 |
| Q8 | Working hours and interview times | M4 |
| Q20 | Answered 16 Dec: commits keep their present author. | - |

# Open questions

Numbers Q1 to Q12 match section 3 of [PLAN.md](PLAN.md). Nothing here may be treated as a confirmed fact.

## For the tutors or Sim Hours

| # | Question | What the harness does meanwhile | Needed by |
|---|---|---|---|
| Q11 | Answered 15 Dec: a retry keeps its `webhook-id`. | Returns the first result: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md) | - |
| Q12 | Partly answered 15 Dec: the contract is published and Halden Trail is open. Still open: will Wednesday's deadline move? | Plans for Wednesday. | Now |
| Q13 | Settled 15 Dec: every request is signed. Handshake calls may share an id or not; both work. | Applies the first-result rule to tool calls only. | - |
| Q24 | **Which fields of a relay `call` item hold the tool name and its inputs?** What should a `probe` be answered with? | Refuses every call until a layout is proven: [RELAY.md](RELAY.md). The saved official pages do not show it: [INDEX.md](../references/INDEX.md). | **Before Check contract and any run** |
| Q25 | How long may the first build take in real time? The help page "Play" says the run's Phase card shows the real deadline, if there is one. | Nothing yet. M2 needs a build that fits. | Read it when the first practice run opens |
| Q26 | Does `halden-trail` started from the practice library leave the assignment's attempts untouched? The help pages suggest so. | Starts no Halden run | Before the first Halden run |
| Q14 | Answered 15 Dec: the secret is shown once at registration, before the health check. | Reads the secret from a file at each request. | - |
| Q15 | Answered 15 Dec: the contract is published. The world's exact tool schemas are read at run time. | Follows it: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md) | - |
| Q16 | What should `deliver` answer for a product with no live release? | `rejected`, with `served_by_version` empty. | Before the contract check |
| Q17 | How does the world report an outage: HTTP 503, or an error inside the tool result? | Handles both. | First practice call |
| Q18 | Answered 15 Dec: Sim Hours supplies no models for the hosted Halden and Friday runs. | Uses our own keys. A `model_gateway` in an order is still accepted and its key stored safely. | - |
| Q23 | Which submission pages accept attached files? The interim and Friday pages say there is nothing to upload. | Files are prepared for every submission. | Before the interim |
| Q21 | Partly answered 15 Dec: `deliver` does not name its run, and an endpoint has at most one open run. Still open: may one product appear in two runs? | Uses the run whose release was live on arrival. | First practice run |
| Q22 | Partly answered 15 Dec: every changing service call takes an `idempotency_key`, and `practice_reset` is a control operation. Still open: are reads marked, and how may an uncertain `practice_reset` be retried? | Calls without a key field require read-only evidence. `practice_reset` is treated as repeatable. | Before the first practice reset |
| Q9 | Sandbox: opening time, attempts, limits, models, and whether several Linux users are allowed | Image runs as one unprivileged user. | Thursday 12:00 |
| Q10 | Sandbox records: several repositories, issues on a plain Git remote, and getting logs back | Keeps issues as files on a separate `issues` branch. | Thursday 12:00 |

## For the owner

| # | Question | Needed for |
|---|---|---|
| Q6 | Answered, and confirmed as sufficient on 15 Dec: machine account `yeabsol-harness`, token limited to `repo`, expires 14 Jan 2027 | - |
| Q3 | Answered 15 Dec: keys work, and the Gemini project is on the free tier with no billing account | - |
| Q19 | Register a **Relay** endpoint in Sim Hours, save its key, and press Check health once the harness is polling | Finishing M1 |
| Q7 | Must repositories be public? (also for the tutors) | M4 |
| Q8 | Working hours and interview times | M4 |
| Q20 | Which name and email should development commits carry? | Before publishing the harness repository |

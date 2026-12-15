# Open questions

Numbers Q1 to Q12 match section 3 of [PLAN.md](PLAN.md). Nothing here may be treated as a confirmed fact.

## For the tutors or Sim Hours

| # | Question | What the harness does meanwhile | Needed by |
|---|---|---|---|
| Q11 | When a missed delivery is retried, does it get a new `webhook-id`? | Refuses a repeated id with 409, as instructed. **If Sim Hours reuses the id, its valid retry is refused.** Every refusal is counted in the `rejections` table, so the contract check will show it. | Before the contract check |
| Q12 | When will registration, the full contract and the contract check be released? Will Wednesday's deadline move? | Uses the local simulator. | Now |
| Q13 | Are the MCP handshake calls signed too, or only tool calls? Is each one given its own id? | Requires a signature with a new id on every HTTP request. | Before the contract check |
| Q14 | Is the registration secret shown before `describe` is first checked? | Reads the secret from a file at each request, so it can be added within seconds. | Registration |
| Q15 | What are the official JSON schemas, including `webhook_secret`, `inbound_url`, `inbound_secret` and the app's webhooks? | Keeps unknown fields, stores anything that looks like a secret separately, acts on none of them. | M2 design of live events |
| Q16 | What should `deliver` answer for a product with no live release? | `rejected`, with `served_by_version` empty. | Before the contract check |
| Q17 | How does the world report an outage: HTTP 503, or an error inside the tool result? | Handles both. | First practice call |
| Q18 | Answered 15 Dec: Sim Hours supplies no models for the hosted Halden and Friday runs. | Uses our own keys. A `model_gateway` in an order is still accepted and its key stored safely. | - |
| Q23 | Which submission pages accept attached files? The interim and Friday pages say there is nothing to upload. | Files are prepared for every submission. | Before the interim |
| Q21 | Do `deliver` calls name their run? May one product appear in two runs, and from which moment does a delivery belong to the second? | Uses the run whose release was live on arrival. | First practice run |
| Q22 | Does the world mark which services only read? Does every changing service really have an `idempotency_key` field? | Refuses a service that has no key field and is not known to be a read. | First practice call |
| Q9 | Sandbox: opening time, attempts, limits, models, and whether several Linux users are allowed | Image runs as one unprivileged user. | Thursday 12:00 |
| Q10 | Sandbox records: several repositories, issues on a plain Git remote, and getting logs back | Keeps issues as files on a separate `issues` branch. | Thursday 12:00 |

## For the owner

| # | Question | Needed for |
|---|---|---|
| Q6 | Answered, and confirmed as sufficient on 15 Dec: machine account `yeabsol-harness`, token limited to `repo`, expires 14 Jan 2027 | - |
| Q3 | Keys work. Still needed: confirm in Google AI Studio that the Gemini project is on the free tier with no billing | Staying free |
| Q19 | Open the fixed address's `/healthz` from another network, such as a phone on mobile data | Finishing M1 |
| Q7 | Must repositories be public? (also for the tutors) | M4 |
| Q8 | Working hours and interview times | M4 |
| Q20 | Which name and email should development commits carry? | Before publishing the harness repository |

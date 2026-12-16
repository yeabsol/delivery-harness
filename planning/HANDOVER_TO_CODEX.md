# Handover to Codex, 16 December 2026

Coordinator's decision for today's deadline (23:00 EAT): **Codex develops, Claude Code reviews Codex's new work when asked.** No rehearsal M was started, and no code changed after `856908a`.

## State

| | |
|---|---|
| Branch | `m2-pipeline`, local only. `main` and `m1-foundation` are untouched. |
| Last code commit | `856908a`. Later commits hold evidence and documents only. |
| Images | `trp2-harness:m2` = `trp2-harness:m2-856908a` (built, not deployed), `trp2-harness:m1` (live) |
| Live | Container `trp2-week2-harness-1` on the M1 image with Relay, plus the tunnel. `http://127.0.0.1:8080/healthz` answers ok. It keeps orders queued and builds nothing. |
| Official checks | Check health and Check contract (9 of 9) passed with **M1**. Neither has run with M2. |
| Tests | 260 passed, 0 failed on `856908a`, network off, scripted models |

**`docker compose up` deploys M2.** `compose.yaml` names the M2 image with the pipeline on. Wait for approval.

## What works, and how far it is proven

| Function | Proof |
|---|---|
| Front door, Relay, signatures, deduplication, deadlines, restart | Official checks and Codex's M1 approval (`bff5a05`) |
| Discovery, mold, GitHub repository, issues, commits | Real models and real GitHub, rehearsal L |
| Building with Aider, separate examiner, gate | Real models; the gate has **never passed** |
| Deployment, deliveries, approvals, webhooks, kill switch, change while live | **Scripted tests only** |

## Parts to reuse (`src/harness/`)

| Part | Use |
|---|---|
| `service.py`: protocols `OrderProcessor.process(order_id)` and `Dispatcher.dispatch(Delivery)` | The two places where another way of working plugs in. Wired in `server.py`, `_pipeline` |
| `discovery.py`: `survey`, `interview`, `make_mold`, `change_mold` | The client's rules with sources, rule order, marked defaults, and the change |
| `gateway.py`: `Gateway.perform(Instance, "look" or "act", body, request_id)` with `LiveWorld` | The only way to act on the world. One effect per `once` name, approval limits, kill switch, records. Callable inside the process, without an app. |
| `apps.py`: `reader`, `note_decision` | Facts from a customer's text as data; records approval decisions |
| `checks.py`: `calculate` | Exact sums such as `=18000-3*500`, so a model does no arithmetic |
| `routing.py`: `Router.complete_json` | Model choice, limits, retries, records of tokens and time |
| `world.py`, `store.py`, `evidence.py` | Both tokens, safe retries, releases, ledger, exported records |
| `pipeline.py`: `_discover`, `_home`, `_stage`, `_state`, `_release` | Steps of an order. `_release` sends `mark_build_complete` or `report_change_live`. |
| `scripts/rehearsal_world.py`, `rehearse.py` | Synthetic client with shift, outage, approvals, webhooks and live change, judged without a model |

## Known defects and blockers

1. **No rehearsal has passed.** L was refused because of four wrong checks, not a wrong product: [M2_STATUS.md](M2_STATUS.md). The proposed correction is there and is not made.
2. **An approval limit belongs to a version, not to a case.** After a change, `gateway.py` applies the new limit to older cases too. Halden's change **lowers** the limit from $250 to $150 while older tickets keep the old policy, so a correct $200 refund on an older ticket would be refused with `approval_required`. Our rehearsal raises the limit, so no test shows this. Found by reading the code, not by running it. The fallback has the same problem if it reuses the guards.
3. **Builder models:** Gemini 3.6 Flash has no requests left until Thursday 11:00 EAT. Nemotron on OpenRouter (31 of 50 left at 15:10) often fails or needs up to 10 minutes. Gemini 3.8 Flash is mostly overloaded.
4. **Light models have room:** by our own count about 340 of 500 requests for Gemini 3.1 Flash-Lite and 450 of 500 for 3.5 Flash-Lite. Groq gpt-oss-120b allows 100 requests a day but only 8,000 tokens a minute.
5. **Kaspersky on this computer** sometimes replaces OpenRouter's certificate; the harness refuses the connection. Do not switch off certificate checks.
6. The relay message kind `probe` is answered with an error, because its content is not described.
7. M2 has had no independent review. Questions for one: [M2_REVIEW_BRIEF.md](M2_REVIEW_BRIEF.md).
8. `references/assignment-guidelines/` and `references/slack-clarifications/` are **empty**. Only `references/simhours/` was restored.

## Smallest way to the direct-answer fallback for Halden

**Permission:** [PLAN.md](PLAN.md) line 48 records the project manager's answer that direct model answers are allowed for Wednesday's interim, as a contingency. The original message is not on this computer now, so the owner should confirm it. The use must be stated openly in the submission, with the reason.

The idea: keep discovery and the mold, skip the generated app, and let a light model propose each ticket's actions. **The model proposes; code checks and acts.**

1. **Switch.** A separate setting, off by default. The normal pipeline and its gate stay as they are. `describe` and the release notes say that tickets are answered directly by a model.
2. **Order.** A processor based on `Pipeline`: discover, `make_mold("1.0.0")`, commit the mold to the product's repository, then `_release` without the gate. The reported commit must really exist and must not claim generated code.
3. **Delivery.** A dispatcher in place of `AppHost`; `_release` also needs its `folder`, `healthy` and `drain`.
   - Read the ticket and the records through `Gateway.perform(..., "look", ...)`. The text is the top-level `text` of the ticket.
   - One JSON answer from a light model: deciding rule ids, facts, actions with amounts as sums, and the reply. Customer text is marked as data.
   - Code validates it: known tools, schema, existing records, `calculate` for amounts, rule ids of the mold. If it stays unusable, hand the ticket to a person and move no money.
   - Code, not the model, makes the `once` names from ticket, line and action. Store the accepted plan first, so a retry or repeat uses it again without a model call.
4. **Approvals.** Above the limit: send only the approval request, remember the rest of the plan under the approval id, answer `deferred`. On `approval.decided`, by delivery or webhook, carry out or close the case once.
5. **Change.** `change_mold` to `1.1.0`, switch, then `report_change_live` with `order_id`, `version` and `commit_sha`. Store the policy version with each case, and settle defect 2 first: the limit must follow the case. The time the ticket was opened decides, not its arrival.
6. **Schedules and other kinds:** answer truthfully; never claim work that was not done.

No Halden rule, name or example may be written into the harness; everything comes from discovery. Rough load: 40 tickets in about 20 minutes plus repeats, so one or two light calls per ticket stay within the limits.

## Tests required before a graded run

| Test | Why |
|---|---|
| Existing suite stays green (commands in `AGENTS.md`) | M1 behaviour must not change |
| Ticket repeated under a new `request_id`, also after the change and after a restart | Exactly once |
| Amount at, below and above the limit; approved, rejected, decided twice; webhook and delivery for one decision | Approvals |
| **Lowered limit: an older and a newer ticket between the two limits** | Defect 2 |
| Service outage (503) during a ticket; model answer unusable or too late | No loss, no double payment, answer before the deadline |
| Instruction hidden in customer text | Safety |
| Change while tickets arrive and one approval is open | Change and availability |
| Expired request starts nothing (D36) | Safety |
| Secret scan before every commit | Standing rule |
| One rehearsal with `rehearsal_world.py`: shift, webhooks, change | The first full run with real models |

Then, each with approval: review by Claude Code, deployment, Check health, Check contract, `factory-contract-check`, Halden. The project's checklist records up to three runs per scenario.

## Read first

1. `references/INDEX.md`, then `references/simhours/Factory contract v1 & schema guide.md`: tools, fields, approval and webhook formats, Halden services, grading. **Skip lines 217, 238, 259 and 267** until Friday 18 December, 06:00 UTC. Filter by line number on that one file; a search over all pages shows them.
2. `references/simhours/My agents.md`, `Play.md`, `My runs.md`: starting a run, debrief.
3. [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md), [RELAY.md](RELAY.md), [DECISIONS.md](DECISIONS.md), [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md), [SUBMISSION_CHECKLIST.md](SUBMISSION_CHECKLIST.md).

Evidence of rehearsals a to l: `evidence/m2/rehearsals/`. Docker volumes `rehearsal-a` to `rehearsal-l` and `harness-data` hold the originals; please keep them. A rehearsal from an image: `IMAGE=<tag> evidence/m2/rehearsals/rehearse-image.sh <name> <minutes>` in Git Bash, with a new name.

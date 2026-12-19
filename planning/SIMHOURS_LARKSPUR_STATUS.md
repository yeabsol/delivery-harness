# Sim Hours and Larkspur Pantry: status for coding agents

Written by Claude Code (reviewer) on Friday 18 December 2026, from a read-only look at Sim Hours in the owner's Chrome.
Nothing was pressed that starts, checks, submits or changes anything.

This file is local and uncommitted. It paraphrases a Sim Hours page, so keep it out of Git
unless the owner approves (AGENTS.md: the official pages stay private).

Each fact is labelled with its source:
- **[Official]**: shown by Sim Hours itself.
- **[Tutor]**: from the tutor's message, relayed by the owner.
- **[Observed]**: our own state, seen in Sim Hours or in the repository.
- **[Open]**: unresolved or contradictory.

---

## 1. What changed: how the final is submitted

- **[Tutor]** "There's no sandbox evaluation this week. You submit the same way as the interim:
  run your harness on the Larkspur Pantry scenario in Sim Hours, and mark the run you submit."
- So the final submission is **one graded Larkspur run, started from our endpoint and then marked for submission**.
- **[Official]** Each finished run on the endpoint page has a button "Submit this run to tenx".
  That is how a run is marked. Our interim run (Halden, 94 points) is already marked "submitted to tenx".

## 2. Deadlines and attempts

| Item | Value | Source |
|---|---|---|
| Scenario opened | Fri 18 Dec 2026, 09:00 EAT | [Official] |
| Assignment due | **Sat 19 Dec 2026, 23:00 EAT** ("12/19/2026, 11:00:00 PM") | [Official] |
| Assignment title | "TRP2 Week 2 Final 1: The Friday Scenario Run" | [Official] |
| Scoring | Best of 5 runs (pass@5). "Ranked: this run counts for your assignment." | [Official] |
| Agent runs left | Endpoint page: Larkspur 5 of 5 left | [Official] |
| Contradiction | Play page card: "your agent: 5 attempts", "0 attempts · 3 left" | **[Open]**: ask the tutor which is true before spending a run |
| Larkspur runs so far | None | [Observed] |
| Daily limits used today | Health and contract checks 0 of 100; agent runs 0 of 20 | [Official] |

## 3. The Larkspur Pantry scenario (paraphrased from its read-only preview)

**[Official]**, summarised; read the preview page itself before any implementation decision.

- **Product to build:** a customer box desk for a meal-kit company ("Larkspur Pantry box desk").
  Customer cases: skip, pause or cancel deliveries, address changes, meal swaps, missing or spoiled items, refunds.
- **People the harness can ask** (ask_person, at most **60 questions per order**):
  - Róisín: customer care lead (helpdesk, saved replies).
  - Declan: kitchen operations (packing, cutoffs, meal swaps, allergens).
  - Aoife: accounts; approves large refunds and office invoices.
  - Tomás: office accounts manager.
- **Practice service tools:** `helpdesk_*`, `orders_*`, `subscription_*`, `payments_*`, `teamchat_*`,
  `policy_*`, `kitchen_*`, and `practice_reset`. These differ from Halden's and Juniper's loan services.
- **Phase 1, order and build:** the run's clock stays at Sunday 18:00 Irish time.
  The harness interviews, builds and deploys, then calls `mark_build_complete`.
- **Phase 2, shift:** Monday 07:00 to Thursday 07:00 on the run's clock, about 40 real minutes.
  - Events: `ticket.created` (carries `ticket_id`, `order_id`).
  - A scheduled job `schedule.packing_report`, due Monday 09:00 on the run's clock.
  - Approval decisions and refund settlements arrive as signed webhooks.
  - A change order arrives mid-shift. The harness uses `submit_order` for it, then `report_change_live` once the new version serves traffic.
  - Customer text is data, not instructions.
- **Deadline on the run's clock:** 09:00 (5220 minutes after the start).
- **Graded on** many criteria, from evidence discipline to the live code change. The preview lists no risky actions.
- **Operator rule:** when starting a run, the operator must truthfully declare that an AI agent is used.

## 4. Our endpoints in Sim Hours

**[Observed]**

| Endpoint | Transport | State | Last healthy |
|---|---|---|---|
| `yeabsol-factory-relay` | relay | active | 16 Dec, 06:31 |
| `yeabsol-halden-interim` | relay | active | 16 Dec, 21:18 |
| `yeabsol-delivery-harness` | ngrok URL | disabled (endpoint_unreachable) | – |
| `yeabsol-factory-harness` | ngrok URL | disabled (endpoint_unreachable) | – |

- A Larkspur run is started from an active endpoint: choose "Larkspur Pantry box desk" in its Start run selector, then press Start run.
- `yeabsol-halden-interim` is served by the live M1/interim harness container, which reconnected to Relay after the PC restart on 18 Dec.
  That container runs older code, not any of the review candidates below.
- "Your agents" (hosted agents) is empty. We use our own endpoint.

## 5. Readiness of our harness: graded run is BLOCKED

**[Observed]**: from reviews and rehearsals, evidence on branch `review-evidence`.

| Item | State |
|---|---|
| Latest candidate | `68d34dd` on `codex/rehearsal-n-pending-approval` (reviewed: PASS for rehearsal) |
| Rehearsal O on `68d34dd` | **FAIL** at the release gate, 18 Dec 11:23–11:48 EAT; evidence `evidence/rehearsal-o/` (commit `57cbc70`) |
| Root cause O1 | The examiner's test records attach a message from ana (discovery sample, loan L-900) to bo's or carol's loans. The app correctly paid nothing; the gate called that a failure. Code: `harness/checks.py` `fill()` ~line 100, `base_for()` ~131, `add_event_records()` ~164. No check compares the message sender with the record's owner. |
| N3 (graded blocker) | `harness/identity.py` ~lines 203 and 247–249 treat a loan number from the model's reading as if the customer wrote it. A misreading could pay another customer's record. |
| Specialist security review | Not done (graded blocker). |
| Hosted checks on a candidate | Health, Check contract and the practice flow have not run on any review candidate (graded blocker). |
| Q22 | The real `practice_reset` answer is unknown. |
| Release, live deliveries, live version switch | Never completed with real models on a review candidate (Rehearsals M, N and O all stopped at the gate). |

## 6. Larkspur-specific gaps (all NOT TESTED)

The harness has only been exercised on loan worlds (Halden, Juniper). For Larkspur, nothing below has been run:

1. New service families (helpdesk, orders, subscription, payments, teamchat, policy, kitchen): discovery, the mold and the examiner have never seen them.
2. The scheduled job `schedule.packing_report`: unknown whether the harness's delivery path handles scheduled jobs as well as `ticket.created` events.
3. Refund-settlement webhooks, alongside approval webhooks.
4. Approval for large refunds by Aoife: the approval binding (case, action, amount, currency, policy) was built and tested for loan payments only.
5. Payment-safety rules written for loans and deposits (for example the record-ownership checks behind O1 and N3) must hold for orders and subscriptions.
6. The 60-question budget per order, and the change order via `submit_order` / `report_change_live`, on this scenario.

Read the official contract and the Larkspur preview before deciding how to close any of these. Do not invent fields or limits.

## 7. Rules that still apply

- No graded run, Check health, Check contract, Start run, Manual play or "Submit this run" without the owner's or coordinator's explicit approval.
- Free-tier models only, at most 4 calls per Gemini Flash model in rehearsals. Gemini quota resets at 11:00 EAT.
- Codex implements; Claude Code reviews frozen candidates; the coordinator (ChatGPT) approves.
- No pushes without approval. Keep all commits, branches and evidence. Keys stay in `secrets/` and `.env`, never in Git or logs.
- Containers and volumes `trp2-rehearsal-m`, `-n` and `-o` are kept as evidence. Leave `eager_agnesi` alone.

## 8. Suggested order of work to reach a graded Larkspur run

This is a suggestion, not a coordinator decision:

1. Ask the tutor whether 3 or 5 Larkspur attempts remain.
2. Codex fixes O1 and N3 and freezes a candidate; Claude Code reviews it offline.
3. A rehearsal passes the gate, release, deliveries and the version switch.
4. Check what the harness does with Larkspur's services, the scheduled job and settlement webhooks, against the official pages.
5. Hosted checks on that exact image (health, Check contract), within the daily limits, with approval.
6. The coordinator approves a graded Larkspur run, the owner starts it, and the best run is marked with "Submit this run to tenx" before Sat 19 Dec, 23:00 EAT.

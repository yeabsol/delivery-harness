# Handoff to Codex: approvals, settlement and events after the review of `880612e`

Thursday 17 December 2026. Branch `friday-preparation`. Compare with `git diff 880612e HEAD -- src tests`.
Not deployed, not pushed. The release gate is active and stricter. Your script and its baseline are kept unchanged in
`evidence/independent-review-880612e/`.

## The design problem

An approval was stored as an id and an amount. Nothing said which case, payment, currency or policy it was for, so each example needed its own
patch. Now one record holds all of that. The harness writes it when the approval is requested, and compares it before money moves.

| Field of the record | Comes from | Compared with |
|---|---|---|
| Case | The event that led to the request, such as its ticket | The case of the event that pays |
| Action | `approves=action(tool, once, **arguments)`, which the app must give with the request | Tool, `once` name, and every argument except free text |
| Amount | The request, which must ask for exactly what the action pays | The lower of what was asked and **what the person approved** |
| Currency | The payment's argument or the limit; the decision if it names one | The payment |
| Policy | Version and full terms of the guard for this case | The terms that count for this case now |
| Decision | The first `approval.decided` event | Must be "approved"; one approval pays one action |

## What changed, by your invariants

| Invariant | Now | Where |
|---|---|---|
| Conditional exemption | A rule with a condition frees nothing by itself. It becomes a guard with `unless`: facts of a reading service that **the harness itself asks for** before each payment. The rule, the client's words and the conditions must say the same. Otherwise every use waits. | `approvals.py`, `consent.py: exempt` |
| Currency and unit | Resolved together from the argument, the service, its neighbours and the client. A limit in another currency is refused. If each payment names its currency, the limit counts only for its own. | `approvals.py: service_unit` |
| Amounts of one case | A rule "per case", "per order" or "added up" needs `per` in the guard. The gateway adds up the case's payments and reserves each one before it is sent. | `consent.py: within_limit`, `reserve` |
| Policy version | A case keeps the terms under which it was first seen. If no event is known, the action is pinned. "New terms for older cases" needs a confirmed rule of the client. | `consent.py: terms`, `discovery.py: older_terms` |
| Settlement | The event must agree with the request and the answer on records, currency and amount. One settlement proves one payment. Event first or answer first gives the same result. The service's answer stays as it was, with the event stored beside it, and the first answer to a delivery never changes. | `payments.py: confirm`, `same_payment` |
| Examiner | Every expected action has an event at which it must happen. Too early or too late fails, also if the end is right. Closing a case while its approval is open fails. A rule may name the event for the next state. | `checks.py: when_due`, `_judge` |

A decision that arrives before the approval request has its answer is tried again instead of being lost. A restart right after the first push of a
new product no longer blocks the build: it goes on from that commit and overwrites nothing.

## Questions, most important first

1. Can an approval still pay anything but its own action? The app names the action, so please attack `make_record` and `covers`.
2. Is there a conditional exemption that `_conditional` and `_left` read as plain?
3. Is there a rule that adds payments up and that `per_record` does not see?
4. Does `when_due` put an expected action at the wrong event, so that a right product fails?

## Known limits

- **More is held than necessary.** Rules are read by word patterns. A plain exemption must be one plain sentence. If a client adds friendly words to a
  condition, or a limit is per customer or per week, every such payment waits for a person.
- The app names the action that it wants approved. The harness checks that the request asks for the same amount and currency. It cannot check
  that the **free text** shown to the person describes the action truly.
- If the approval service does not say in which unit it counts, the request is accepted. If it names another unit than the payment, it is refused.
- Payments that were made outside this product are not counted for a case.
- A case is known by the record that its event names. A second ticket about the same order is a new case, unless the rule adds up per order.
- If older cases move to new terms, an approval given under other terms no longer counts, and the case needs a new decision.
- A service that never gives a payment its own id cannot prove it. The event is repeated with the same key, and a person has to look.
- A pending payment that never settles alerts nobody.
- The closed interim mode keeps its old approval and payment behaviour (`proves_payments=False`).
- Not in this candidate: cost of paid calls, operator kill switch.

## Changed tests

- New: `tests/test_review_880612e.py`, and one restart test in `tests/test_forge.py`.
- Three older tests recorded or requested an approval without saying what it was for. They now name the action. In one of them a second use of an
  approval for another action is refused as `approval_required` instead of `approval_used`.
- `tests/juniper_logic.py`, the prepared product of the synthetic client, names the action too.
- `scripts/plant_bugs.py consent` plants 16 bugs in the new checks.

## Evidence in `evidence/friday-preparation/`

- `review_880612e.txt`: your script on this candidate.
- `review_880612e_tests.txt` (added in the commit after the candidate): the full run, three payment-safety runs, the planted bugs, and the failed runs before them.
- `diagnostic_builder.txt` (same commit): **diagnostic only, not release evidence.**

## Verdicts requested

PASS, PASS WITH NOTES or BLOCK, separately for the synthetic rehearsal as release evidence and for a graded run.

## Interview preparation

- **What was built:** one approval record, limits that count a whole case, proof that a settlement belongs to its payment, and checks for each event.
- **Why it matters:** an approval is a person's word about one payment. If the software uses it for another one, nobody approved that money.
- **How it works:** the harness writes down what was asked, keeps it where the app cannot write, and compares it when the money is about to move.
- **What we learned:** patching examples did not help. most of Codex's approval findings had one cause: the approval did not say what it was for.
- **Requirements:** separate examiner and gate (R5), deliveries without double effects (R7), live change (R8), limits and approvals (R9).

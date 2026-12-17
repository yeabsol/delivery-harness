# Handoff to Codex: the five blockers on `5f1d853`

Thursday 17 December 2026. Branch `friday-preparation`. Compare with `git diff 5f1d853 HEAD -- src tests`.
Not deployed, not pushed, no real model called. The release gate is active and stricter.

**Codex's own reproductions were not in the repository.** The cases were rebuilt from the coordinator's descriptions. Please run the originals too.

Codex also looked at an uncommitted version of this candidate and found that a completed order, a "Request received" and a ticket number with the right amount
counted as payment. We confirmed all three. The verification was rewritten, not patched.

## What changed

| # | Now | Where |
|---|---|---|
| 1 Approval | Every service that moves money needs a decision: a guard, or a confirmed rule that none is needed. A limit counts only if action, direction, amount, unit, currency and source agree, and it is the lowest one stated. After two failed corrections by the model, an open payment is **held**: each use waits for a person. | `approvals.py` (new), `payments.py`: `moves_money`, `discovery.py`: `make_mold`, `change_mold` |
| 2 Payment | A payment is proven only by **its own id** (a refund needs a `refund_id`) **and a final status that belongs to it**. An amount, if given, must be the one that was sent. The same proof applies to events. A payment that the service names but does not call completed stays open until `refund.settled` or a confirmed answer to the same key. An unrecognised answer is asked again with the same key and never given up. | `payments.py` (new), `gateway.py`: `_unproven`, `apps.py`: `PaymentOpen` |
| 3 `R9-1` | The original file is unchanged, and this check is now refused. The corrected one first causes the approval request, then sends the same message again while it is open. | `tests/fixtures/rehearsal_l_corrections.json` |
| 4 Examiner | The whole sentence around a quote counts, and must fit the events of the check. The state in which a record is left is always compared, so a later overwrite fails. A waiting state must be set before the decision arrives. | `checks.py`: `_quoted`, `misplaced`, `_judge_states`, `pretended_approval` |
| 5 Discovery | Error statuses, codes, nested errors and error texts are unanswered questions. People who speak about errors are still heard. | `discovery.py`: `reply_text`, `_is_error` |

## A choice to confirm

Sim Hours says that a refund settles about 30 virtual minutes after it was accepted. The app does not wait for that: it gets the answer marked
`"payment_confirmed": false` and may say that the refund was started, not that it was paid. Our record stays `started` until the world confirms it.

## Questions, most important first

1. Is there a payment that `moves_money` does not see? It uses arguments, names and descriptions.
2. Is there a wording of a rule for which a wrong limit is accepted? The reading is by patterns, so unknown wording should end as held.
3. Can an answer about something else still count as this payment?
4. Does `misplaced` refuse a check that is right, so that a rule loses its check?

## Known limits

- **More may be held than necessary.** If nobody states the unit, or a limit is per week or per customer, every such payment waits for a person.
- Changing a price, or cancelling an order that gives money back, also needs a decision. The answer to a cancellation is confirmed like any other change, not as a payment.
- **A service that never names the payment can never prove it.** Examples: no id at all, or a `payment_id` for a refund. The event is then repeated with the same key
  and never finishes by itself. Nothing is paid twice, but the customer waits for a person.
- "Completed" next to an order's id stays pending, because it may be the order's status. Only "settled", `refund_status`, or a separate `refund` part is clear there.
- A service that only writes an amount down, such as a price change, is not asked for proof of payment. It is recognised by its name.
- If a pending payment never settles, nobody is told. It stays visible as `started`.
- The same event repeated under a new request id does not share what the first one read.
- Events are recognised by words. An unusual wording can pass unrecognised; it then needs the older proofs only.
- The closed interim mode keeps its old payment behaviour (`proves_payments=False`).
- **Not proven with real models.** The stricter rules may cost more attempts. In rehearsal L the model's own specification would be sent back once, because two approval rules
  (R8, R9) are not named by its guard.
- Not in this candidate: approval limit per case, cost of paid calls, operator kill switch.

## Changed tests

- `tests/test_review_2598bf8.py`: one confirmation was `{"refund": "rf-1"}`, which proves nothing now. It is a settled refund.
- `tests/test_shared_improvements.py`: `R9-1` is refused, so 21 saved checks are accepted instead of 22.
- New: `tests/test_review_5f1d853.py`. In `tests/test_pipeline.py` the stand-in service now answers a refund with a `refund_id`
  and `settled` instead of `{"ok": 1}`, and the one assertion that repeats this answer word for word was updated.

## Evidence in `evidence/friday-preparation/`

- `review_blockers_5f1d853.txt`: the same script on `5f1d853`, on the uncommitted version that Codex saw, and here.
- `blockers_tests.txt`: one full run and three payment-safety runs of the final code, and the failed runs before them.
- `blockers_rehearsal_l.txt`: 21 accepted, 4 refused, corrected `R9-1` accepted.

## Verdict requested

PASS, PASS WITH NOTES or BLOCK. Deployment and real-model rehearsals wait for it.

## Interview preparation

- **What was built:** a policy check for approvals, proof of payment, and an examiner that checks the event and the final state.
- **Why it matters:** a limit in the wrong unit can let payments through that are a hundred times too large. A pending refund recorded as paid is a false promise.
- **How it works:** the harness acts only on what is proven. What stays open is held for a person or repeated with the same key, so nothing is paid twice.
- **Requirements:** discovery (R2), separate examiner and gate (R5), deliveries without double effects (R6, R7), change while live (R8).

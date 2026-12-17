# Handoff to Codex: the four findings on `5878c6f`

Thursday 17 December 2026. Branch `service-examples`. Compare with `git diff 5878c6f HEAD -- src tests scripts`. Not deployed, not pushed.

**Your new scripts have not reached us.** There is no folder for `5878c6f` in either checkout and no new script on this computer that we could find. The cases were rebuilt from
the coordinator's description. Please run your originals on this candidate, and save them under `evidence/independent-review-5878c6f/`.

## What changed

| # | Now | Where |
|---|---|---|
| 1 Approval message | The whole text comes from the record that is compared again when the money moves. Every text of the app is left out, under any argument name. Nothing is shortened: if the text does not fit, if there is no text field, or if another id or amount in the request contradicts the action, the request is held. A request without a named action is refused. | `consent.py`: `shown`, `make_record` |
| 2 New payments on open cases | Each version also keeps which payments its policy lets through without an approval. For a case of an older version, a payment that its policy does not mention is refused with `not_in_policy`. It is allowed if the old policy names it, or if a confirmed rule moved open cases to the new policy. | `consent.py`: `allowed_before`; `gateway.py` |
| 3 Samples and completion | An error that comes as a normal answer is never a sample. Discovery has its own mark `complete`, set only after the interview, the samples and a successful reset. A service that cannot be reached, or a failed reset, leaves it open, and the work goes on there after a retry or restart. | `discovery.py`: `service_error`, `complete_samples`, `reset_practice`; `pipeline.py`: `_discover` |
| 4 Free models only | Paid models are never chosen, also not with a budget | `routing.py`: `candidates` |

## Questions

1. Is there an argument through which text of the app still reaches the person?
2. Is there an error answer that `service_error` takes for a record, or a record that it takes for an error?
3. Can a payment of a later version reach an older case in another way?

## Known limits

- **Paid models:** the budget is checked before a call. Several calls at once could pass it before the first one reports its price. So paid models stay off until a call reserves
  its highest price first. Gemini and Groq count as free because our accounts have no billing; the harness cannot check that.
- The text names the fields of the service as they are, such as `amount=18000`. The unit is shown only as a currency.
- A single word under a name that we do not know as text, such as `channel`, is passed on unchanged.
- Explanations inside the payment itself, such as a `note` to the customer, are not shown to the approver, because nothing confirms them.
- If the terms of an older version are unknown, a guarded payment waits for a person's approval, and any other payment is refused.
- If a reading service of the practice copy stays unreachable for five tries, the build fails instead of guessing.
- From the earlier handoffs, still true: unclear rules wait for a person; payments outside the product are not counted; a payment that never settles alerts nobody; a stop
  cannot take back a call that is already on its way.

## Changed expectations in older tests

The app's text no longer follows as a note. A request without a named action is refused instead of releasing nothing. Paid models are never asked, so four budget tests now
check that.

## Evidence in `evidence/friday-preparation/`

- `review_5878c6f.txt`: your two older scripts on this candidate.
- `review_5878c6f_tests.txt` (added in the commit after the candidate): full suite, payment runs, planted bugs.

## Verdicts requested

PASS, PASS WITH NOTES or BLOCK, first for Rehearsal M ([plan](REHEARSAL_M.md)), then for a graded run.

## Interview preparation

- **What was built:** approval messages that contain only verified facts, and a policy that stays with its case.
- **Why it matters:** a person can only agree to what the message says. A new kind of payment is a new decision for the client.
- **How it works:** message, approval and payment use one record. What is missing or contradictory stops the action instead of being guessed.
- **Requirements:** discovery (R1), live change (R8), guardrails (R9).

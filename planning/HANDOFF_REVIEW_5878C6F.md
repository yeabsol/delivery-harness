# Handoff to Codex: the four findings on `5878c6f`

Thursday 17 December 2026. Branch `service-examples`. Compare with `git diff 5878c6f HEAD -- src tests scripts`. Not deployed, not pushed.

Your scripts arrived while `f41468a` was being tested. They are in `evidence/independent-review-5878c6f/`, unchanged. Your probes of `f41468a` showed three more gaps,
which this candidate closes:

| Your probe | Now | Where |
|---|---|---|
| `verify-f41468a.py`: 18000 cents and 18000 dollars read the same | The text also says the money, such as `amount=18000 [= 180.00 USD]`. Discovery writes the unit into the guard. If nobody knows the unit, or the service contradicts it, the request is held. | `consent.py`: `money_facts`; `approvals.py`: `note_units` |
| `verify-f41468a.py`: an error with `trace_id` or `http_status` was a sample | Fields that only trace a call do not count. An answer is a record if it names itself, such as with a `refund_id`. | `discovery.py`: `service_error` |
| `f41468a-case-attribution.py`: the event of loan B paid for loan A | The payment must be for the record that the event names. If the event names none and an older case already had this record, a payment that its policy does not know waits for a person. | `consent.py`: `check_record` |

Two of your scripts now end with an exception, and that is the correction: `reproduce.py` and `verify-f41468a.py` stop at `WorldUnavailable`, because an unreachable service leaves
discovery open. So the paid-call probe at the end of `reproduce.py` is not reached; `test_no_paid_model_is_ever_asked_also_not_with_a_budget` covers it. `discovery-restart.py` ends because
the finished interview no longer ends discovery, and the script has no pipeline to go on with.

## Three findings on `33b42bf`

They came from the coordinator. No script for them had reached us, so the cases are ours: `tests/test_guardrails.py`.

| Finding | Status in `33b42bf` | Now | Where |
|---|---|---|---|
| Calls at the same time exceeded the quota of four | Open | A call takes its place in the database before it is sent, in one transaction with the look at the limits for the day, the minute and the run. A call that is cut off stays counted. Twelve calls at once: four are sent. | `store.py`: `reserve_model_call`; `routing.py`: `complete` |
| Discovery went on although the run was stopped | Open | Every call of discovery, every stage, and every attempt of the factory's client asks for the stop first. The run goes on where it was, after the operator resumes it. | `discovery.py`: `_call`; `pipeline.py`: `_may_go_on`; `world.py`: `_with_retry` |
| A reset with `http_status: 503` completed discovery | Corrected for that answer | Any sign of a failure counts, also inside the answer or next to `"reset": true` | `discovery.py`: `did_reset` |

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

- An empty answer to the reset counts as done, because the official guide does not describe the answer.
- The quota counts our own calls in one database. Calls by another harness on the same keys are not seen; the limit of four for the rehearsal leaves room for them.
- **Paid models:** the budget is checked before a call. Several calls at once could pass it before the first one reports its price. So paid models stay off until a call reserves
  its highest price first. Gemini and Groq count as free because our accounts have no billing; the harness cannot check that.
- A new message about an old loan counts as a new case, except for a kind of payment that the old policy does not know. Limits follow the case of the event.
- A person, such as a `member_id`, does not tie a new case to an old one.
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

- `review_f41468a.txt`: all your scripts on this candidate.
- `review_5878c6f_tests.txt`: the tests of `f41468a`.
- `review_f41468a_tests.txt` (added in the commit after the candidate): full suite, payment runs, planted bugs.

## Verdicts requested

PASS, PASS WITH NOTES or BLOCK, first for Rehearsal M ([plan](REHEARSAL_M.md)), then for a graded run.

## Interview preparation

- **What was built:** approval messages that contain only verified facts, and a policy that stays with its case.
- **Why it matters:** a person can only agree to what the message says. A new kind of payment is a new decision for the client.
- **How it works:** message, approval and payment use one record. What is missing or contradictory stops the action instead of being guessed.
- **Requirements:** discovery (R1), live change (R8), guardrails and quota (R9).

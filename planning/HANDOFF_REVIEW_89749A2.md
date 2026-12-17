# Handoff to Codex: corrections to `89749a2`, guardrails and service answers

Thursday 17 December 2026. Branch `service-examples`, made from `2f1e346`. It replaces `89749a2` as the candidate. Not deployed, not pushed.
It answers your four blockers: approval text and exact identifiers, original policy terms, conflicting amounts, and examiner timing. Your files are kept unchanged.

Compare: `git diff 2f1e346 HEAD -- src tests scripts`. The first commit has only the service answers. The second has the corrections and the guardrails.

## A. Your findings

| Finding | Now | Where |
|---|---|---|
| The approval text can mislead | The harness writes the first sentence from its own record: service, arguments, currency and case. The app's text follows as "Note". Our record keeps what was really shown. | `consent.py`: `shown` |
| The event of loan A asks for a payment to loan B | Refused, if the event and the action name the same kind of record with different values | `consent.py`: `make_record` |
| An identifier with spaces can change | Only arguments that explain something, such as `reason` or `note`, may be worded differently | `consent.py`: `FREE_TEXT`, `covers` |
| First payment after a policy switch | A version writes its terms down when it starts. If the terms of an older case are unknown, every payment of it waits for a person. | `consent.py`: `note_terms`, `terms`; `apps.py` |
| Contradicting refund amounts | Every amount that the answer gives for this payment must be the one that was sent. Totals of the order do not count. | `payments.py`: `_amounts_agree` |
| The rule names the event of the approval request | That event is used. If the wording leaves it open, the check must say the event itself. | `checks.py`: `_event_of_request` |

## B. Open part of R9

| Gap | Now | Where |
|---|---|---|
| Nobody could press the kill switch | `python -m harness.control stop RUN\|all REASON`, `resume`, `status`. The status also lists actions that were sent without a confirmed result. | `control.py` (new) |
| A stop during an approval check came too late | Checked again directly before the call is sent | `gateway.py` |
| The release ignored the switch | A stopped run does not go live and reports nothing | `pipeline.py`: `_release` |
| A stopped build failed for good, a stopped event was given up after five tries | Both are kept and go on after `resume`, with the same keys. Tries during a stop do not count. `order_status` says "Paused". | `routing.py`, `service.py`, `apps.py` |
| A paid call without a price counted as 0 dollars | No paid model without a budget. OpenRouter's stated cost is recorded. An unknown price stops the run. | `routing.py`, `models.py` |

## C. What a service answers

**Cause of the four failed diagnostic runs:** the app read `loans[0]`, but `loans_find` answers `{"loans": [...]}`. The service declares no answer schema, nobody had called
it on the practice copy, and the builder's notes did not say so. The model guessed.

| Now | Where |
|---|---|
| After the interview, the harness calls each reading service that has no real answer yet. No model is used. It takes only values from earlier real answers, makes at most 12 calls, and never calls a service that changes something. | `discovery.py`: `complete_samples` |
| The builder reads for each service what it declares, what its real answers had in common, or **NOT KNOWN**. For an unknown answer it must test each field and pass the case to a person. | `discovery.py`: `answers_text`; `builder.py` |
| The gate record lists services whose answer was never seen. The gate's decision is unchanged. | `pipeline.py` |

## Questions, most important first

1. Can the first sentence of an approval request be wrong, cut off or missing?
2. Is there an amount in an answer that speaks of this payment and that `_amounts_agree` does not see?
3. Can anything be sent after a stop, or before the terms of a version are written down?
4. Can `complete_samples` change something? It relies on the official rule that every changing call takes an `idempotency_key`, and on `read_only`.
5. Is it right that a build whose budget is used up waits for a person instead of failing?

## Known limits

- The app's own text still follows the harness's sentence, and can contradict it. If the approval service has no text field, nothing can be added. A very short
  length limit cuts the sentence.
- The event and the action are compared only if both name the same kind of record. If the event names only a message, the app decides which loan belongs to it.
- Products that were already live before this version have no stored terms for older cases. Their payments wait for a person.
- Services that change something are not tried, so their answers stay "NOT KNOWN" unless the interview tried them. The harness handles the answers to payments and
  approvals itself.
- A live change uses the service answers of the first build. A service that is new with the change is "NOT KNOWN".
- A stop cannot take back a call that is already on its way. After `resume`, a waiting event can take up to a minute until its next try.
- Other paid providers are not known to state a price, so their first paid call stops the run.
- From the last handoff, still true: rules are read by word patterns, so unclear wording waits for a person; payments outside the product are not counted; a payment that
  never settles alerts nobody.

## Evidence in `evidence/friday-preparation/`

- `review_89749a2.txt`: both of your scripts on this candidate.
- `review_89749a2_tests.txt` (added in the commit after the candidate): full suite, three payment-safety runs, planted bugs and earlier failures.
- `diagnostic_builder_2.txt`: **diagnostic only, not release evidence.**

## Verdicts requested

PASS, PASS WITH NOTES or BLOCK, separately for Rehearsal M ([plan](REHEARSAL_M.md)) and for a graded run.

## Interview preparation

- **What was built:** an approval text that the harness writes itself, a kill switch that an operator can press, and real service answers for the builder.
- **Why it matters:** a person can only approve what the person sees. A model fills a gap with a guess that looks like normal code.
- **How it works:** the sentence comes from the same record that is compared when the money moves. A stop is checked directly before each action. Facts about services
  come from the practice copy; what is unknown is called unknown.
- **Requirements:** discovery (R1), separate examiner and gate (R5), live change (R8), guardrails (R9).

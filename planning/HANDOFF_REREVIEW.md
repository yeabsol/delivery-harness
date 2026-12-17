# Handoff to Codex: corrections after the review of `2598bf8`

Thursday 17 December 2026. Branch `friday-preparation`. Compare with `git diff 2598bf8 HEAD -- src tests`.
Not deployed, not pushed, no real model called. The review itself was not in the repository, so the coordinator's six points are the specification.
Please do not rely on the statements below; they say where to look.

## The six defects

| # | Now | Where |
|---|---|---|
| 1 Approval | A rule that speaks of an approval needs a guard that names it, also when the rule is a default. The limit must be a number that a confirmed rule states. Otherwise it is `null`: every use waits for an approval. Without a service that can ask, the gateway never lets the action through. The gate checks this again before a release. | `mold.py`: `check_approvals`; `gateway.py`: `_approved`; `pipeline.py`: `_gate` |
| 2 Outcomes | A change is complete only after a confirmed success. Empty answers, inner errors without a clear code and odd error codes stay open as `started`, and the same key is sent again. A refusal that follows a lost answer does not erase the first attempt. Acknowledgements of control steps without data are a success. | `world.py`: `_opened`, `_fail`, `_with_retry`; `gateway.py`: `_act` |
| 3 Gate | A wrong answer status fails the run. The builder reads only that the status is wrong; the expected one stays in `private`. Several states of one record are also compared in their order. | `checks.py`: `Bench._judge` |
| 4 Validity | Full times are compared, whatever their time zone. A citation must come from a rule of the check, name the state and say that it comes first. A state is invalid only if the service's own answer schema excludes it. | `checks.py`: `_instant`, `_demands_first`, `closed_states` |
| 5 Evidence | Blank, broken and error replies are unanswered. Every cited question must exist and have a usable answer. Otherwise the topic is marked `NOT SETTLED` and reaches the mold, its open points and later changes. | `discovery.py`: `reply_text`, `topic_problem`, `make_mold`, `change_mold` |
| 6 Budget | Each question is counted on disk before it is sent (new table `questions_sent`). After a restart it stays counted and is not sent again; an answer that was already stored is used. | `store.py`: `reserve_question`; `discovery.py`: `_ask`, `_recover` |

## What changed in the results

- **Rehearsal L: 22 accepted, 3 refused.** Before it was 21 and 4. `R9-1` uses the state `waiting_on_approval`, which no sample shows. The service has no answer schema, so point 4 no longer allows refusing it. We still believe that this check is wrong: it can fail a correct product, and then the examiner has to correct it after the gate.
- Four tests that I wrote in `2598bf8` expected the rejected behaviour and were changed (`tests/test_shared_improvements.py`). No older test was edited.

## Questions, most important first

1. Can a rule demand an approval in words that `speaks_of_approval` does not recognise? It is a word list, not understanding.
2. Can any answer still count as a success without confirming the change? An unknown shape with data in it, such as `{"note": "x"}`, counts as one.
3. Can a correct sequence of states be refused, so that a rule loses its check?
4. Can a question leave the harness without being counted?

## Known limits

- An unconfirmed action is repeated with its key when the event comes again. Nobody is told actively, and there is no tool to settle it by hand.
- After a refusal that followed a lost answer, the same action name with another amount stays blocked. That is deliberate: it could pay twice.
- A quoted rule for a call other than a state change must exist in a rule of the check and not forbid something. Nothing proves more than that.
- `gateway.py` and the retry rules are shared with the closed interim delivery, so its future behaviour after a lost answer also becomes stricter. Its tests pass unedited.
- **Not proven with real models.** The stricter rules may cost more attempts.
- Not in this candidate: approval limit per case, cost of paid calls, operator kill switch.

## Evidence

- `evidence/friday-preparation/review_defects.txt`: each defect is present on `2598bf8` and fixed here, with the same script.
- `evidence/friday-preparation/rereview_tests.txt`: full suite, and three runs of the payment-safety checks.
- `evidence/friday-preparation/rereview_rehearsal_l.txt`: replay of rehearsal L. The result for `2598bf8` is kept in `rehearsal_l_checks.txt`.
- Regressions: `tests/test_review_2598bf8.py`.

## Verdict requested

PASS, PASS WITH NOTES or BLOCK. Deployment, money changes and real-model rehearsals wait for it.

## Interview preparation

- **What was built:** six corrections from an independent review, each with a test that shows the old fault.
- **Why it matters:** each fault let something uncertain count as certain: an approval nobody enforced, a payment nobody confirmed, a wrong answer that passed the gate, or an answer nobody gave.
- **How it works:** what is unclear stays open. Payments wait for a person, unconfirmed actions keep their key, and unsettled topics are marked in the specification.
- **Requirements:** discovery (R2), separate examiner and gate (R5), deliveries without double effects (R6, R7), change while live (R8).

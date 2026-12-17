# Handoff to Codex: shared-code improvements, first candidate

Thursday 17 December 2026. Branch `friday-preparation`, from `interim/halden-run2`. Compare with `git diff 59768a8 HEAD -- src tests`.
Not deployed, not pushed. No real model was called. Please do not rely on the statements below; they say where to look.

## What changed and why

| # | Change | Where | Why |
|---|---|---|---|
| 1 | The world client opens the live answer envelope. A failure inside it is never a success. | `world.py`: `_opened` | The pipeline could not read the live format that Run 1 showed |
| 2 | A temporary failure inside the envelope is retried with the same key | `world.py` | Same rule as for HTTP 503 |
| 3 | Live apps share one connection pool | `world.py`: `KeptOpen`, `apps.py` | Moved from the interim, not rewritten |
| 4 | People are found under `people` or `personas` | `discovery.py`: `people` | The live world says `personas` |
| 5 | People are interviewed side by side, one question at a time each. Questions on their way count towards the limit. | `discovery.py`: `_ask_all`, `_ask` | Interviews were too slow |
| 6 | A topic cannot rest only on a question that got no answer. Open topics reach the mold as marked defaults. | `discovery.py`: `interview`, `make_mold` | Discovery gaps in Run 3 |
| 7 | Checks that contradict the rules or each other are refused before the gate | `checks.py`: `impossible`, `two_final_states`, `invented_states`, `conflict` | Four such checks blocked rehearsal L |
| 8 | A check that is left out is saved with its reason in `refused-checks.json` | `pipeline.py`: `_examine` | Nothing disappears silently |
| 9 | After a change, old checks that the new limit makes impossible are written again | `pipeline.py`: `_change` | Otherwise a lowered limit blocks the gate |
| 10 | Records under their own ids (`{"L1": {...}}`) are compared like a list | `checks.py`: `_is_lookup` | The live order format |
| 11 | A handover names its rule and the fact that caused it | `builder.py` | The cause of TK-109 was lost |

Not changed: `verdict`, the release conditions, `gateway.py`, approval limits, idempotency keys, recipient checks, refund policy.

## Questions, most important first

1. **Is the gate weaker anywhere?** A check is refused only for a contradiction, and a rule without a check still stops the release. Can a correct check be refused, and its rule still count as tested by a weaker one?
2. **Can `_opened` report a failure as a success,** or hide that a payment may have happened?
3. **Is the interim unchanged?** It opts out with `open_envelope=False`. `tests/test_interim.py` was not edited.
4. **Can the builder learn anything about a check?** `refused-checks.json` is in the order's private folder.
5. **Can side-by-side questions pass the limit of 60,** or lose an answer?

## Known limits

- Only exactly equal situations count as the same: facts, records, events and days. Other contradictions still reach the gate.
- If the first of two contradicting checks is the wrong one, the examiner may have to correct the second one to agree. The gate then fails, and the examiner looks at the first one again.
- A quoted rule can still excuse a second final state. The quote must exist in a rule, but nothing proves that it fits.
- **Not proven with real models.** The examiner may fail to write a valid check in three tries. Then the rule has no check and the release stops.
- Not in this candidate, because they touch money: approval limit per case, cost of paid calls, operator kill switch.

## Evidence

- Full suite: 444 passed, 0 failed: `evidence/friday-preparation/tests.txt`. One earlier run today had 14 failures from this change; they were corrected in the code, and no existing test was edited.
- Rehearsal L's checks: `evidence/friday-preparation/rehearsal_l_checks.txt`. The four contradictory ones are refused, the other 21 accepted.
- `test_the_whole_way_works_with_the_answer_format_of_the_live_world`: discovery, build, gate, release, shift and live change, with scripted models. The same test **fails on `09bfd1f`**: no version goes live there.

## Verdict requested

PASS, PASS WITH NOTES or BLOCK. The money changes and the rehearsals with real models wait for it.

## Interview preparation

- **What was built:** the pipeline now understands the live world's answers, interviews people faster, and rejects tests that contradict each other.
- **Why it matters:** a wrong test blocks a correct product. Lowering the gate would hide that; checking the tests keeps the gate strict.
- **How it works:** plain code compares each new check with the rules and with the accepted checks. The examiner gets the reason and writes it again.
- **Requirements:** discovery (R2), separate examiner and gate (R5), deployment and deliveries (R6, R7), change while live (R8).

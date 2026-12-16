# M2 status after rehearsals K and L, 16 December 2026, 15:15 EAT

**M2 is not finished. No rehearsal has reached a release.** Nothing is deployed or pushed, and Codex has not reviewed M2. This page replaces the state in [M2_CHECKPOINT.md](M2_CHECKPOINT.md), which stays as a record.

## Rehearsals with real free models

Synthetic client, local Git remotes, no Sim Hours run. Logs and records: `evidence/m2/rehearsals/`. From h on, earlier recorded model answers were replayed for some stages to save quota.

| Run | Result | Why it ended |
|---|---|---|
| e | Stopped by me | Corrected checks were read wrongly (fixed) |
| f | FAIL | The computer's clock was 10 minutes wrong, so signed calls were refused |
| g | Stopped by me after two refusals, 10 failed checks | Yes/no facts arrived as the text "no", which counts as true (fixed) |
| h | FAIL, one rule without a check | The demand that every check of a rule be decided by it was too strict (relaxed to at least one) |
| i | FAIL after 4 corrections | Exact wording of messages was compared (fixed) |
| j | Stopped by me after three refusals, 3 failed checks | Wrong checks survived the second look (a second look now uses another examiner model) |
| **k** | **FAIL after 4 corrections**: 53 of 62 runs passed, the same 4 checks failed in all 5 rounds | Below |

## Rehearsal L: FAIL, stopped by me in the second correction

Combined rehearsal on GitHub with the frozen candidate `856908a`, image `trp2-harness:m2-856908a`, 14:21 to 15:10 EAT. Discovery, mold, plan, code and checks were all made by fresh model calls; 4 second looks at checks inside the run reused an answer from the same run.

| Stage | Result |
|---|---|
| Discovery (26 questions), mold (10 rules, 4 marked priority defaults) | PASS, fresh |
| Private synthetic repository, 4 issues, 4 commits, push under the machine account | PASS, fresh, on GitHub |
| Implementation and one correction | Done, fresh |
| Examination: every rule has a check (25) | Done, fresh |
| Gate | **REFUSED twice**: 10 failed checks, then 4 (54 of 65 runs passed) |
| Deployment, deliveries, approvals, webhooks, live change, release report | **NOT REACHED** |

**Why it could not pass.** The four checks left are wrong, shown without a model (`l_conflicts.txt`): `R10-1` expects a payment above the approval limit without an approval; `R9-1` forbids the approval request that six other checks require for the same case; `R8-1` and `R8-3` expect two final states of one message. No passing check has such a contradiction. I stopped the run because no product could satisfy all checks, and the builder models were answering with errors or after up to 10 minutes.

**The product looks right, but this releases nothing.** 12 hand-written cases, three ways each, no model (`l_diagnosis.txt`): 33 of 36 runs pass. The other case, a late return that was already partly refunded, is worded ambiguously in the synthetic handbook.

K's defects did not come back: facts were stated, the damage rule came first, and the report led from 10 failed checks to 4.

### Smallest correction (proposed, not made)

1. Refuse a check that expects an amount above a limit of the mold to be paid without the approval request, or two final values for one record.
2. Refuse two checks that demand opposite things for the same case; the examiner must settle it from the rules.
3. When a corrected check no longer tests its rule, write a new check for that rule instead of keeping the wrong one.

All three make the gate stricter about its own checks; none lets a product through that fails a check.

**Also found:** Kaspersky Endpoint Security on this computer sometimes replaces OpenRouter's certificate. The harness then refuses the connection, which is right. I saw this once directly; it probably explains today's other connection errors too. Nothing was changed.

## Why K failed

| Failed check | Cause |
|---|---|
| `R2-1`, `R2-2` | **Wrong check.** The examiner left out the fact "the member wants a refund". The product read it as no. With every yes/no fact stated, both pass on the same product (`k_confirm.py`, no model call). |
| `R4-3` | **Wrong product.** It tests "already refunded" before "damaged". The mold does not order these two rules, and the report to the builder did not say which rule the product had applied. The builder never touched that part in four corrections. |
| `R9-1` | **Doubtful check.** It demands a message to the member while the approval is still open. No rule says so. |

Builder conditions were poor: Gemini 3.6 Flash had used its 20 requests for the day, OpenRouter could not be reached from 13:28 to 13:33 EAT, and the last three corrections came from Gemini 3.5 Flash-Lite.

### Correction for K (made in `856908a`, checked offline against K's evidence: `k_offline_after_fix.txt`)

1. `checks.py`: refuse a check that leaves out a yes/no fact.
2. `pipeline.py`, `_report`: one entry per failure, with the product's own answer. That is its own behaviour, so nothing about the check becomes known.
3. `examiner.py`: while an approval is open, demand a message only if a rule says so.

Also made: every mold states the order of all its rules and marks the pairs that nobody settled.

## Tests

260 passed, 0 failed, network off, on `856908a`. They use scripted models, so they do not show that real models succeed. One earlier run today had 1 failure in the live-change test while the clock was wrong; it has passed since, and the cause was not confirmed.

## Open

- A passed rehearsal with build, shift and live change; then one on GitHub with a synthetic repository
- Rebuild `trp2-harness:m2` from the final source, Codex review, approval, deployment, Check contract on M2, `factory-contract-check`
- The official guide is back and was compared with the change path: the fields and the order of the calls match.

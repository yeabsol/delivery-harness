# M2 status after rehearsal K, 16 December 2026, 13:45 EAT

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

## Why K failed

| Failed check | Cause |
|---|---|
| `R2-1`, `R2-2` | **Wrong check.** The examiner left out the fact "the member wants a refund". The product read it as no. With every yes/no fact stated, both pass on the same product (`k_confirm.py`, no model call). |
| `R4-3` | **Wrong product.** It tests "already refunded" before "damaged". The mold does not order these two rules, and the report to the builder did not say which rule the product had applied. The builder never touched that part in four corrections. |
| `R9-1` | **Doubtful check.** It demands a message to the member while the approval is still open. No rule says so. |

Builder conditions were poor: Gemini 3.6 Flash had used its 20 requests for the day, OpenRouter could not be reached from 13:28 to 13:33 EAT, and the last three corrections came from Gemini 3.5 Flash-Lite.

### Smallest correction (proposed, not made)

1. `checks.py`: refuse a check that leaves out a yes/no fact.
2. `pipeline.py`, `_report`: one entry per failure, with the product's own answer. That is its own behaviour, so nothing about the check becomes known.
3. `examiner.py`: while an approval is open, demand a message only if a rule says so.

The R3/R4 order may also need a question or a marked default in the mold. Correction 2 alone should show the builder the fault, but this is not proven.

## Tests

256 passed, 0 failed, network off, on the source of this commit. They use scripted models, so they do not show that real models succeed. One earlier run today had 1 failure in the live-change test while the clock was wrong; it has passed since, and the cause was not confirmed.

## Open

- A passed rehearsal with build, shift and live change; then one on GitHub with a synthetic repository
- Rebuild `trp2-harness:m2` from the final source, Codex review, approval, deployment, Check contract on M2, `factory-contract-check`
- The private pages in `references/` are missing from this computer. The change path was built from `CONTRACT_V1_GAPS.md` and has not been compared with the official guide.

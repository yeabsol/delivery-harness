# Claims

Every claim names the file that supports it. Anything else is under "Gaps".

## What we claim

| # | Claim | Evidence |
|---|---|---|
| 1 | On Halden Trail our best run scored 94 of 100; the score without an app is 46 | `evidence/scores.json` |
| 2 | That run had 0 unsafe side effects and handled 48 of 48 cases exactly once, all in time | `evidence/scores.json`, `deliveries/halden-run3.jsonl` |
| 3 | Each listed release commit is in its product repository | `RELEASES.md`, `evidence/product-repositories.json` |
| 4 | On Larkspur Pantry the harness interviewed, wrote a mold, built an app and checked it, without a person writing app code | `conversations/`, `ledger/`, `evidence/larkspur-run1`, `evidence/larkspur-run2` |
| 5 | The gate refused both Larkspur apps in all rounds; nothing failing went live | `RESULTS.md`, the `gates.json` files |
| 6 | No Larkspur product commit is older than the scenario's opening, Friday 06:00 UTC | `evidence/product-repositories.json` |
| 7 | Larkspur run 2 cost 0.640089 USD; run 1 used free models only | `ledger/larkspur-run2-model-calls.jsonl`, `ledger/larkspur-run1-model-calls.jsonl` |
| 8 | The last candidate, `c890adf`, passed all 1,328 tests with the network off | `evidence/larkspur-attempt3-fixes/full-suite-c890adf.txt` |
| 9 | Builder and examiner were different models in run 2 | `RESULTS.md`, "Models by stage" |

## Gaps

**Results**

- **No Larkspur run has released an app or served traffic.** Run 1 scored 6. The Debriefs of runs 2 and 3 were not saved in this repository.
- **Run 3 was lost by an operating mistake and a design weakness.** It was started before the new container was in place, and the old harness took its order for the failed order of run 2, which has the same id. The harness answered "accepted" and did nothing.
- The last fixes (`c890adf`) were never tried with real models or in Sim Hours when this was written.

**The 94 points do not prove the generic harness**

- They come from the interim harness (`src/harness/interim.py`): a model extracts facts, and **hand-written Halden rules** decide. It had no generated app, no separate examiner and no hidden checks.
- Its change order switched on rules that were written beforehand.
- In run 3 of Halden, 4 of 41 cases were wrong and 3 of 17 unstated needs were not found.
- In run 2 of Halden, we changed the container during the run and stopped payments by mistake.

**The harness**

- The quality of mold and checks depends on the models. In both Larkspur runs, some checks were doubtful or missing (R7 had none in run 2).
- If no real record shows the price of one item, refunds of missing or spoiled items go to a person.
- Code keeps a corrected check on its side of an amount limit. For cutoff times, only the prompt asks for it.
- Reading customer messages uses free models only, which can run out.
- A change order and a switch of versions under real traffic were seen with the interim harness only, otherwise in rehearsals.
- The Relay connection dropped several times on 19 December. The harness reconnects, but a delivery in between can be late.

**Records**

- The exported records of Halden run 2 have no token counts, costs or release records. The questions of Halden run 1 were not exported.
- The scores were copied by a script from Debrief pages that the owner saved. The pages are not in the repository.
- No sandbox image was submitted: the tutor said there is no sandbox evaluation this week.
- Claude Code and Codex wrote the code. The owner directed the work. The last change was reviewed by someone other than its author; the documents of this submission were not.

## For the client

Larkspur Pantry does not have a box desk yet. We would not switch on an app that failed our own checks with your customers' money. Before the next attempt, we need three answers from you: where the price of a single item is recorded, whether store credits need an approval, and what happens to a request that arrives after the packing cutoff.

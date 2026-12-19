# Larkspur attempt 3 handoff

**Newest state: see the last update in this file.** The part before it describes the older candidate.

Candidate `f8086ea0f37a5f848b4af392b9681f799b76e3a1` on `codex/attempt-3`, directly based on `2ccc0edf2af16c574f444f43ad541ee2d5104a32`.

## Run 1 evidence and baseline

- **Observed.** Run 1 reported score 6 and released no app. The requested records were exported read-only from `trp2-larkspur-a1-data`, allowlisted, scanned for credential patterns and redacted before local writes. The archived logic matches the final gate commit’s Git blob. See [run 1 evidence](../evidence/larkspur-run1/).
- **Already in 2ccc0ed.** The harness tracked essential approval coverage, validated policy-based state expectations, told the examiner to correct unsupported prohibitions, normalized duplicate question wording before send, and backed off from provider errors. A review outage still counted the unreviewed result against the app. The examiner could fall back to Flash-Lite, while the interview could follow repeated answers and omit a person.
- **Official schemas and recorded client policy.** The approval, refund and credit tools all take integer `amount` in minor units, with no currency argument. The refund and credit schema example names pence and cents as examples of scale. R4 and its recorded answer establish EUR for refunds at or above EUR 300. The recorded R3 credit policy requires photo proof, but does not establish who approves credits or removes the approval requirement.

## Changes

- Interpret the generic pence/cents example as minor units without inferring GBP. Normalize currency field aliases, reject contradictory currency declarations and still require an approval to cover the payment in the same currency.
- Ask the examiner to remove unsupported prohibitions. On the final generation attempt, retain only supported event-specific prohibitions and require the remaining check to contain an expectation. Preserve supported subscription prohibitions and the explicit R6 `open` state. An unavailable independent review excludes that result from builder blame. The gate still refuses missing mandatory coverage.
- Use a suggested or role question for every discovered persona. Ask about service families and packing reports, skip repeated normalized wording, and stop each interview after two consecutive duplicate, empty or explicitly repetitive answers. Semantic equivalence of arbitrary paraphrases remains unverified.
- Prefer the stronger free examiner routes on separate providers. Existing retry and cooldown behavior handles overload and timeouts. Builder and examiner model families remain distinct.

## Offline verification

- **PASS — 120 focused tests.** [Output](../evidence/larkspur-run1/attempt3-focused.txt)
- **PARTIAL — single unfiltered run: 1,224 passed, 1 failed.** The failed routing test hard-coded a production builder fallback that is now reserved for examiner independence. Its generic overload assertions were retained using an explicit test route, and a separate test verifies examiner fallback from Groq to Gemini after a 503. Both passed in the six-test targeted follow-up. No production code changed after the full run and no second full run was performed. [Complete output](../evidence/larkspur-run1/attempt3-full.txt) · [Targeted follow-up](../evidence/larkspur-run1/attempt3-routing-final.txt)
- Full test image manifest `98 0c39a7acd6940b5dd2e93b0e2e16819dfde0d8667da717ab2bc3b9f2ec3a4297`. Frozen production source, replay script and dependency files match the full-suite image at `61 83cd4858c8a5d67ade36df817ce92e015f3bab3ac3afa404f4515c1887df19aa`. All tests and replay ran with Docker networking disabled.
- **BLOCK — replay gate.** Mold approval validation passed and the EUR refund approval guard was restored. Accepted checks by primary rule were R1 1, R2 3, R3 1, R4 4, R5 2, R6 3, R7 1 and R8 3. R4 includes one rejected-decision fixture derived from the recorded journey and rule. No rule or essential approval behavior was uncovered before review. The archived app failed 39 of 45 executions. The raw replay evaluates recorded checks without another model review, so it includes R5-2, which had an unavailable live review, and R6 checks missing `orders_get` fixtures. These cannot all be attributed to the app. [Replay output](../evidence/larkspur-run1/attempt3-replay.txt)

## Remaining verification

Fresh examiner generation and provider fallback on live traffic are **NOT TESTED**. Replay reconstructs the recorded refund guard, revalidates recorded examiner proposals and executes the archived candidate. It is not a live model replay. Resolve the credit approval policy from the client before permitting credit. A new candidate must still pass the gate. No push, deployment or graded attempt was performed.

# Update: Sat 19 December 2026, 17:30 EAT

Candidate `2907a2e5f360acd40bcbafae77fe0d9ea3e7a225` on `codex/attempt-3`, based on `2315ed50757c6c89b613828a78ed6bc6828d94cc`. Implemented by Claude Code, so it needs a review by someone else. Not pushed, not deployed, no Sim Hours action.

## Result

- **Gate: BLOCK.** Local rehearsal from the recorded run-1 discovery: [report](../evidence/larkspur-attempt3-rehearsal-2/report.json), [log](../evidence/larkspur-attempt3-rehearsal-2/progress.log).
- **Check generation: PARTIAL.** Every rule got checks that pass the harness's validation (23 in all), and the first gate found no rule without a check and no uncovered behaviour. At least two of them (R1-1, R1-2) are still wrong in content, see below.
- **App: FAIL.** After one fix round it passes 12 of 23 checks ([offline result](../evidence/larkspur-attempt3-rehearsal-2/offline-after-fix.txt)): R1 1/4, R2 0/3, R3 4/4, R4 2/3, R5 0/2, R6 0/1, R7 3/3, R8 2/3.
- **Full suite on this commit: PASS.** 1,245 passed in 15 minutes, network off ([output](../evidence/larkspur-attempt3-rehearsal-2/full-suite-2907a2e.txt)).

## Why R1, R3 and R5 had no valid check

- R1: the mold said "above 30000" where Aoife said "EUR 300.00 or more". It failed its proof, so every refund was held and correct small refunds were refused as checks. The client's own clause now sets the limit (29999). Her name is the only approver; "#accounts" no longer makes Tomás of Office accounts one.
- R3: the examiner kept leaving out the request or the decision, or gave the approval service a made-up answer. The harness now adds the steps that the mold demands, and the opposite decision. Each is validated as before.
- R5: the mold held skip, pause, cancel and swap for an approval that no rule asks for. Those guards become open points. Payment guards always stay.
- All: answers cut off by the model's thinking did not count as attempts, so valid checks were lost. They are now kept, but only if they show every approval behaviour that a refused proposal showed.
- Review blocker of `f8086ea` fixed: a failed check that nobody could review stays in the gate record as unreviewed and blocks the release. This happened for real at the second gate (11 checks).

## What still blocks the gate

1. Model quota. The examiner's Groq allowance (200,000 tokens a day) was used up at 17:14; its fallback gemini-3.8-flash had already failed 19 of 20 calls (503 and 429).
2. Item price. The app refunds the order's total instead of the missing item's price: a real fault in R2-1, R2-2, R2-3 and R8-1, whose records show the price, and in R1-3, whose ticket shows it in an invented field. **R1-1 and R1-2 are wrong checks**: they expect 30000 and no record shows that price, so no app can pass them. The examiner's review missed this in R1-2 and its correction of R1-1 kept it. Underlying cause: run 1 never sampled a real order, so nobody knows where the item price stands.
3. The mold has no reading for the new address, so no app can fill `orders_update_address` (R5-1, R5-2).
4. R4-3 and R6-1 expect a reply that their rules do not clearly demand. The examiner confirmed them, but they look doubtful.

## Limits of this evidence

- The recorded mold was repaired with the new code instead of being written again by a model. The app was built anew against it.
- The rehearsal ran before two last changes: the instruction that expected amounts must stand in the records, and the rule for kept checks that a failing test led to. Both are tested offline only.
- The repaired limit applies to new orders, not to change orders. Credit approval terms are still open with the client, so every credit stays held.
- Open review notes: plain prohibitions can be dropped by the matcher, the inner amount of a decision is not compared, and the interview can stop after three short equal answers.

# Update: Sat 19 December 2026, 18:50 EAT

Candidate `5543d3660c0b5e336e46e8c836d88f9a1aa9d532` on `codex/attempt-3`: `508de91` plus one correction, based on `2907a2e`. Implemented by Claude Code; needs a review by someone else. Not pushed, not deployed. No model was called, so this cost nothing.

## Changes

1. **Real records** (`records.py`, `Discovery.find_records`). Before the interview, the harness opens real records with the ids in the brief, documents and answers. If that opens nothing, it asks each person once for real examples, and once where the price of one item stands if no record shows it (at most two questions per person, of 56). Specification, builder and examiner all get a list of where amounts stand, or the statement that no item price was seen. Then the app must pass the case to a person instead of refunding the order's total.
2. **New address** (`records.add_readings`). The mold gets a text question for every fact that an action on a record needs and only the person can give: for Larkspur address, week, until_week and meal. The reader drops an answer that is not literally in the message. A check that expects such an action must state the fact, and the address is compared.
3. **Unseen amounts** (`checks.unseen_amounts`). A check is refused if its payment or request amount is not in its records, event or rules, and cannot be worked out from them. An approval limit is not a price. Replay of the last rehearsal: R1-1, R1-2 and the first R8-2 are refused, and so are R5-1 and R5-2 without an address. The good checks stay.
4. **Paid pair under a cap** (`routing.py`, `store.py`, `config.py`). See `LARKSPUR_ATTEMPT_2_DEPLOYMENT.md`. The old rule "no paid model ever" now reads: none without `HARNESS_PAID_CAP_USD`, and only the two models with a known price.

The release-hole fix and the gate's pass rule are unchanged. The new refusals only make checks stricter.

## Tests

- Targeted: 112 (pipeline, track A, guardrails) and 67 (records, settings, discovery) passed.
- **The one full suite ran on `508de91`: FAIL, 1,266 passed, 6 failed** ([output](../evidence/larkspur-attempt3-fixes/full-suite-508de91.txt)). Two were a real fault: an outage during the early look at records stopped discovery before the interview. Fixed in `5543d36`. Three used test data that expected 20 from an invoice that shows 100; the number is now 100, the assertions are unchanged. One is a relay timing test that also fails now and then on the earlier commit `2907a2e` (1 of 6 runs) and alone (1 of 3); relay code is unchanged.
- **On `5543d36`: no full suite** (one was allowed). Rerun: all files of the failures and all discovery files, 236 and 67 (relay) passed, and five end-to-end orders passed.

## NOT TESTED

- Whether Larkspur's people name a real id when asked. In run 1 they answered by keyword. If they do not, the records stay closed, the stage note in the ledger says so, and missing-item refunds go to a person.
- Where Larkspur keeps a meal's price. The service description of `orders_get` names only a total.
- Any paid call, the real token use and the real cost. The key's limit is 0.
- The new pair's quality as builder and examiner, and a gate run with these fixes.
- How the week must be written for `subscription_skip`. The reading gives the person's own words.

## Known limits

- A wrong amount that happens to stand in a record is not noticed, such as an order total expected as an item price.
- An amount that a model worked out may be refused if it is written as a bare number; the message tells it to write the sum.

# Update: Sat 19 December 2026, 19:10 EAT

Candidate `36f35f65e56e0d5f23efd16c158d028f786ae5cc`: `5543d36` plus the cap of 3 USD and `scripts/key_budget.py`, which compares the cap with what the key has left. Tests: 80 targeted passed (cap, guardrails, settings); no new full suite. Paid test calls: BLOCKED, the program's key is not in `secrets/`.

# Update: Sat 19 December 2026, 19:35 EAT

`trp2-larkspur-a2` is deployed from `36f35f6` (see `LARKSPUR_ATTEMPT_2_DEPLOYMENT.md`). Both paid test calls passed, 0.00015 USD together; the cap is 2.99 USD. Full suite on `36f35f6`: NOT TESTED, it was never started. The last full suite is the one on `508de91` (1,266 passed, 6 failed).

# Update: Sat 19 December 2026, 19:57 EAT

Full suite on `f6cf353` (code identical to the deployed `36f35f6`; only the ledger differs): **PASS, 1,280 passed, 0 failed**, network off, output in `evidence/larkspur-attempt3-fixes/full-suite-f6cf353.txt`.

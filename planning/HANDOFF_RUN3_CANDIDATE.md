# Run 3 candidate

**Candidate only. Not deployed.** Written by Claude Code on Saturday 19 December 2026, 20:55 EAT, on the coordinator's instruction of 20:40. Someone else has to review it: Claude Code wrote the code.

| | |
|---|---|
| Frozen commit | `c890adf590b1b5e91e29d2caaabc372f24e81280`, branch `codex/run3-candidate`, frozen 21:18 EAT, replaces `40de091` after its review, not pushed |
| Review range | `40de091..c890adf` for the two corrections; `36f35f6..c890adf` for everything since run 2 |
| Image | `trp2-harness:larkspur-a3-c890adf`, ID `sha256:dd98ea1688638f718e1333c0ab1c50cb847e17ca847c54d35eb94b406b07f01a`, linux/amd64, user `harness` |
| Image contents | All 62 files under `src` and `scripts` match the commit (SHA-256) |
| Full suite | **PASS** on `c890adf`: see the last lines of `evidence/larkspur-attempt3-fixes/full-suite-c890adf.txt` |
| Real models, Sim Hours | NOT TESTED with this commit |

## The four fixes

1. **A harness note is no client rule.** The "price not seen" text now calls itself a harness note and says that whole-order refunds are not affected. The specification prompt no longer asks for such a rule, and code (`records.drop_harness_notes`) removes a rule made of the note from the rules, guards, order and precedence. Items without a seen price still go to a person; a whole order within the limit can be refunded.
2. **R7 and R8.** For a rule that sets a state, the examiner gets the exact call it must expect. The same call is repeated in the error if it is missing; the harness never adds it itself. A complete approval check that the examiner marked "builtin" now counts. Missing approval situations are named and sent back at once. A check that makes the service refuse the call it expects goes back to the examiner with the contradiction named. The gate's pass rule is unchanged.
3. **Corrected checks stay in their situation.** A correction that moves an amount to the other side of the limit, or stops checking the payment, is refused. Cutoff times are only asked for in the prompt, not enforced by code.
4. **Interview.** Three direct questions go to all four people first: refund and credit rules with caps, missing and spoiled items, and wording with the signature (12 of 60 questions). A person who repeats an answer is still asked about topics they were not asked about yet.

From before: the price detection and the paid fallback (`954a60f`).

## Independent review of `40de091`: BLOCK, both findings corrected

1. The harness removed a service refusal that contradicted the last expected call. Now nothing is removed; the examiner gets the contradiction.
2. The R7 fallback could add a state change because of an unrelated fact. The fallback is gone.

If the examiner never writes a valid R7 or R8 check, the gate refuses, as before. That is stricter and makes another refusal a little more likely.

**Recheck of `40de091..c890adf`: PASS WITH NOTES**, no blocker. Real-model regeneration stays unverified.

## Replay on run 2's real files (no model, network off): PASS

- The false R4 is gone; the other seven rules, both guards and the other precedence line stay.
- R7: the call `helpdesk_set_status` with `status: open` is found.
- R8: run 2's own check now counts as approval coverage, but it contradicts itself (the service refuses the expected credit), so it goes back to the examiner.
- The move of R3-1 from 299.99 to 300.00 euros is refused.

## Limits

- The quality of real model answers is untested. The other failed runs of run 2 (R1-2, R2-1) have no fix of their own: R1-2 was the app, R2-1 a doubtful check.
- `read` (customer messages) still has free models only.
- If discovery sees no item price, missing and spoiled item cases go to a person.
- The harness adds no drift check for dates and cutoffs (see 3).

## Redeploy commands: only after the coordinator's approval

**One change from the instruction: a new volume, not the old one.** Both runs used the order id `larkspur-order-1`. On the old volume the harness takes run 3's order for a repeat of run 2's failed one, answers "accepted" and never works on it (proved on a copy of run 2's database). The spend counter is carried over through the cap instead: the new volume starts at 0, so the cap is what the key has left, **2.35 USD**. The `-e` values override the env file, which stays as it is. Endpoint, relay key, env file and network stay the same.

Run from `C:/Users/Dell/Desktop/trp-week2` in PowerShell. Check the key and stop there if it says STOP:

```powershell
docker run --rm --pull never --env-file ./secrets/larkspur-a2.env -e HARNESS_PAID_CAP_USD=2.35 --entrypoint python 'sha256:dd98ea1688638f718e1333c0ab1c50cb847e17ca847c54d35eb94b406b07f01a' scripts/key_budget.py --check
```

Replace the container:

```powershell
$ErrorActionPreference = 'Stop'
$name = 'trp2-larkspur-a2'; $old = 'trp2-larkspur-a2-run2'; $volume = 'trp2-larkspur-a2-run3-data'
$image = 'sha256:dd98ea1688638f718e1333c0ab1c50cb847e17ca847c54d35eb94b406b07f01a'
if (docker ps -a --filter "name=^/$old$" -q) { throw 'The old container was already renamed' }
if (docker volume ls --filter "name=^$volume$" -q) { throw 'The run 3 volume already exists' }
$keyFile = (Resolve-Path -LiteralPath './secrets/larkspur-a2-relay-key').Path
$envFile = (Resolve-Path -LiteralPath './secrets/larkspur-a2.env').Path
docker stop $name
if ($LASTEXITCODE -ne 0) { throw 'The old container did not stop' }
docker rename $name $old
if ($LASTEXITCODE -ne 0) { throw 'Rename failed' }
docker volume create $volume
if ($LASTEXITCODE -ne 0) { throw 'Volume creation failed' }
docker run -d --pull never --name $name --platform linux/amd64 --restart unless-stopped --network trp2-larkspur-a2-net --memory 2g --cap-drop ALL --security-opt no-new-privileges:true --env-file $envFile -e HARNESS_PAID_CAP_USD=2.35 -e SIMHOURS_BUDGET_USD=2.35 -e HARNESS_PIPELINE=1 -e HARNESS_INTERIM_DIRECT=0 -e HARNESS_RELAY_KEY_FILE=/run/larkspur/relay_key --mount "type=volume,source=$volume,target=/data" --mount "type=bind,source=$keyFile,target=/run/larkspur/relay_key,readonly" $image
if ($LASTEXITCODE -ne 0) { throw 'Harness start failed' }
Start-Sleep -Seconds 5
docker exec $name python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/healthz').status)"
docker logs --tail 30 $name
```

Expected: `200` and a connected relay. Then the owner presses Check health.

Rollback, before a graded run starts:

```powershell
docker stop trp2-larkspur-a2; docker rename trp2-larkspur-a2 trp2-larkspur-a2-run3; docker rename trp2-larkspur-a2-run2 trp2-larkspur-a2; docker start trp2-larkspur-a2
```

This brings back run 2's code with its old volume. It serves for health only: a new Larkspur order would be taken for the failed one. The two containers must never run together, because they share the relay key.

## How long a run takes

| Part | Real time | Source |
|---|---|---|
| Order to gate refusal, Larkspur run 1 / run 2 | 30 min / 16 min | Our databases |
| Release to the end, Larkspur | **No record: neither run released.** About 40 min planned | Scenario preview, noted in `SIMHOURS_LARKSPUR_STATUS.md` |
| Release to the last delivery, Halden runs 1, 2, 3 | 21, 24, 19 min | `evidence/halden-run1..3` |

Halden's shift was planned at about 20 minutes, so the plan was close. A Larkspur run is therefore about 16 to 30 minutes of building, about 40 to 50 minutes of shift, plus closing: plan 60 to 80 minutes.

---

## Earlier text, written for `954a60f` at 20:15


**Candidate only. Not deployed, no image built, no full suite.** Written by Claude Code on Saturday 19 December 2026, 20:15 EAT, on the coordinator's instruction of 20:05. Someone else has to review it.

Commit `954a60fcd877387a3d029789a0e71051078c1ea0` on branch `codex/run3-candidate`, made from `f6cf353`. Not pushed. Run 2 uses `36f35f6`, which has neither change.

#### Changes

1. **Item price warning** (`records.py`, `is_item_price`). Before, any field with fee, cost, rate or price in its name hid the warning "the price of one item was not seen". Now only a field that clearly holds one item's price does: `items[].price`, `unit_amount`, `meal_price`. A bare `price` outside a list, and prices of orders, subscriptions, boxes or deliveries, do not count. The warning reaches the specification, the builder and the examiner, and makes discovery ask the people where the price stands.
2. **Paid fallback** (`routing.py`, `FALLBACK`). When every free model of a stage has failed or used up its day, one of the paid pair answers:

| Stage | Fallback | Why this one |
|---|---|---|
| Interview, and the review of the specification | Examiner, GPT-5.6 Luna | It reviews a specification that the builder's model may have written |
| Specification, plan | Builder, Claude Sonnet 5.5 | The strongest model of the pair |

- A free model that is only busy this minute is still waited for.
- The same cap holds: the worst price is reserved first, and a call that does not fit is not sent. Costs are in `model_calls` and the ledger, as before.
- A fallback call may take 480 seconds instead of 180, because a whole specification can take longer than 3 minutes.
- No new setting. Without `HARNESS_PAID_CAP_USD` nothing changes.

The gate, the checks and the release rules are unchanged.

#### Tests (network off)

- `test_paid_cap.py` and `test_records.py` on the final commit: PASS, 67.
- Twelve neighbouring files: 466 passed, 1 failed. The failure was a mistake in a new test (its clock starts at Google's midnight); corrected, and it is among the 67. Source code did not change after that run.
- Selected end-to-end and routing tests of `test_pipeline.py`: PASS, 11.
- Nine of the tests in `test_paid_cap.py` fail on the old source, as they should.
- **Full suite: NOT TESTED. Real models and Sim Hours: NOT TESTED.**

#### Limits

- The stage that reads customer messages (`read`) still has free models only. It was not part of the instruction.
- An answer that arrives but cannot be used (broken JSON, three times) does not call the paid model; the order tries again later.
- The fallback adds about 0.40 USD if it does the whole interview and specification (run 1's tokens at Sonnet's price; an estimate). One specification call reserves about 0.3 to 0.5 USD, so less is left for the builder.
- A shop whose only item price is a bare `price` outside a list gets the warning too. That costs questions and may send cases to a person; it moves no money wrongly.

#### If the coordinator approves run 3

1. Full suite on `954a60f` (the last one took 22 minutes), and a review by someone else.
2. Runtime image from the Git archive of that commit; compare its files with the commit.
3. Read the key with `scripts/key_budget.py`. The cap counts per data volume, so with a new volume set `HARNESS_PAID_CAP_USD` to what the key has left after run 2.
4. Decide with the owner whether a2 is replaced or a new container, volume and endpoint are used. Keep run 2's volume and logs as evidence.

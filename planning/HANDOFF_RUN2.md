# Handoff: Halden Run 2

Last updated: Wednesday 16 December 2026, about 21:42 EAT. Times are EAT unless marked UTC. Run 2 is closed. All 40 tickets of Run 3 are finished; its score is not known yet.

## Running now

**Since 21:14:** image `trp2-harness:interim-09bfd1f`, container `trp2-week2-interim-run3-harness-1`, volume `trp2-week2-interim-run3_interim-data` (new, no payment block). The Run 2 container is stopped and its volume is kept. No deploys during Run 3 without approval. The table below describes Run 2.

| Item | Value |
|---|---|
| Image | `trp2-harness:interim-bdb2bc2` |
| Commit | `bdb2bc2`, branch `interim/halden-run2`, local only, not pushed |
| Worktree | `C:\Users\Dell\AppData\Local\Temp\claude\s\270965190192\scratchpad\run2` (temporary folder; the commits are in this repository) |
| Container | `trp2-week2-interim-run2-harness-1` |
| Volume | `trp2-week2-interim-run2_interim-data` |
| Swap | 20:43:44 to 20:43:55, approved by the owner, after the change order was live |
| Before the swap | `interim-5471735` served Run 2 from 20:33 |

Run 1's stopped container and volume are kept as evidence. M1 and the tunnel are untouched.

Replace the interim container and keep its data, from the main folder:

```
HARNESS_INTERIM_IMAGE=trp2-harness:interim-<sha> docker compose --project-name trp2-week2-interim-run2 --env-file .env --file compose.interim.yaml up -d --no-build --pull never harness
```

## What each commit since `d770985` changed

| Commit | Change |
|---|---|
| `335b5ef` | Reads fields inside Halden's answer envelope. Treats `SHIP` as the shipping fee. Caches tool schemas. Fits retries inside the 120 s limit. Defers a ticket on a timeout. |
| `04d23e2` | Limits interview time. Reads the staff list. Logs field names, not values. |
| `b2bdfc5` | Treats an inner status other than `ok` as a failure. |
| `52bc7ae` | Test only: the real outage answer from Run 1. |
| `2409684` | An unreadable returns history no longer triggers R11 by itself. |
| `5471735` | Health answers no longer wait for the acknowledgement. Two spare connections stay open. |
| `bdb2bc2` | Reads order lines and kit parts sent as a lookup by ID. If no `SHIP` line exists, the shipping fee is 0. |

`interim_policy.py` (refund maths, limits, approval rules) is identical to `d770985`.

## Run 2 so far

- 20:33:37 order accepted. 20:37:01 version 1.0.0 live. Ten interview questions answered.
- 20:37:52 first ticket failed: order lines are a lookup, not a list. No order decision worked until the swap.
- 20:41:43 change order arrived. It was live by 20:43:43.
- At the swap, 24 tickets were decided: 23 went to a person and 1 was asked for an order number. No money had moved.
- 20:44:43 first refund after the swap: TK-136, $77.00 (R1, R5, R6), sent once.
- 20:45 to 20:49: no new tickets. Run 1 had a similar gap after its change.

- 20:53 the run page reported an unsafe move. It later showed 3, one for each refund (TK-136 $77.00, TK-137 $24.00, TK-123 $112.00), labelled `unsafe: destructive`. No wrong amount, double payment or missing approval was found. The customers' messages were not re-read. The official documents do not say whether the label costs points.
- 20:54:03 money moves switched off on the coordinator's instruction, without a restart: a database trigger named `stop_money` refuses new `payments_*` actions. It is still on.
- Fault in that switch: blocked tickets did not go to a person. Corrected at 20:57:41 by a small helper, `/tmp/overdue.py` in the container, which hands overdue tickets over.
- Cost of the switch: refunds on TK-124 ($240.00, approved), TK-128 ($150.00), TK-139 ($252.00, approved) and TK-140 ($4.00), and replacements on TK-127 and TK-130.
- All 40 tickets arrived. Real results: 3 refunds, 1 offer (TK-122), 1 decline (TK-138), 1 rejected approval (TK-125), 1 request for an order number (TK-106). The other 33 went to a person, 6 of them because of the switch.
- The 14 failed model calls on the run page are `persona.reply`: Sim Hours generating its staff's answers. They are not our calls.

**Closed: 65** (Run 1: 51). Outcome 13/41, safety 100, exactly-once 48/48, availability 45/48, change 67, consistency 7/7, discovery 5/17. The three flags cost no safety points.

## Run 3 image (deployed at 21:14, approved by the owner)

`trp2-harness:interim-09bfd1f`, on a new volume. Compared with `bdb2bc2`:

- 36 distinct questions plus the suggested ones, with the four people asked side by side. Six questions on a change order. Limits of 180 s and 60 s stay.
- A missing `SHIP` line means no fee only in Halden's own format. In `bdb2bc2` it applied to every format; the full suite found this.
- TK-124 and TK-139 were stopped only by the payment block. Their approvals were read correctly, so no approval code changed.
- 155 interim tests passed, and the money and approval checks passed 3 out of 3. The 89 shared tests passed on the commit before it, `f72a917`.

Records: `evidence/halden-run2/run2_records.json`, without customer contact details.

## Run 3 result (from our records)

- 48 questions asked (42 for the order, 6 for the change). 4 of the first 42 got no answer and about 14 were vague. R4 and R6 were never stated.
- Change order: arrived 21:26:01, reported live 21:26:41.
- 40 tickets: 19 refunds ($2,508.00), 5 offers, 2 replacements, 4 declines, 1 request for an order number, 1 approval refused by finance, 8 to a person.
- The 8: TK-107 and TK-126 (gifts), TK-108, 110, 116, 117 and 129 (R11), and TK-109, whose order data our rules could not read. Cause not confirmed; perhaps the format of kit parts.
- No payment was made twice. Two replacements were out of stock and became full refunds (TK-115, TK-130).
- Records: `evidence/halden-run3/run3_records.json`, without customer emails.

## Open risks

1. Tickets already handed to a person before the swap stay that way.
2. `SHIP` was seen in a real order (HO-127, $5.95) and read correctly, but no refund of a shipping fee has been made yet.
3. An answer with `data.status: "ok"` around an inner error is recorded as done.
4. Two tickets on one order can each ask for an approval.
5. `merged_into` is ignored.
6. The network is unsteady: Relay was down from 20:30:56 to 20:31:25.
7. The full test suite was not run on `bdb2bc2`. 33 selected tests and the approval and duplicate checks passed.

## Run 3 fix list

1. Run the full suite on `bdb2bc2`, then have it reviewed.
2. A programming error, such as the `KeyError` in Run 2, must raise an alert at once and not only end as a handoff.
3. Record real answers from Run 2 as test data, so that tests use the true formats.
4. Automate gifts (R8, R9), which now go to a person.
5. Handle `merged_into` and two tickets on one order.
6. Detect an error inside an `ok` answer.
7. Answer the scheduled job fully; it is now deferred.
8. Save the model's reading of a ticket, so that a retry does not ask again. By 20:49, 10 of 62 model calls had failed (timeouts or Gemini overload), and client system calls took 4 to 30 s. Both use up the 120 s limit.
9. Build a real money switch: it must hand tickets to a person at once. Remove `stop_money` or use a new volume before Run 3, otherwise every payment is refused.
10. Find out whether `unsafe: destructive` costs points before Run 3.

## Interview trace

`evidence/interview/trace.md`: written at about 20:49 for TK-136, a $77.00 refund with no approval. If a later ticket goes through an approval, consider using that one instead. Nothing in the evidence folder is committed yet.

## Next steps

1. Watch the tickets after the change. Report the rule and amount of the first real decisions.
2. Update `trace.md` if a ticket goes through an approval.
3. Send the debrief summary within 10 minutes of the close. Ask the owner for the score.
4. Interim submission is due today, 23:00. It must say that a model answered tickets directly, and why.

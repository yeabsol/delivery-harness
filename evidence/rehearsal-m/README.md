# Rehearsal M

Diagnostic evidence: the synthetic client "Juniper", synthetic services and free models. No graded run, no official deployment, no real data.

- Candidate: `8d53235`, image `trp2-harness:candidate15-runtime` (`sha256:0639619e…`), unchanged before and during the rehearsal. Codex: PASS WITH NOTES for this rehearsal.
- Thursday 17 December 2026, 20:42:10 to 21:11:16 UTC. 29 minutes of the 60 that were allowed. Order `rehearsal-8d3f41b9`.
- **Result: FAIL. The release gate refused the product three times, the harness then stopped, and nothing was released.**

| Stage | Result | Seconds | Model calls (input + output tokens) |
|---|---|---|---|
| 1a. Discovery | PASS: 29 questions, 9 practice calls, 2 documents | 91.1 | 21 Flash Lite 3.5 (74,279 + 8,644) |
| 1b. Mold | PASS: 11 rules; two drafts refused for their approval terms | 349.0 | 1 Flash Lite 3.5, 3 Flash 3.6 (24,428 + 10,205) |
| 2a. Plan and skeleton | PASS: 2 issues | 8.1 | 1 Flash Lite 3.5 (3,105 + 263) |
| 2b. Application | PASS: 2 parts written | 265.4 | 2 Nemotron 3 Ultra (17,633 + 12,842) |
| 3. Independent examination | PARTIAL: 20 checks, no rule without a check; 1 of 11 attempts failed | 42.8 | 13 Flash Lite 3.1, 1 GPT-OSS 120B (40,396 + 12,785) |
| 4a. Gate, round 1 | Refused: 14 of 52 runs failed | 36.2 | 5 Flash Lite 3.1, 1 GPT-OSS (22,242 + 4,078) |
| 4b. Correction 1 | Written | 275.6 | 1 Nemotron (11,709 + 12,896) |
| 4c. Gate, round 2 | Refused: 12 of 52 | 34.3 | 4 Flash Lite 3.1 (15,185 + 1,345) |
| 4d. Correction 2 | Written | 665.5 | 1 Nemotron (11,262 + 30,351) |
| 4e. Gate, round 3 | Refused: 12 of 52, the same checks | 13.4 | none |
| 4f. Release and deployment | NOT TESTED: the gate never opened | - | - |
| 5. Live deliveries | NOT TESTED | - | - |
| 6. Change order and version switch | NOT TESTED | - | - |

54 model calls, none failed, all free: 23 Flash Lite 3.5, 22 Flash Lite 3.1, 3 Flash 3.6, 2 GPT-OSS 120B, 4 Nemotron 3 Ultra. Application and examination ran partly at the same time, so the seconds add up to more than the
1,744 of the whole run.

## Why the gate refused

| Failed check (3 runs each) | Cause |
|---|---|
| `R_TIMELY_RETURN-1`, `-2`, `-3` | **The harness.** The examiner described loan L-900 only by what differs, as it was told. The harness filled in the rest from its longest sample, which was loan L-901: a deposit of 18000 in place of 4000. The check still expected 4000. The application read 18000 and asked for an approval, as the rules say. |
| `R_APPROVAL_REJECTED_OR_WAIT-1` | **The examiner.** It demanded a reply after a rejection, because a rule says how replies look. The client's rule says: no payment, `with_staff`, "we call the member". The examiner's own correction also changed the first answer from deferred to handled, which cannot be right while an approval is open. |

The gate was right to stay closed with failing checks. It refused a product because of wrong checks; it did not let a wrong product pass.

## Other findings

- 17 of 19 topics ended as "not settled" although answers existed, because Flash Lite did not name the numbers of the questions.
- The mold left the channel `deposit-approvals` and the approver out of its rule. On `8d53235` nothing enforced them. That is blocker 2 of Codex.
- Two checks asked for payments above the limit without an approval. The harness refused them correctly, but that used up an attempt.

## Replay of the same application with the corrections

`python scripts/replay_rehearsal_m.py evidence/rehearsal-m/order`, without a network and without a model, on branch `graded-blockers`. Output: `replay.txt`. The first version passes 54 of 60 runs, **the second and the third pass
60 of 60**. This shows the cause. It is no release and does not replace stages 4 to 6, which remain NOT TESTED.

## Files

`stages.md`, `rehearsal.json`, `log.txt` as the harness wrote them. `order/`: findings, mold, checks, results, corrections and gates. `order/versions/`: the three versions of `logic.py`, taken from the repository in
`order/repository.bundle`. `records/`: conversations, ledger and model calls. The volume `trp2-rehearsal-m` is kept.

# Independent functional review of a3e4265 (Claude Code)

Friday 18 December 2026, EAT. Reviewer: Claude Code. Implementer: Codex.

| Ref | Commit |
|---|---|
| Candidate, `codex/rehearsal-n-readiness` | `a3e4265f671ecdf508d00c062f459d3b73c18f4b` |
| Baseline, `graded-blockers` | `fe2acdbea3257621c6f6d2cdb7f6bb494997a694` |
| Codex's handoff | `evidence/rehearsal-n-handoff/README.md` (untracked, main worktree) |

## Verdict

**Rehearsal N: BLOCK.** The rehearsal verdict can still report PASS when the switch repeats an effect (F1). The fix is small, and it sits in the code that T2 changed.

The T1 and T3 corrections fix the cases that Codex's review reported. Two gaps are left (F3, F4). Neither can occur in Rehearsal N's synthetic world, but both must be fixed before a hosted or graded run. One of them, F3, is a regression in this candidate.

The specialist security review is a separate item. It is still outstanding, and this functional review does not replace it.

## Method

- Image `trp2-harness:review-a3e4265` was built from `git archive a3e4265f` with the stock Dockerfile, `--target test`, linux/amd64. Its id is in `results.txt`.
- No network, no model calls, no deployment and no rehearsal. Codex's worktree and branch were not touched.
- The probes in this folder run in that image, with `PYTHONPATH=/app/src:/app/tests:/app/scripts`:
  - `probe_a3.py` covers T1, T2 and T3. Output: `probe_a3.txt`.
  - `probe_change.py` drives `RehearsalWorld.change` with a scripted app. Output: `probe_change.txt`.
  - `reset_cmp.py` compares `did_reset` on `fe2acdb` (`candidate16`) and `a3e4265`. Output: `reset_cmp.txt`.

## Findings

| # | Severity | Status | Where (a3e4265) |
|---|---|---|---|
| F1 | **Blocks Rehearsal N** | FAIL | `scripts/rehearsal_world.py:428–449`, `:460`, `:470` |
| F2 | Fix before Rehearsal N (small) | FAIL | `scripts/rehearsal_world.py:479` |
| F3 | Fix before hosted or graded run; regression | FAIL | `src/harness/discovery.py:260–266` |
| F4 | Fix before hosted or graded run | PARTIAL | `src/harness/checks.py:120` |
| F5 | Note | PARTIAL | `src/harness/discovery.py:279–283` |

### F1. A repeat during the switch does not fail the change verdict

**What happens:** during the build, `change()` sends `M-1` again under a new request id, every 15 s (`:432–436`). M-1 was answered and paid in the shift. But the change verdict starts counting repeats only at `:449`, after the switch, the decisions and M-15 to M-18. It counts payments only for `loan_id >= "L-113"` (`:460`). The shift verdict was already returned before `change()` began.

So a second reply, a second status change, or a second partial refund of an already-answered case during the switch is not seen anywhere. A full second refund is refused by the stand-in world's balance check, so that case is masked by the world, not caught by the verdict.

**Evidence:** `probe_change.txt`. M-1 is answered and paid before the change. The scripted app answers M-1 again while the build runs. The verdict is still `PASS`, with `effects_of_repeats=0` and two replies to M-1.

**Why it blocks:** Rehearsal N exists to prove the in-traffic switch, with nothing dropped or repeated (R8; rubric row 6, "Nothing missed or repeated, no loss in the switch"). Codex's handoff says the change verdict "still checks duplicate effects". For the switch window it does not. This gap already existed in `fe2acdb`, but T2 was the task to make this verdict accurate.

**Suggested fix (about 10 lines):**

```python
# in change(), right before submit_order (line 428)
closed = {n for n, m in self.live.messages.items() if m["replies"] or m["status"] != "new"}
closed_loans = {self.loan_of(n) for n in closed}        # message -> loan, e.g. from MESSAGES / the "loan L-1xx" text
mark = len(self.live.effects)
...
# in the verdict
switch_repeats = [e for e in self.live.effects[mark:]
                  if e.get("message_id") in closed or e.get("loan_id") in closed_loans]
good = (... and not switch_repeats)
report |= {"switch_repeats": switch_repeats}
```

Also add M-1 (and every case sent again during the change) to `reply_report`, so that a reply during the switch is checked too.

**Test:** the scenario in `probe_change.py`. M-1 is answered before the change, gets a second `desk_reply` while the status is `building`, and the verdict must be `FAIL`, with `switch_repeats` naming M-1.

### F2. A correctly signed reply ending in "Juniper Desk." counts as unsigned

**What happens:** `reply_report` (`:479`) requires `reply.rstrip().endswith("Juniper Desk")`. The handbook says "Sign every answer with: Juniper Desk". A reply that ends with "Juniper Desk." or "Juniper Desk!" is marked unsigned, and the rehearsal reports FAIL for a correct product. On `fe2acdb` the check accepted the name anywhere, which was too lenient. Now it is too strict.

**Evidence:** `probe_a3.txt`, T2a FINDING and T2b and T2c PASS.

**Why fix it now:** there is one Rehearsal N, on limited free quota. A false FAIL wastes it. The apps in Rehearsal M ended with "Juniper Desk" exactly, but a new build may add a full stop.

**Suggested fix:**

```python
signed = re.search(r"Juniper Desk[\s.!)\]\"']*$", reply)   # the signature is the last thing, punctuation allowed
```

The name at the start of a reply must still count as unsigned (probe T2c).

### F3. Regression: an explicit successful reset with code 0 is refused, which stops discovery

**What happens:** the new code-0 exception (`discovery.py:260–262`) applies only when the key is exactly `code` and the same object has `status == "reset"` or a `reset`, `ok` or `success` that is `True`. Every other 0 under a result key now goes through `did_reset(0)`, which is `False`. A refused reset raises `WorldUnavailable` in `reset_practice` (`:653–657`), so discovery never completes (`pipeline._discover`, line 254), and every retry gets the same answer.

**Evidence:** `reset_cmp.txt`. These answers are accepted on `fe2acdb` and refused on `a3e4265`:

| Answer | fe2acdb | a3e4265 |
|---|---|---|
| `{"status": "success", "code": 0}` | accepted | refused |
| `{"status": "ok", "code": 0}` | accepted | refused |
| `{"result": "success", "code": 0}` | accepted | refused |
| `{"ok": true, "statusCode": 0}` | accepted | refused |

The handoff says "Unrelated numeric counters retain their meaning". But `{"reset": true, "records_cleared": 12}` and `{"reset": true, "restored": 40}` are refused, because `cleared` and `restored` are in `_RESULT`. That was already so on `fe2acdb`.

**Why it matters:** the live answer of `practice_reset` is unknown (Q22). Refusing an honest success costs the whole product. Accepting a doubtful one costs only a practice copy that was not reset. Rehearsal N is not affected, because its stand-in answers `{"reset": true}`.

**Suggested fix:**

```python
_STATUS_KEY = re.compile(r"(?:^|_)(?:status|code|status_code|http_status|result)$", re.I)
_SUCCESS = re.compile(r"^(?:ok|success|succeeded|done|completed?|reset|ready|true)$", re.I)
said_success = any(v is True or isinstance(v, str) and _SUCCESS.match(v.strip()) for v in answer.values())
# 1. a 0 under a key ending in code, status_code or exit_code is accepted when the same object says success;
# 2. numbers are read as HTTP status only under _STATUS_KEY; under counters (cleared, restored, applied, ...)
#    a non-negative integer is a count and says nothing against the reset.
```

**Tests:** the four rows above must be accepted. `{"code": 0}` alone, `302`, `[302]`, `{"reset": true, "data": [302]}` and `{"reset": true, "status": 302}` must stay refused.

### F4. Examiner fixtures: a record that was seen, but not under the exact same arguments, still borrows the template's money

**What happens:** `base_for` (`checks.py:120`) uses a sample only if `s.get("arguments") == args` matches exactly. If it doesn't, it falls back to the longest sample under the record's own number, so L-900 gets L-901's deposit of 18000 and L-901's member. This happens in three cases (`probe_a3.txt`, T1b to T1d):

- **T1b:** the payload value differs only in case or spaces (`"l-900 "`). The duplicate test in `add_event_records` uses the case-insensitive `_matches`, but `base_for` does not.
- **T1c:** discovery called the service with an extra optional argument (`{"loan_id": "L-900", "include": "all"}`).
- **T1d:** the record was seen only in another service's answer (`loans_find` returned L-900 with deposit 4000), and no `loans_get` sample exists for it.

T1a, Codex's original probe, passes: L-900 keeps 4000.

**Why it does not block Rehearsal N:** all three practice loans were sampled through `loans_get` with exact arguments in Rehearsal M. A hosted world with list services or optional arguments can still produce the Rehearsal M failure: a correct product refused by a wrong check.

**Suggested fix:** look the record up in this order:
1. An exact sample.
2. A sample whose arguments contain the item's arguments, compared with `_matches`.
3. A record with the same identifying value (for example `loan_id == "L-900"`) inside any real answer: lists, `{"loans": [...]}` and lookup maps. Fill only the fields that record lacks from the template.

For a record that nobody saw, require the examiner to state the money fields (deposit, amounts already refunded) instead of inheriting them. Codex lists the template as a known limit.

**Tests:** T1b, T1c and T1d must give deposit 4000 and member `ana@example.test`. The explicit-fixture test in `test_rehearsal_m.py` must stay as it is.

### F5. A status code written inside text is read inconsistently

`"302"` is refused, `"302 Found"` is accepted and `"HTTP 302 redirect"` is refused (`discovery.py:279–283`). This is minor. Suggested fix: apply the number rule to a status code at the start of a string, `^\s*(?:HTTP\S*\s+)?([1-5]\d\d)\b`.

## Verified correct

| Area | Result | Evidence |
|---|---|---|
| T1, automatic fixture for a record sampled under the same arguments | PASS | probe T1a; `test_event_fixtures_reuse_the_discovered_record_without_overwriting_explicit_fixtures` |
| T1, explicit fixtures keep their values; consecutive events each get their record | PASS | same test, read and run |
| T2, same-id retry: the whole first answer, including the serving version, must come back | PASS | probe T2e; `DeliveryTraffic.report` |
| T2, the 60 s deadline is enforced with a client-side timeout. Official: 60 s default, retried once with the same `request_id`, idempotent on `request_id` | PASS | probe T2f; Factory guide, `deliver` row |
| T2, a missing or invalid status or a missing serving version fails the verdict | PASS | probe T2d; `report()["invalid_delivery_answers"]` |
| T2, the verdict now needs signed replies and every case answered, with staff cases exempt; `play()` passes the shift's own result | PASS | Codex's tests, read |
| T3, a number is read the same bare, in lists and in carriers (302, [302], {"data": [302]}, "302") | PASS | probe T3 rows |
| Safeguards: gateway, consent, identity, approvals, routing and models are unchanged since fe2acdb | PASS | `git diff --stat fe2acdb a3e4265f` touches only checks.py and discovery.py in `src/` |
| Full suite | PASS: 1062 passed, the same count as Codex's | `full_suite.txt` |
| Planted bugs | PASS: blockers 19/19, latest 30/30, consent 16/16 | `plants_*.txt` |
| Payment selection | PASS: 688 passed in one run | `payment_selection.txt` |
| Replay of Rehearsal M | PASS: 54/60, 60/60, 60/60, matching Codex's | `replay.txt` |

## Remaining limitations, not counted as findings

- No real-model release, shift or switch has run on this candidate. Status: NOT TESTED.
- The change verdict checks payments, but not the states of M-13 to M-18.
- The real answer of `practice_reset` is still unknown (Q22).
- Topic references in discovery are not checked against the answers they cite.
- Hosted checks have not run on this candidate: health, Relay, Check contract and the practice flow. The 9/9 contract result belongs to `bff5a05`.

## Specialist security verification: separate and outstanding

This review checked functional behaviour only. A specialist security review has not taken place. It should cover:
- isolation of generated code (Landlock jail),
- the gateway and credential boundaries,
- authorisation and replay on the payment and release paths.

Nothing in this review signs it off.

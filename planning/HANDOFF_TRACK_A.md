# Track A handoff: test data that cannot contradict itself

Claude Code, Saturday 19 December 2026. Branch `track-a-consistent-tests`, worktree `C:\Users\Dell\Desktop\trp2-track-a`, from `5606265`.
Requested by the coordinator (Sat 02:20 EAT). **Needs Codex's independent review. I do not approve my own code.**
No deployment, push, model call, rehearsal or Sim Hours action. `identity.py`, `gateway.py` and `payments.py` are untouched, so this merges beside the N3 fix.

Labels: **coordinator request** = the 02:20 task; **coordinator decision needed** = my reading where the request was silent; **official / tutor** = nothing new was taken from either.

## What was built

| # | Request | Where | Status |
|---|---|---|---|
| 1 | Bundles from discovery, generic, ambiguous joins refused | `src/harness/bundles.py` `build_bundles` | PASS (unit tests, non-loan sample, replay) |
| 2 | Variants by changing one field, ids intact, change recorded | `bundles.py` `vary`; `check["variants"]` | PASS |
| 3 | Examiner writes outcome and placeholders only | `examiner.py` `TASK_BUNDLE`, `Examiner.write`; `templates.py` `make_check` | PASS with scripted models; **NOT TESTED with a live model** |
| 4 | Validation of placeholders, ownership, amounts, action, rule | `templates.py` `make_check`, `_amounts`, `_allowed`; then the unchanged `check_checks` | PASS |
| 5 | Regeneration with the exact reason; refusal if an essential behaviour has no valid test | `Examiner.write` (4 tries), `templates.uncovered`, `pipeline.verdict` | PASS |
| 6 | Gate pass rule unchanged, masked builder feedback, per-rule records | `pipeline.verdict` (`test_data`, `rules_uncovered`); `_report` untouched | PASS |

### 1. Bundles
Discovery's practice answers (`findings.samples`, read services only) are the records. A record **joins** another by a value both hold:
an e-mail address, an id-shaped value, a value in a field that the schemas name as an identifier (what a read tool requires, what an event carries), or an id that a message text mentions. Dates, times, amounts and plain words never join.
Names come from `tools[...].input_schema` and `mold["events"]`, never from a client.
- An **anchor** is the answer to a lookup that an event leads to (`desk_get_message {message_id}` for `message.created`). One bundle per anchor: the anchor, the records reachable through shared values (the customer's own), and the shared reference records (policy pages, no owner).
- **Refused, never guessed:** a record reachable from two senders who share nothing (listed in `BundleSet.refused`); a record whose e-mail or same-named identifier belongs to someone else (a text mention does not make it the sender's); two copies of one record of equal standing that disagree.
- **Reconciled, and logged:** a copy inside a list that disagrees with the lookup by the record's own id takes the lookup's value (`BundleSet.reconciled`). The scripted rehearsal world showed why: discovery had paid a practice refund between two samples, so `loans_find` said `refunded: 100` and `loans_get` said `0`. Without this every bundle was refused.
- Bundles are rebuilt from `findings.json` each time, deterministically.

### 2. Variants
`{"record": "loans_get", "field": "returned_on", "op": "shift_days", "by": 3}`. The harness changes the field in **every copy of the same record** (same ids of its own, same old value) and nothing else. Ids, e-mail addresses and lookup arguments are refused. At most 4 changes. Recorded as `{record, field, op, from, to, copies, by}` on the check.
Operations: `shift_days`, `set_flag`, `clear` (a missing part), `shift_amount` (result must stay positive), `set_seen` (a value that the field really has in the samples or in the tool's own enum).

### 3 and 4. Examiner and validation
The examiner chooses a bundle, optional variants, optional message (placeholders), readings, deliveries (the first event's payload is filled in by the harness) and the expected outcome, with amounts as sums over placeholders (`={loans_get.deposit}-500*3`). A placeholder is `{field}` (only if exactly one value of that name exists in the sender's records) or `{record.field}`.
Refused with an exact reason: unknown bundle; a cited rule that does not exist (not filtered silently, as before); a record value written literally; a placeholder that resolves to nothing, to two values, to shared reference data or to another record; an illegal variant; an amount that is not a number, not positive, or above the largest amount the sender's records show as paid; a whole-tool prohibition of a status that a rule of the client asks for; a first event that is not the bundle's event. The rendered test then goes through the **unchanged** `check_checks` of 5606265.

### 5 and 6. Regeneration, coverage, gate
- `complete_json(..., tries=4)` gives the examiner the exact reasons. On the last try the valid tests are kept and each invalid template goes to `refused-checks.json` with its reasons (nothing is dropped silently). The count is in `testgen.json`.
- **Essential behaviours** (`templates.essential`): every rule **applies** (a valid test lists it), and a rule named in a guard's `rules` also needs, between the rules of that guard, **a request, an approved decision and a rejected decision** of its approval tool (the vocabulary of `_approval_coverage` in 5606265).
- A rule that has checks but lacks one is examined again for that behaviour only; the checks that it has are kept (`have`).
- `verdict` takes `testgen` and `tools`. `released` additionally needs `rules_uncovered == {}`. The gate record carries `test_data[rule] = {tests, valid, regenerated, uncovered}`, `rules_uncovered` and `test_data_mode`. The pass rule for runs is unchanged. `_report` (what the builder sees) is untouched.
- Legacy fallback: with no bundle (no lookup that an event leads to) the old examiner runs unchanged, and `test_data_mode` is `"legacy"`. The 51 tests of `test_pipeline.py` still run on that path (`Pipeline.bundled = False` in `build()`).

## Coordinator decisions needed (where the request was silent)
1. **Essential = applies + approval request/approved/rejected.** Boundary tests (at the limit, just beyond) stay in the prompt but are **not** essential: a rule with a number is not always a boundary, and a refusal there could block Friday. One constant to change if you want them.
2. **A guard's approval behaviours are met by the union of its rules' tests**, not by each rule alone (two rules of one guard need not both show a rejection).
3. **Silent legacy fallback is visible but allowed.** If Friday's world gives no lookup per event, the old examiner runs. Say if that must refuse instead.
4. **Variant operations beyond "shift a date, set a flag":** `clear`, `shift_amount`, `set_seen`. Boundaries at an approval limit (12000 / 12001) need `shift_amount`.
5. **"Paid" ceiling** is the largest positive number in a field whose name suggests money (`MONEY` in `bundles.py`: amount, cents, price, total, credit, deposit, paid, charge, fee, balance, payment, cost, sum), excluding refund, limit and per-day fields. If a client names its amounts otherwise, there is no ceiling check (positive only).
6. **Ownership** is decided by e-mail-shaped values and by identifiers that share a field name. A client whose records carry neither joins only by ids that a text mentions.

## Evidence

| What | Result |
|---|---|
| Unit tests, non-loan coffee shop (`tests/test_bundles.py`) | 37 passed; includes the same shop with every field renamed |
| Scripted examiner and pipeline (`tests/test_track_a_pipeline.py`) | 9 passed: order goes live with bundle tests; approval behaviours missing, release refused (`repair=False`), restored, live (`repair=True`); regeneration with the exact reason; refusal kept, bounded to 4 tries |
| Full unfiltered suite, `--network none`, linux/amd64 image | **1191 passed, 1 failed** in 732 s (`evidence/track-a/full.txt`): `test_interim.py::test_durable_deferred_survives_more_than_five_attempts_and_restart` hit a timeout while the laptop ran other containers; it passes alone twice (5.9 s). It does not touch Track A code. The first full run (`full-first.txt`) had 1 failure of mine (`Pipeline` built without `__init__`, and a test double without keyword arguments), corrected before the second run. So: **PARTIAL**, not a clean full pass; a rerun on a quiet machine is open. |
| Replay M, N, O (`evidence/track-a/replay.txt`, `.json`) | below |

### Replay of the archived M, N and O (offline, no model)
BEFORE: each archived check as written by the examiner, through the validator of 5606265. AFTER: the expected outcome of each archived check re-expressed as a template on a bundle (`scripts/legacy_templates.py`), through the new validation and the same validator. This shows what harness-supplied data does to the archived situations. **It is not what a live examiner would write.**

| Archive | Archived checks | Valid before | Valid after | Rules with something uncovered before | after |
|---|---:|---:|---:|---:|---:|
| M | 20 | 4 | 13 | 11 | 10 |
| N | 23 | 17 | 19 | 8 | 8 |
| O | 30 | 15 | 18 | 9 | 8 |

"Uncovered" counts rules without any valid test or lacking an essential approval behaviour, so it cannot fall below the rules that the archive never wrote a check for (the `R_STATE_*` rules) and the guard rules that never showed both decisions. The 11 M tests that stayed invalid after are invalid for reasons that the replay cannot repair: the expectation itself (`desk_reply` prohibitions that no rule forbids; an approval amount of 13000 on a loan that paid 4000; a reading that claims an id that the message lacks).
Not used as evidence: I ran the archived final apps against the converted tests. Some runs failed because the converter drops the field values of an archived record that contradicts its own lookup (`loans_get L-900` answering as `L-901`) and keeps its expectation, so the failures show the converter's limit, not a defect of an app.

## Not tested
- A live examiner writing templates. Prompt size grew by the bundles (at most 8 bundles, shared records cut to 1800 characters). Whether free models write valid templates in 4 tries is unknown: **this needs a rehearsal**.
- Friday's world (unread). A world whose events carry no id that a read service takes falls back to legacy mode.
- Release, version switch and hosted verification. N3 is separate.

## Files
New: `src/harness/bundles.py`, `src/harness/templates.py`, `scripts/legacy_templates.py` (replay and tests only), `scripts/replay_track_a.py`, `tests/test_bundles.py`, `tests/test_track_a_pipeline.py`, `evidence/track-a/`.
Changed: `src/harness/examiner.py` (task, `write`, `look_again`), `src/harness/pipeline.py` (`_examine`, `verdict`, `_gate`, `bundled`), `tests/test_pipeline.py` (`build(..., bundled=False)`).

## For Codex to try
- A template that writes `L-900` itself, cites `R99`, asks for 4801 against a 4800 deposit, or clears `member_email`: each must be refused with its reason.
- Two customers who share an e-mail address; a note that mentions both customers' orders.
- A guard with `rules` and a build in which the examiner never shows a rejection: the gate must refuse.

## Interview preparation
**What was built.** A layer that makes the harness, not the model, supply every record of a test. Real practice records are grouped into per-customer bundles by shared identifiers; a situation that no sample shows is derived by changing one field everywhere that record appears; the examiner only writes placeholders and the expected outcome; the harness checks every placeholder, amount and action before the test exists.
**Why it matters.** The rehearsals failed on tests that contradicted themselves (a message from Ana about Bo's loan, an amount above the deposit). The builder was blamed for faults of the examiner. With harness-supplied data a failed run points at the product, and an uncovered rule is a refusal, not a silent gap.
**How it works.** `build_bundles` joins by shared values and the schemas' identifier names, refuses ambiguous joins, reconciles stale copies; `vary` edits one field in all copies; `make_check` renders a template and refuses it with an exact reason; `Examiner.write` regenerates up to four times; `uncovered` and `verdict` refuse a release if an essential behaviour has no valid test.
**Official requirements met.** None added or changed. I did not re-read the Factory guide for this task (the saved pages are not in this worktree); the request touches the harness's own examiner and gate, not the contract. What stays as before, from the repository's design: the examiner is independent of the builder, the builder sees only masked feedback, and only the gate releases a version. What is new is that the gate also records, per rule, what it covered.

# Examiner fixture consistency handoff for Claude Code

**Frozen candidate** `173e675aec2b6ac576fff581852ba313c33d3fcc` on `codex/examiner-fixture-consistency`. Parent `68d34dd31598fc1e9a14a0b877f3f87eccf481e7` remains on `codex/rehearsal-n-pending-approval`. Rehearsal O findings are in `57cbc7065618ee0860270336c0a0f15515a51afd` and `6e39dc02e20cd714a4fd0ea40540fcbbaf1e6cc2` on `review-evidence`.

- **Grounding.** Explicit and implicit lookups can borrow values from an unambiguous matching discovery record. An unrelated sample supplies shape information only. Lists and keyed maps match entries by identity. Unseen event lookups require a complete explicit fixture or a lookup error. `src/harness/checks.py`.
- **Consistency.** Validation refuses conflicting lookup/results, overlapping fixtures with different outcomes, contradictions between known text references and readings or actions, and payment or approval expectations with unsupported fixture ownership. Explicit no-payment mismatch cases and missing-record error cases still pass. The examiner sees real discovery lookups with their arguments. `src/harness/fixture_consistency.py`, `src/harness/examiner.py`.
- **Policy and test data.** The independent examiner, strict release gate and live safeguards retain their existing code. Saved rehearsal artifacts were left intact. Timing regressions now use explicit coherent synthetic test copies, and older tests that formerly expected an unseen record to take another record's values now expect a refusal.

## Offline verification

**PASS** — 369 tests passed in 342.75 seconds. This is a focused set of whole test files, including pipeline, approval-timing, and examiner fixture coverage. The full suite is assigned to Claude. The Linux test container used the dependencies in verified Linux image `sha256:65136000622fd2a6338a60a48fcb041479c49a2468cf3b56cfce69335e62e255` and the candidate source mounted read-only, with networking disabled.

```text
python -m pytest -q -p no:cacheprovider tests/test_examiner_fixtures.py tests/test_rehearsal_m.py tests/test_rehearsal_n_durable.py tests/test_shared_improvements.py tests/test_review_5f1d853.py tests/test_review_880612e.py tests/test_review_89749a2.py tests/test_pipeline.py
```

| Archive | Raw saved checks accepted / rejected | Final archived app, accepted checks only |
|---|---:|---:|
| M | 4 / 16 | 12 / 12 |
| N | 17 / 6 | 51 / 51 |
| O | 15 / 15 | 45 / 45 |

All four implicated Rehearsal O checks were rejected. The omitted-message and id/text-only variants of R9-3 were also rejected. N's sourced completion rule survived, and its zero-payment expectation and unsupported status prohibition remained invalid. These diagnostic counts apply to the fixtures accepted by the new validator. They do not replace the archived run results or establish readiness for release. [Verification program](verify_archived.py) · [Results](archive-results.txt)

## Remaining limitations

Fixture validation relies on discoverable record identifiers and explicit sender, owner, and lookup facts. It does not determine arbitrary relationships from prose or validate live authorization. Ambiguous or incomplete historical checks need to be regenerated with coherent fixtures. Live model behavior, release, shift, version switch, and hosted verification remain **NOT TESTED** on this candidate.

**Transaction ownership (N3) remains a graded-release blocker.** It and outstanding specialist security verification belong to the authorized workflow. No deployment, rehearsal, model API call, or graded attempt occurred.

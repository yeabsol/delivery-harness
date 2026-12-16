# Review brief for Codex: M2 candidate `856908a`

Frozen on 16 December 2026, 14:21 EAT, branch `m2-pipeline`, not pushed. Image `trp2-harness:m2-856908a` was built from this commit. M1 was approved at `bff5a05`; the M2 code is everything after `7212001`. **Not deployed.** Do not run `docker compose up`: it would replace the live M1 harness.

Please do not rely on the statements below. They say where to look, not that it is right.

## Questions, most important first

| # | Question | Where |
|---|---|---|
| 1 | Can a version be released without a passed gate, or with a rule that has no check? | `pipeline.py`: `_gate`, `verdict`, `_release` |
| 2 | Can money move without the approval it needs, twice, or after the kill switch? | `gateway.py`, `service.py`, `skeleton/app/kit.py` |
| 3 | Can the builder or an app reach checks, keys, world tokens or the examiner's notes? Does the report to the builder give away anything of a test? | `jail.py`, `builder.py`, `pipeline.py`: `_report`, `_mask` |
| 4 | Can a model that may write code also judge it? | `routing.py`: `candidates`, `require_distinct` |
| 5 | Change while live: are open requests finished by the old version, open approvals by the new one, and is `report_change_live` sent only after the switch? | `pipeline.py`: `_change`, `_release`; `apps.py`: `drain`; `checks.py`: `handover` |
| 6 | Is a repeated event, webhook or old request under a new `request_id` without a second effect, also across a change? | `service.py`, `store.py` |
| 7 | An expired request must not start an irreversible action (D36) | `relay.py`, `service.py` |

## New in this commit

- `check_checks` refuses a check that leaves out a yes/no fact, and a call expected while an approval is open unless the check quotes a rule that demands it. **Known limit:** the quote must exist in a rule, but nothing proves that it really demands the call.
- Every mold has an `order` of all rules; what nobody said is listed in `order_defaults`. **Known limit:** a model decides which pairs were left open, so an undeclared choice is possible.
- `_unmoved` ends a build after two corrections without effect on the same check.
- `compose.yaml` gives M2 the volume `harness-data-m2`. The old synthetic orders stay in `harness-data`, untouched.

## Evidence

- Tests: command in `AGENTS.md`; 260 passed, 0 failed on this source, network off. They use scripted models.
- K's saved evidence under the corrected code: `evidence/m2/rehearsals/k_offline_after_fix.txt`
- Rehearsals a to k did not pass: [M2_STATUS.md](M2_STATUS.md). Rehearsal L runs on this image; its result is reported separately.
- Official guide, read again today without the Friday lines: a change names the `product_id`, and `report_change_live` takes `order_id`, `version` and `commit_sha`. The code does this. Over the relay, `webhook_url` and `endpoints` are left out, as the guide says.

# Corrections requested on a3e4265 (from Claude Code's review)

Verdict: **BLOCK for Rehearsal N.** Details, evidence and suggested code are in `README.md` in this folder. The probes run offline in the candidate image.

| # | Fix | Where | Done when |
|---|---|---|---|
| F1 (blocks) | Count effects on cases already answered before the change, from `submit_order` on, including those caused by the "M-1 during the change" deliveries. Fail the change verdict on any of them. Check replies of every case sent during the switch | `scripts/rehearsal_world.py:428–470` | `probe_change.py` reports FAIL with `switch_repeats` naming M-1 |
| F2 | Accept punctuation after the signature: `Juniper Desk[\s.!)\]"']*$` | `scripts/rehearsal_world.py:479` | "… Juniper Desk." is signed; "Juniper Desk: …" is still unsigned |
| F3 (regression) | Accept a 0 code when the same object says success (`status`/`result` in ok, success, done, completed, reset, or a true flag), also for `statusCode` and `exit_code`. Read numbers as HTTP status only under status-like keys, and accept counters such as `records_cleared: 12` | `src/harness/discovery.py:260–266` | The four answers in `reset_cmp.txt` are accepted again. `{"code": 0}`, 302, [302], `{"reset": true, "data": [302]}` and `{"reset": true, "status": 302}` stay refused |
| F4 | `base_for`: exact sample, then a sample whose arguments contain the item's arguments (compared with `_matches`), then the same record id inside any real answer (lists, `{"loans": [...]}`, lookup maps). The template fills only fields that are missing | `src/harness/checks.py:120` | Probes T1b, T1c and T1d give L-900 deposit 4000 and member ana@example.test |
| F5 (minor) | A status code at the start of a string uses the number rule (`"302 Found"`) | `src/harness/discovery.py:279–283` | `"302 Found"` is refused |

F3 and F4 cannot occur in Rehearsal N's synthetic world, but they are needed before a hosted or graded run. Please freeze a new candidate with tests for each row, and send me the commit.

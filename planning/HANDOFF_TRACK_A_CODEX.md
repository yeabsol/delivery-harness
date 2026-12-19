# Track A independent review and corrections

Reviewed `d67563f1b266bf1f0841ee52f8ca7577012e7466` and Claude Code's corrected handoff. Frozen follow-up `9b0fdffda368a602f83e88a150a9695308b7fb52` on `codex/track-a-fixture-corrections`. The original Track A worktree and its notes were preserved.

| Finding | Review | Correction |
|---|---|---|
| TA1, missing owner lookup could fail correct code | Confirmed. `templates.py` previously emitted only units in the chosen bundle. `checks.py:901–905` returns `not_found` when the product makes an unsampled lookup. | `bundles.py:101` and `templates.py:85` project a missing email-keyed list lookup only when discovery shows one consistent owner selector and result shape. The rows are independently looked-up records in the same bundle and include its variants. Existing sampled fixtures take precedence. Unknown, empty, ambiguous or incompatible shapes provide no basis for projection. |
| TA2, numeric string survived validation | Confirmed. `templates.py` parsed a number for comparison but kept the string in both the expected call and the approval event. | `templates.py:129–147` stores the numeric form in both locations after validation. Nonfinite values are refused. |

**PASS — 50 focused tests** in the existing Track A test image with networking disabled. **PASS — three targeted archived O checks** against the final archived app in plain mode. `R2-1`, `R_STATE_17-1` and `R9-3` each had zero missing fixtures. [Focused tests](../evidence/track-a-codex/focused.txt) · [Archived replay](../evidence/track-a-codex/replay.txt)

**PARTIAL — overall Track A evidence.** Archive conversion found 13/20 valid checks in M, 19/23 in N and 18/30 in O, with uncovered rules in all three archives. The three corrected cases were exercised with archived code and local fixtures. The full suite, all archived bench modes and live examiner behavior were not tested for this follow-up. Independent review by Claude Code remains pending.

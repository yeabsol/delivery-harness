# M2 checkpoint: paused on 16 December 2026, about 07:50 EAT

The owner asked for a pause to move and disconnect. **Nothing resumes until the owner says so.** M2 is not finished and has not been reviewed.

## State

| Part | Status | Evidence |
|---|---|---|
| Pipeline code: discovery, mold, plan, builder, examiner, gate, release | Written | `src/harness/`, branch `m2-pipeline` |
| Test suite, scripted models, network off | PASS, 252 of 252 | Run on the files of this commit; only the summary was kept |
| Gate refuses six planted bugs and accepts the correct version | PASS (scripted checks) | `tests/test_pipeline.py` |
| Confinement of builder and app, kill switch, quotas, approval limits, restart | PASS (tests) | `tests/test_pipeline.py` |
| Image `trp2-harness:m2` with Aider | Built, not deployed | Built from the source as it was around 07:00; `src/` has changed since, so rebuild before deploying |
| Full rehearsal with real free models | NOT PASSED | Four attempts, none reached a release: `evidence/m2/rehearsals/` |
| Rehearsal with GitHub | NOT TESTED | No GitHub operation has been made in M2 |
| Codex review of M2 | NOT TESTED | |

## Rehearsals (synthetic client, local Git remotes, no Sim Hours run)

| Run | How far | Why it ended |
|---|---|---|
| a | Did not start | File permissions of the test container |
| b | Implementation | Stopped by me: examiner format and Aider's extra calls needed fixing |
| c | Gate round 1, then a correction | Stopped by me: the gate had refused; most rules had no check because of the old examiner format |
| d | Implementation of the first issue | Stopped for this pause |

Run d keeps its finished discovery (24 questions), mold (9 rules, 1 default), plan (2 issues), first commit and 25 checks covering all 9 rules, in Docker volume `rehearsal-d`.

**Run d cannot simply be continued.** The pipeline resumes after a restart (tested), but the synthetic client lived inside the stopped container, and `scripts/rehearse.py` always opens a new order. Either teach the script to reopen the old order, or start a new rehearsal, which repeats discovery to checks (about 4 minutes and 20 free calls in run d).

## Interrupted or unresolved

1. Run d was stopped while the builder worked. Any model request open at that moment was dropped; if the provider counted it, our ledger does not show it. The stage still reads `running` in the saved database, and the harness marks such stages `interrupted` at its next start. The same holds for b and c.
2. **No strong builder model was available.** `gemini-3.6-flash` answered 429 (quota). `gemini-3.8-flash` needed 250 s once and then timed out. Its one answer changed nothing in `app/logic.py`; it was marked `length` (cut off). Cause not confirmed.
3. Single OpenRouter test calls, all free: `nvidia/nemotron-3-ultra-550b-a55b:free` answered in 3 s, `recursive/flint-v1.1:free` in 28 s, `z-ai/glm-5.3:free` was rate-limited. None is in the builder route yet. D28 names Nemotron as the backup.
4. The Gemini day resets at 11:00 EAT.

## Live harness

Unchanged: container `trp2-week2-harness-1` runs the M1 image `trp2-harness:m1`, with the tunnel. It has no unfinished delivery or background work. Its 14 queued orders are waiting without a build, as M1 does.

**`compose.yaml` already names `trp2-harness:m2` with the pipeline on, so `docker compose up` would deploy M2.** M2 has not passed a rehearsal.

## To resume, after the owner's go-ahead

1. Start Docker Desktop. `docker ps` should show the harness and the tunnel; `http://127.0.0.1:8080/healthz` should answer `ok`.
2. `git switch m2-pipeline` and read this page.
3. Settle points 2 and 3 above: add the backup builder model to `STRONG` in `src/harness/routing.py`, shorten the wait for a slow model, and look at the answer marked `length` (volume `rehearsal-d`, `/data/recordings/implement*`).
4. Run the suite as in `AGENTS.md`.
5. Start a new rehearsal in Git Bash: `HARNESS_MODEL_RECORDINGS=/data/recordings evidence/m2/rehearsals/rehearse.sh e 90`. `q.py` and `state.py` beside it read the records.
6. When one passes: one rehearsal with a clearly synthetic GitHub repository, then evidence, documents, the M2 report with interview preparation, and the Codex review.

Questions for the coordinator: the change path (`report_change_live`) is planned for M3, but the interim rubric due today at 23:00 EAT scores it; and pushing `m2-pipeline`.

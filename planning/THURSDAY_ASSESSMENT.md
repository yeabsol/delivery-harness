# Architecture assessment, Thursday 17 December 2026

Read-only, from Git and saved evidence. Docker was down while this was written, so no test ran for it. Results below come from earlier runs. Docker recovered at 10:19 EAT: see `evidence/docker-recovery/`.

**Recommendation:** continue from `09bfd1f` on a new branch. It already contains the whole M2 pipeline (`d80cdf9` is its ancestor) plus the interim's connection fixes. Nothing needs to be rebuilt.

## The ten duties

| # | Duty | Status | Reusable | Missing |
|---|---|---|---|---|
| R1 | Front door | PASS: contract check 9/9 on the interim | `server.py`, `service.py`, `relay.py` | Repeat the check in pipeline mode |
| R2 | Discovery, mold with marked defaults | PARTIAL: worked with real models on a practice client | `discovery.py`, `mold.py` | Real answer shapes, parallel and follow-up questions: they exist only in `interim.py` |
| R3 | Product repository, issues, commits | PASS on GitHub in rehearsal | `forge.py`, `pipeline.py` | - |
| R4 | Routed stages with a ledger | PARTIAL | `routing.py`, `store.py`, `evidence.py` | Cost of paid calls |
| R5 | Separate examiner, hidden checks, gate | **FAIL: the gate has never passed with real models** | `examiner.py`, `checks.py`, `jail.py` | Refuse contradictory checks; repeated runs of each check; mutation tests |
| R6 | Deployment and health | PARTIAL: scripted models only | `apps.py` | One real release |
| R7 | Deliveries | PARTIAL: proven in the interim, not for a generated app | `service.py`, `gateway.py` | One full shift with a generated app |
| R8 | Change while live | PARTIAL: scripted models only | `pipeline.py` `_change`, `drain` | One real change |
| R9 | Guardrails | PARTIAL | `gateway.py`, idempotency keys | Operator command for the kill switch; approval limit per case |
| R10 | Watching (optional) | NOT TESTED | Exported records | Leave out |

In rehearsal L, 54 of 65 check runs passed. All four checks that still failed contradicted the rules or other checks. The product was not the cause.

## Defects found today by reading the code

1. **The sandbox has no usable model route.** Every route names Gemini, Groq or OpenRouter. With only the Sim Hours keys set, stages find no model, unless a builder or examiner model is set for those stages.
2. **The budget would never stop a paid run.** Paid calls are saved without a cost, and an empty cost counts as zero.
3. **Nobody can press the kill switch.** Only the budget check calls `stop_run`.
4. **A Git address is treated as a folder.** `SIMHOURS_GIT_REMOTE` works only if it is a local path.

## Sandbox

| Need | Status |
|---|---|
| linux/amd64 image, `$PORT`, `SIMHOURS_WORKDIR` | Present; never run under sandbox limits |
| Model service and budget | Defects 1 and 2. Model names and prices are unknown. |
| Git remote | Defect 4. Layout and login are unknown (Q10). |
| Process isolation | Needs Landlock version 4 in the kernel. Without it, neither builder nor apps start. Unknown for the sandbox (Q9). |
| No internet | All packages are in the image. Not tested with the network closed. |

## Model capacity

Today's use was not read: the records are in Docker. Limits are from the providers' pages and headers (14 and 15 December).

| Model | Per day | Use |
|---|---|---|
| Gemini 3.1 and 3.5 Flash-Lite | 500 each | Interviews, customer messages. Run 3 used about 43 calls in total. |
| Gemini 3.6 Flash | 20 | Mold and code. All 8 tries failed in rehearsal L. |
| OpenRouter Nemotron | 50 | Backup for code. 5 of 10 tries worked in L. |
| Groq gpt-oss-120b | 100; 8,000 tokens a minute | Examiner |

- One rehearsal like L used about 45 Lite, 10 Nemotron, 11 Gemini Flash and 5 Groq calls.
- **The builder is the bottleneck:** about four more rehearsals a day.
- **Friday shares today's Gemini quota.** The day changes at 11:00 EAT. Calls after 11:00 today count until Friday 11:00, and Friday's scenario opens at 09:00. Stop real-model rehearsals tonight with at least half the builder quota left.

## Plan

Estimates are elapsed time for my work, including tests. Basis: full suite about 6 minutes, rehearsals J to L 20 to 49 minutes. Codex review time is a guess. Model failures can double step 4.

| # | Step | Time | Done when |
|---|---|---|---|
| 0 | Docker works; interim evidence committed, tagged, pushed | 10 min | The volumes are seen, and the remote has the Run 3 commit |
| 1 | Move the interim's connection and interview fixes into the shared code; save the reason of every handoff | 45 min | Full suite passes on recorded real shapes |
| 2 | Refuse contradictory checks before the gate | 45 min | The four bad checks from L are refused |
| 3 | Approval limit per case, cost of paid calls, operator kill switch | 60 min | Tests pass, then **Codex PASS: this touches money** |
| 4 | Rehearse with real models: build, gate, release, shift, change | 2 to 3 h | One full pass on a fictional client |
| 5 | Sandbox: model routes, Git address, closed network | 60 to 90 min, partly during step 4 | Image runs with the Sim Hours variables only |
| 6 | Repeated runs and mutation tests | 45 min | Deliberately broken products are refused |
| 7 | README, DESIGN, RELEASES, CLAIMS, RESULTS script | 30 min | Every figure has a file |
| 8 | Codex full review and corrections | 60 to 90 min | PASS |
| 9 | Factory contract check, freeze | 20 min | 9/9 in pipeline mode |

**Total 8 to 10 hours.** A start at 11:00 ends between 19:00 and 21:00, with little slack before the 22:00 freeze. If time runs short, cut the optional watching first, then the size of the mutation set. Never cut steps 2, 3 or 8.

**Decision point at 18:00.** If step 4 has no full pass by then, the coordinator decides about a fallback. A direct-answer fallback scores on outcomes, but it does not meet duties R3, R5 and R8 and must be disclosed.

## Questions that need an answer from outside

1. Sandbox model names and prices.
2. Layout and login of `SIMHOURS_GIT_REMOTE`.
3. Kernel version or Landlock support in the sandbox.

## Interview preparation

- **What was built:** an interim returns desk that answered a real shift, and a pipeline that turns interviews into a tested app.
- **Why both:** the pipeline's gate had not passed by Wednesday. The interim delivered honestly, and its limits are written down.
- **How it works:** the model reads the customer's words. Fixed code decides the amount. The gateway lets each payment happen once and asks for approval above the limit.
- **Why the gate matters:** the builder never sees the examiner's checks. The gate refused our product because the checks contradicted each other. We correct the checks openly and do not lower the gate.
- **Likely question, "Did the harness build the change?"** No. The rules were written before the run and switched on by the change order.
- **Requirements:** the interim showed R1, R7 and part of R9. R5, R6 and R8 still need a run with real models.

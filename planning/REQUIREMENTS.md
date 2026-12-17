# Requirement traceability

Sources: the brief (B), interim page (I), final page (F), tutor clarifications of 14 Dec (T).

Status: **Foundation** means M1 built and tested a part of it. **Not started** means no work yet. A requirement becomes **Done** only with evidence from the milestone that owns it. None is Done today.

## The ten harness capabilities

| ID | Requirement | Source | Owner | Status | What exists, and its evidence |
|---|---|---|---|---|---|
| R1 | Front door: MCP server with Factory contract v1 | B, T | M1, M3 | Foundation | Four tools over Streamable HTTP. `tests/test_front_door.py`, `evidence/m1/`. The official contract check has not run. |
| R2 | Discovery through the world's tools, then a mold with marked defaults | B | M2, M5 | Not started | - |
| R3 | A repository per product, with issues, under the harness's identity; commits name issue and run | B | M1, M2 | Foundation | `tests/test_forge.py`, `evidence/m1-final/github.json` |
| R4 | Routed stages and a ledger of every stage run | B | M2, M5 | Foundation | Ledger table only. `tests/test_store.py` |
| R5 | Checks by a separate examiner, hidden from builders, and a release gate | B | M2, M5 | Not started | - |
| R6 | Deployment, health check, known live version | B | M2 | Foundation | Release states and one-live-version rule. `tests/test_store.py` |
| R7 | Traffic channel: deadline, same answer to a repeat, version recorded | B | M1, M3 | Foundation | Tested with a stand-in app. `tests/test_front_door.py`, `tests/test_restart.py`. Version during a switch: `tests/test_corrections.py` |
| R8 | Change while live, with no dropped delivery | B | M3 | Not started | - |
| R9 | Test mode, budget, kill switch, approval limit, customer text as data | B | M2, M3 | Built, waits for review | Test mode: each candidate runs against stand-in services. Budget: `routing.py`. Kill switch: `control.py`. Approval limit: `consent.py`. Customer text: `apps.py`, `reader`. |
| R10 | Watching (optional) | B | M3 | Not started | - |

## Contract details

| ID | Requirement | Source | Status | Evidence |
|---|---|---|---|---|
| C1 | Standard Webhooks signature over `id.timestamp.raw body`, key decoded after `whsec_` | T | Foundation | `tests/test_authentication.py`, including a signature computed by hand |
| C2 | Refuse timestamps more than 300 s off, and repeated ids | T | Foundation | Same file; also after a killed process in `evidence/m1/public_https_after_kill.json` |
| C3 | No incoming bearer token or `X-SimHours-Signature` | T | Foundation | `test_valid_request_needs_no_bearer_token_or_legacy_header` |
| C4 | `describe` within 5 s, `submit_order` within 10 s, `order_status` within 5 s | B | Foundation | Times in `evidence/m1/public_https_before_restart.json` |
| C5 | `deliver` within 60 s, or the scenario's limit (Halden: 120 s) | B | Foundation | `test_slow_app_gets_deferred_before_the_deadline_then_finishes`. How a scenario states its limit is not published; the default is a setting. |
| C6 | The same `order_id` twice is one order | B | Foundation | `test_repeated_orders_are_one_order` |
| C7 | The same `request_id` twice returns the first result and changes nothing | B | Foundation | `test_repeated_request_returns_the_first_result_and_version`, `test_simultaneous_repeats_run_the_app_once` |
| C8 | Factory and app tokens are separate, sent as bearer tokens to the world | B, T | Foundation | `tests/test_world.py` |
| C9 | Every changing call carries an `idempotency_key` | B | Foundation | `test_a_change_without_a_key_never_leaves_the_harness`, `test_a_change_that_cannot_carry_a_key_is_never_sent`, `test_an_uncertain_control_operation_is_not_repeated_by_the_worker_or_a_restart` |
| C10 | Up to 60 questions per order | B | Not started | M2 |
| C11 | `mark_build_complete` and `report_change_live` | B | Not started | M2, M3 |
| C12 | Date rules use `virtual_now` | B | Foundation | `VirtualTime` type; `test_virtual_time_counts_calendar_days` |
| C14 | Invalid `Origin` gets 403 | MCP specification | Foundation | `test_a_supplied_origin_must_be_allowed_and_a_missing_one_is_fine` |
| C13 | Official contract check passes | B, T | Not started | Not released yet |

## Submissions

| ID | Requirement | Source | Owner | Status |
|---|---|---|---|---|
| S1 | Halden Trail run, marked | I | M4 | Not started |
| S2 | Friday run, marked | F | M7 | Not started |
| S3 | Sandbox image: linux/amd64, front door on `$PORT` | F | M6, M8 | Foundation: image runs locally; the sandbox is untested |
| S4 | Sandbox model calls through the given addresses, key and budget | F | M6 | Foundation: settings read; `tests/test_models_and_secrets.py` |
| S5 | Sandbox products pushed to `SIMHOURS_GIT_REMOTE`, files in `SIMHOURS_WORKDIR` | F | M6 | Foundation: work directory used; remote adapter tested locally |
| S6 | Sandbox needs no other internet access | F | M6 | Not started |
| S7 | `README.md`, `DESIGN.md` | F | M6, M9 | README started |
| S8 | `ledger/`, `conversations/`, `deliveries/` | F | M2 to M9 | Automatic export per run exists; no Sim Hours records yet |
| S9 | `RELEASES.md`, `RESULTS.md`, `CLAIMS.md` | F | M9 | Not started |
| S10 | Product repositories and checks repository | F | M2 to M9 | Not started |
| S11 | Links and final commit on the submission page | F | M9 | Not started |
| S12 | Calculation sheets and evidence attached as files, not only linked inside documents | Project manager, 15 Dec | M4, M7 to M9 | Checklist ready: [SUBMISSION_CHECKLIST.md](SUBMISSION_CHECKLIST.md) |

## Rules

| ID | Requirement | Source | Status |
|---|---|---|---|
| L1 | No real money and no real customer data | B | Followed: only synthetic data so far |
| L2 | No personal credentials inside the harness | B | Followed: image and repository contain none |
| L3 | Reachable at an https address | B, T | Foundation: fixed address tested from the laptop's network only |
| L4 | Credit reused work and mark own parts | B | Started in `README.md` |

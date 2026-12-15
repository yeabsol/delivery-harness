# M1 corrective actions

> **Later change:** [M1_FINAL.md](M1_FINAL.md) replaced the `read_only` option described in item 4 with a stricter rule. The test `test_only_a_call_declared_read_only_is_repeated_without_a_key` is now `test_only_a_known_read_is_repeated_without_a_key`. The text below describes commit `4ff6bb2`.

Answers the coordinator's nine approved corrections. Original candidate: `71d307d`. Its evidence in `evidence/m1/` is unchanged.

Every code finding was reproduced on the untouched code of `71d307d` before anything was fixed: 15 of the 18 new tests failed there (`evidence/m1-corrections/reproduction_on_71d307d.txt`). Four of those 15 failed only because the option or function they use did not exist yet: `test_allowed_origins_are_a_setting`, `test_only_a_call_declared_read_only_is_repeated_without_a_key` and the two that use `reconcile`. The missing export (item 7) was therefore confirmed by reading the code: nothing called it. The three that passed cover behaviour that was already right.

All tests below are in `tests/test_corrections.py`. Final run: **109 passed, 0 failed, 0 skipped** (`evidence/m1-corrections/tests.txt`). Planted bugs: **35 of 35 caught** (`planted_bugs.jsonl`), 13 of them aimed at these corrections. The same agent wrote the code, the tests and the planted bugs.

## 1. Serving version

- **Defect, confirmed:** when a request ran out of time, the harness looked up the live version again. After a switch, a request handled by version 1 was answered and stored as version 2.
- **Source:** brief requirement 7; final rubric, Deployment and traffic.
- **Correction:** the version is stored when the attempt starts, and the late answer uses it.
- **Files:** `service.py`, `store.py`
- **Tests:** `test_a_switch_during_a_request_does_not_change_who_served_it`, `test_a_retry_on_the_new_version_is_recorded_without_rewriting_the_answer`. PASS.
- **Limitation:** tested with a stand-in app and release rows written by the test. If version 1 fails and the retry runs on version 2, the first answer still says 1 and the outcome says 2. Both are exported.

## 2. Credentials

- **Defect, confirmed:** a rejected order left its tokens behind. A later accepted order with the same id was then given those old tokens.
- **Source:** brief, factory and app tokens; agreed M1 criterion 9.
- **Correction:** tokens are replaced until an order is accepted, deleted when it is refused or cannot be stored, and cleaned up at start if a crash left them without an order.
- **Files:** `service.py`, `store.py`
- **Tests:** `test_a_rejected_order_leaves_no_tokens_behind`, `test_tokens_stay_consistent_when_storing_the_order_fails_or_the_process_dies`. PASS.
- **Limitation:** relies on one harness process owning the state, which was already a design rule. A crash is imitated by leaving the state a crash would leave.

## 3. Storage permissions

- **Defect, confirmed:** an existing folder, database or side file kept its loose permissions, and links were followed.
- **Source:** agreed M1 security rules.
- **Correction:** before opening, the harness makes its own folder and files private, and refuses links and files owned by another user.
- **Files:** `store.py`
- **Tests:** `test_existing_state_is_made_private_before_it_is_opened`, `test_state_that_is_a_link_is_refused`, `test_a_restarted_harness_repairs_loose_state`. PASS. Also done for real: state made by the `71d307d` image, loosened, killed, then opened by the corrected image (`upgrade_and_export.txt`).
- **Limitation:** a program that already had a file open keeps its access. Permissions are not checked when running directly on Windows; the container is Linux.

## 4. Retries

- **Defect, confirmed:** an HTTP 503 or a "503" tool error was taken as proof that nothing had happened. An action without a key was carried out twice.
- **Source:** brief, service contract and exactly-once rules; safety rubric.
- **Correction:** a call is repeated only with its original key, when the caller declares it read-only, or when it never left the harness. Otherwise the harness raises `WorldOutcomeUnknown`. A tool that takes a key cannot be called without one, or declared read-only.
- **Files:** `world.py`
- **Tests:** `test_an_unkeyed_action_that_reports_an_outage_is_not_repeated`, `test_a_keyed_action_that_reports_an_outage_is_repeated_with_its_key` (both for a tool error and for HTTP 503), `test_only_a_call_declared_read_only_is_repeated_without_a_key`. PASS. One existing test now expects the new, more exact error.
- **Limitation:** the real schemas are unpublished. If a tool changes something but offers no key field, the harness cannot add one, so it sends the call once only (Q22).

## 5. Origin

- **Defect, confirmed:** any `Origin` was accepted.
- **Source:** MCP specification, Streamable HTTP, 2025-11-25 and 2026-07-28: an `Origin` that is present and invalid must get 403. Neither version says what to do when it is missing.
- **Correction:** a supplied `Origin` must be in `HARNESS_ALLOWED_ORIGINS`, which is empty by default. A missing one goes on to the signature check. A refused request does not use up its `webhook-id`.
- **Files:** `auth.py`, `config.py`, `server.py`, `.env.example`
- **Tests:** `test_a_supplied_origin_must_be_allowed_and_a_missing_one_is_fine`, `test_allowed_origins_are_a_setting`. PASS. Also through the public address (`public_https_before_kill.json`).
- **Limitation:** if Sim Hours does send an `Origin`, it gets 403 until that value is added. The log names the refused origin.

## 6. Credentials between services

- **Defect, confirmed:** both services received the whole `.env`. The tunnel held the GitHub and model keys; the harness held the ngrok token. No real credentials existed yet, so nothing leaked.
- **Source:** agreed M1 security rules.
- **Correction:** each service lists its own variables. The ngrok tunnel gets only its token and address; the quick tunnel gets nothing.
- **Files:** `compose.yaml`, new `scripts/check_compose.py`
- **Check:** FAIL on the old file (`compose_before.json`), PASS on the new one (`compose_after.json`). Names inside running containers: `running_containers.txt`.
- **Limitation:** the ngrok container itself has not been started, because there is no token.

## 7. Evidence

- **Defect, confirmed:** nothing called the export. Deliveries did not name their run, files were named by product only, and deliveries for unknown products were left out.
- **Source:** brief, ledger and deliveries; final rubric, Build and traceability.
- **Correction:** the running harness exports within seconds of a change and again when it stops, to `<workdir>/evidence/<kind>/<run>/<product>.jsonl`. Each delivery stores its run. `python -m harness.evidence <workdir>` compares files and database in both directions.
- **Files:** `evidence.py`, `service.py`, `server.py`, `store.py` (database version 2, with an upgrade from version 1)
- **Tests:** `test_records_are_exported_automatically_and_kept_apart_by_run`, `test_reconciliation_notices_changed_missing_and_extra_records`, `test_a_database_from_the_first_version_gains_run_attribution`. PASS.
- **Demonstration:** three local runs with the same request ids gave 6 records in 3 files, matching the database (`upgrade_and_export.txt`). This is synthetic traffic, so it is not in `deliveries/`.
- **Limitation:** the published `deliver` fields name no run, so a delivery gets the run of its product's newest accepted order (Q21). No real stage has run, so the ledger export is proven only by tests.

## 8. Planning wording

- **Confirmed:** `PLAN.md` section 2 (amendment 5), its "Behaviour that must be right" item 6, and decision D10 suggested trying out deferral in Halden run 1.
- **Correction:** reworded. Deferral is decided per request and rehearsed locally, never blanket and never an experiment in a graded run. Scope and milestones are unchanged.
- **Limitation:** `CLAUDE_CODE_PLAN.md` still has the old wording. It is the superseded draft, kept as history.

## 9. Live checks

`.env` held no credentials when this was written.

| Check | Status |
|---|---|
| GitHub repository, issue, commit and push | BLOCKED: no machine account token |
| Two distinct live models | BLOCKED: no model keys |
| Coding adapter unattended with a real model | BLOCKED: no model keys |
| Stable public HTTPS address | BLOCKED: no ngrok token. A temporary address passed again. |
| Reachable from another network | NOT TESTED: needs the fixed address. The temporary one was reached only from this computer. |
| Logs, exports, image and Git free of secrets | PASS for the secrets that exist now (`running_containers.txt`, `secret_scan.txt`). Repeat with real credentials. |

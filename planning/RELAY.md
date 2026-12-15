# Relay transport

15 December 2026. Approved by the coordinator after Check health could not reach the HTTPS address ([HEALTH_CHECK_DIAGNOSIS.md](HEALTH_CHECK_DIAGNOSIS.md)). The cause of that failure is still not confirmed. Code to review: `ea1296b` (`src/` as in `4b575de`), which corrects two defects Codex found in `a2b0d55`. The HTTPS door is unchanged and still works.

## How a message is handled

1. `endpoint_inbox_next` waits up to 20 s for a message.
2. The message is written to `state/relay_inbox.sqlite3`.
3. `endpoint_inbox_ack` is sent while the work starts. Polling goes on meanwhile.
4. The same code as the HTTPS door runs the tool, and the reply is stored.
5. `endpoint_reply` is sent until the relay answers `accepted`, `duplicate`, `expired` or `unknown`.

| If this happens | Then |
|---|---|
| Crash before the acknowledgement | Sim Hours offers the message again after 30 s |
| Crash after the acknowledgement | The stored message is picked up at the next start |
| The reply is lost | It is sent again; the work is not repeated |
| The same `message_id` comes again | It is acknowledged again and gets the stored reply |
| The same order or request comes in a new message, or over HTTPS | The first result is returned |
| The connection drops | It reconnects, with pauses growing to about 30 s |
| The message arrives late | What is left of the deadline, counted from `sent_wall_ms`, is shared between the work, the waits, repeats and the reply. The acknowledgement is always sent first, but the reply does not wait for it when time is short. |
| The deadline has passed | The work is stored and goes on. The answer is `deferred` at once, and a retry gets that same first answer. |

Relay messages carry no signature. The proof is the relay key, sent only over HTTPS. The inbox file holds run tokens until a reply is settled. It is readable only by the harness, is never exported, and then forgets the content.

## Does Halden Trail support Relay?

Yes, according to the published guide. It lists `factory-contract-check`, `halden-trail` and `larkspur-pantry` for endpoints that Sim Hours calls "over HTTPS or Relay", and the tutors wrote in Slack, next to the opening of Halden Trail, that no public address is needed. The assignment page itself needs a sign-in, so the owner checks it before registering.

## Limits

1. **The layout of a `call` is not known, so every Factory call over Relay is refused for now.** The guide names `message_id`, `kind` and `sent_wall_ms` only. The harness reads a call only from exact fields of a layout listed in `VERIFIED_ENVELOPES`, and that list is empty until a schema or a real message proves one. A refused call gets `unrecognized_call`; the log shows its field names, never its values. **Check health works without this. Check contract and every run need it.**
2. **`probe` is not described.** It gets the same answer as `health`.
3. **Webhooks** are stored and answered with an error, because no app handles them yet (M2).
4. **The tests use an imitated relay** that we wrote, so they share our reading of the contract.
5. **Error codes** in replies are ours. The guide gives only the form `{"code": "..."}`.
6. **The laptop's internet connection** is still needed throughout a run.

## Registration and Check health

1. Sim Hours → My agents → Endpoints → New endpoint: contract `factory@1.0.0`, transport **Relay**, no URL.
2. Save the key, which is shown once: `python scripts/save_signing_secret.py`. The input is hidden, and the file is ignored by Git.
3. Wait until the harness log says `relay connected`. No restart is needed.
4. Only then press **Check health**. It has a daily limit, which Check contract shares.

## How the layout can be proven

The owner's saved copies of the official pages were read on 15 December. They do not show the layout either.

0. Look at the **connect snippet** that Sim Hours shows when the endpoint is registered. It may show how a `call` is read. Never copy the key along with it.
1. Read the relay's own `tools/list` once the owner has saved the key. Its schemas may describe the item.
2. Ask Swan or the tutors for the exact fields of an item of kind `call`.
3. Only if both fail: run the official Check contract once as a diagnosis and read the field names in our log. It would fail. This needs the coordinator's approval first.

## The two corrected defects

| Codex's finding in `a2b0d55` | Reproduced | After the correction |
|---|---|---|
| An unrelated field hides a real call | Yes | Unrelated fields are ignored: `test_unrelated_fields_do_not_hide_a_call` |
| Unrelated content starts a tool | Yes, `deliver` would have run | Refused, with 14 layouts tested: `test_nothing_else_starts_a_tool` |
| A delivery that arrived after 59.15 s was answered after its 60 s | Yes: 61.64 s | 59.73 s |
| A health check that arrived late was answered after its 5 s | Yes: 5.12 s, after arriving at 4.1 s | 4.73 s |

The times come from the same script, with 0.4 s for each call to the relay. Codex's own arrival time of 4.6 s is in `test_a_reply_at_the_last_moment_is_still_in_time`, with 0.25 s for each call. If a single call to the relay takes longer than the time that is left, no correction can help.

## Evidence

| What | Result | Where |
|---|---|---|
| Full suite, network off | 202 passed. A first run had one failure: a test that demanded 4.4 s where the contract allows 5 s. Twelve measured runs took 4.04 to 4.07 s, so the test now checks the contract's limit. | `evidence/m1-relay-corrections/tests_final.txt`, `tests_first_run.txt` |
| A process really killed at the acknowledgement | Answered after the restart, one order | `test_a_process_killed_at_the_acknowledgement_answers_after_its_restart` |
| Planted bugs | Earlier: 12 of 12 after one test was strengthened. For the corrected safeguards, a new set of 12: first 10 of 12. The two misses were weak tests, not faults in the code; both tests were strengthened, and the bugs are now caught. The "acknowledged before kept" bug was also repaired and run again, because in the first run it broke the program instead of changing the order. | `evidence/m1-relay/`, `evidence/m1-relay-corrections/planted_bugs_affected.jsonl`, `planted_bugs_missed_then_caught.jsonl` |
| HTTPS door through ngrok | PASS | `evidence/m1-relay-corrections/https_still_works.json` |
| Real relay without a valid key | 401, as expected | Checked 17:21 and 17:29 UTC |
| Official Check health over Relay | NOT TESTED | Needs the owner's registration |

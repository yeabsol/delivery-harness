# Relay transport

15 December 2026. Approved by the coordinator after Check health could not reach the HTTPS address ([HEALTH_CHECK_DIAGNOSIS.md](HEALTH_CHECK_DIAGNOSIS.md)). The cause of that failure is still not confirmed. Code to review: `a2b0d55`; its `src/` is the same as in `b4f718a`. The HTTPS door is unchanged and still works.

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
| Time has passed since `sent_wall_ms` | It counts against the deadline. If it is already too late, the work still gets its full time, so that the retry finds a result. |

Relay messages carry no signature. The proof is the relay key, sent only over HTTPS. The inbox file holds run tokens until a reply is settled. It is readable only by the harness, is never exported, and then forgets the content.

## Does Halden Trail support Relay?

Yes, according to the published guide. It lists `factory-contract-check`, `halden-trail` and `larkspur-pantry` for endpoints that Sim Hours calls "over HTTPS or Relay", and the tutors wrote in Slack, next to the opening of Halden Trail, that no public address is needed. The assignment page itself needs a sign-in, so the owner checks it before registering.

## Limits

1. **The fields of a `call` are not published.** The guide names `message_id`, `kind` and `sent_wall_ms` only. The harness looks for one of the four tool names and, next to it, the object with that tool's required fields. If that is unclear, it replies `unrecognized_call` and logs the field names, never the values. Check health does not test this; the first real call comes with Check contract.
2. **`probe` is not described.** It gets the same answer as `health`.
3. **Webhooks** are stored and answered with an error, because no app handles them yet (M2).
4. **The tests use an imitated relay** that we wrote, so they share our reading of the contract.
5. **Error codes** in replies are ours. The guide gives only the form `{"code": "..."}`.
6. **The laptop's internet connection** is still needed throughout a run.

## Evidence

| What | Result | Where |
|---|---|---|
| Full suite, network off | 179 passed: the 147 earlier tests, unchanged, and 32 new | `evidence/m1-relay/tests.txt`, `tests/test_relay.py` |
| A process really killed at the acknowledgement | Answered after the restart, one order | `test_a_process_killed_at_the_acknowledgement_answers_after_its_restart` |
| Planted bugs | 11 of 12 caught at first. The test for calls that name two tools was too weak; strengthened, it catches the last one. A stricter acknowledge-first bug is caught too. | `evidence/m1-relay/planted_bug*.jsonl` |
| HTTPS door through ngrok | PASS | `evidence/m1-relay/https_still_works.json` |
| Real relay without a valid key | 401, as expected | Checked 17:21 and 17:29 UTC |
| Official Check health over Relay | NOT TESTED | Needs the owner's registration |

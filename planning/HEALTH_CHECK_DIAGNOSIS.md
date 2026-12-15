# Official Check health: endpoint_unreachable

Failed at 17:09:28 UTC (20:09:28 EAT), 15 December 2026. Endpoint `yeabsol-factory-harness`, HTTPS, `https://barcode-bleep-staging.ngrok-free.dev/mcp`. No code was changed.

**Finding:** the failure is in the network or transport between the Sim Hours server and ngrok. No request from the check reached this laptop, so the harness never had anything to answer.

| Question | Result | Evidence |
|---|---|---|
| Did a request reach ngrok's client on the laptop? | No. None between 16:52 and 17:11 UTC. | `evidence/m1-contract/health_check_tunnel_log.json` |
| Did one reach the harness? | No. Its log is empty for that time. | Harness log |
| Was the tunnel connected? | Yes, without a break since 12:44:18 UTC | ngrok log |
| Was the address reachable from outside? | Yes. A phone on another network got 200 from `/healthz` at 17:12:08 and 401, as it should, from `/mcp` at 17:12:55. | Same tunnel log |
| Is the corrected version running? | Yes, the code of `01e2426` | Files compared with the commit |
| Is the new secret loaded? | Yes. The container sees the same file, its format is right, and calls signed with it are accepted. | Signed handshake, 17:12 UTC |
| Do the handshake and `describe` work? | Yes: 200, 202, 200, 200, each under 1 s, with three different `Accept` headers. `contract_version` is `"1"`. | Same |
| DNS and certificate | Two public resolvers agree. TLS 1.2 and 1.3 work and the full chain is sent. | Checked 17:12 UTC |
| ngrok's addresses for the region of the Sim Hours server | All six answer 200 when called from here | Checked 17:14 UTC |

**What this does not show:** why Sim Hours could not connect. Its server may refuse or be unable to reach ngrok addresses, or ngrok may refuse that server. Only Sim Hours' logs, or ngrok's own dashboard, can tell. An external block is therefore likely but not confirmed.

**Separate finding:** the laptop lost its internet connection from 12:37:42 to 12:44:18 UTC. The tunnel came back by itself. During a run, six minutes would cost deliveries on either transport.

## Relay: the minimum needed

The harness would connect out to Sim Hours, so nothing has to reach the laptop. From here, `https://simhours.10academy.org/api/mcp/relay` answers 401 without a key, so it is reachable.

| Part | Change |
|---|---|
| Key | One more secret file, read and hidden like the signing secret |
| `relay.py` (new) | Loop: `endpoint_inbox_next`, `endpoint_inbox_ack`, handle, `endpoint_reply`. At most 4 polls at once; a slow delivery must not stop the polling. |
| Tool calls | Same four tools and same code as HTTPS |
| Repeats | By `message_id`, with the stored first result that `webhook-id` already uses |
| `health`, `probe` | Answered directly |
| `webhook` | Stored and passed on. The app that acts on it is M2. |
| Limits | Reply before the deadline counted from `sent_wall_ms`; at most 64 KiB |
| Connection loss | Reconnect with growing pauses |
| Tests | An imitated relay: repeats, restart, slow delivery, lost connection, wrong key |

No change to the database, the HTTPS door, ngrok or the M2 design. For M2 it removes one part: `webhook_url` is left out, and approval and refund events arrive through the relay, so the app needs no public address.

**Not published:** the exact fields inside a relay `item`. They have to be read from the relay's `tools/list` and from one real health message.

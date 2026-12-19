# Decisions

Newest last. A decision that changes section 2 of [PLAN.md](PLAN.md) needs the owner.

| # | Decision | Why | Revisit when |
|---|---|---|---|
| D1 | Python 3.12, not 3.13 as first proposed | Aider's current release supports 3.10 to 3.12 only. One image should fit both. | Aider is rejected as the coding harness |
| D2 | MCP Python SDK 2.3.0, low-level server | The contract's schemas are unpublished. The low-level server keeps unknown fields instead of dropping or refusing them. | The official schemas arrive |
| D3 | Stateless MCP with JSON answers, no event streams | A restart loses no session, and tunnels that cannot carry event streams still work. | Sim Hours needs streaming |
| D4 | The signature is required on every path and method except `/healthz` | One rule, nothing to forget. Unpublished: whether Sim Hours signs MCP handshake calls too. If not, its calls will be refused and the log will say so. | The contract check runs |
| D5 | A repeated `webhook-id` is refused with 409, after the signature is checked | The tutor's instruction. Checking the signature first stops a stranger from using up ids. **Replaced by D31.** | Q11 is answered |
| D6 | Timestamps must be whole Unix seconds | The library accepts `123.9` but signs `123`, so one signature would fit several headers. | - |
| D7 | The registration secret can come from a file that is read on each request | Sim Hours shows the secret once and then checks `describe`. A restart in between could fail that check. | - |
| D8 | The first stored answer to a request never changes | The contract says a repeat returns the first result. A late result is stored separately as the outcome. | - |
| D9 | Deliveries are identified by product and `request_id` together | Two runs may reuse the same request ids. | The official schema says ids are global |
| D10 | The harness answers `deferred` at 80% of the deadline, or 10 s before it, whichever is later | Leaves time for the network. The app keeps working. | The official contract says otherwise |
| D11 | A delivery for a product with no live release is `rejected`, with no version | Saying `handled` or `deferred` would claim an app that does not exist. | The contract check expects something else |
| D12 | Run tokens are in their own database file, readable by the harness user only | The main database can then be exported as evidence. | - |
| D13 | A call that changes the world needs an idempotency key; a lost answer is retried only when there is one | Otherwise a retry could act twice, or use up a question. | The service schemas show another rule |
| D14 | The GitHub token is refused if it belongs to any account other than the configured machine account | A personal token would make product work look as if a person made it. | - |
| D15 | Build hashes are locked (`--require-hashes`) | A download arrived damaged during M1 and the hash check caught it. | - |
| D16 | ngrok for the fixed address, Cloudflare quick tunnel for short tests | The quick tunnel needs no account, but its address changes. It also refuses clients that call themselves `Claude-User` (HTTP 403). | - |
| D17 | Commits by the development agent carry its own name | No Git identity was set on this computer, and the owner's email should not be published without being asked. | The owner chooses an identity |
| D18 | A request is credited to the version that was handling it when the answer was given. If a later attempt finishes on another version, the outcome names that one and the first answer stays as it was. | Brief requirement 7: a repeat gets the first result, and every delivery names its version. | - |
| D19 | Tokens are replaced until an order is accepted, deleted if it is refused, and never touched afterwards. Orphans are removed at start. | The two databases cannot share one transaction. | - |
| D20 | State files with loose permissions are repaired; links and files of another user are refused | Repair is safe for our own files. A link could lead the tokens elsewhere. | - |
| D21 | Only keyed calls, known reads, and calls that never left are repeated. Anything else raises `WorldOutcomeUnknown`. Replaces the part of D13 about 503. How reads are known: D25. | An error does not prove that nothing happened. | The official schemas mark safe tools |
| D22 | A supplied `Origin` must be in `HARNESS_ALLOWED_ORIGINS`, which is empty by default; a missing one is fine | The MCP transport specification requires 403 for an invalid Origin and says nothing about a missing one. | Sim Hours turns out to send one |
| D23 | Each Compose service lists its variables; `.env` is not passed whole | The tunnel held the GitHub and model keys. | - |
| D24 | Evidence goes to `<workdir>/evidence/<kind>/<run>/<product>.jsonl` every few seconds after a change and at shutdown | Records survive a crash, and runs never share a file. The run of a delivery: D27. | The official schema names a run |
| D25 | A service without a key field is sent only if the world marks it as a read or it is on the client's `reads` list; otherwise it is refused | The contract says every change takes a key. Refusing an unknown call is safer than sending a change that cannot be repeated safely. | The world marks its tools, or the schemas arrive |
| D26 | `ask_person`, `mark_build_complete` and `report_change_live` are recorded on disk before they are sent, and never sent twice. An uncertain one stops the worker. | The contract gives them no key, so only the harness can prevent a repeat. | The official schemas show a key |
| D27 | A delivery belongs to the run whose release was live when it arrived, or to the product's first order before any release | A queued order has not changed what is serving. | Q21 is answered |
| D28 | Candidates that passed a live check: builder `gemini-3.6-flash` or `qwen3.8-27b`, examiner `gpt-oss-120b`, backup Nemotron 3 Ultra on OpenRouter, coding harness Aider | Free, and different models. Gemini 3.8 Flash was too slow today. The choice for M2 is the coordinator's. | M2 |
| D29 | Stay with this computer and ngrok; use Relay only if necessary | Both are allowed, and ngrok already works. Coordinator's decision. | ngrok fails, or the address cannot be reached from outside |
| D30 | Keep recording tokens, time and cost for every model call, although the hosted runs do not score cost | The sandbox and code submissions do. Coordinator's decision. | - |
| D31 | A repeated `webhook-id` gets the first result; the same id with another request is refused with 409 | Official contract and the tutors' message of 15 Dec. Details: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md). | The contract changes |
| D32 | Official Check health replaces the manual test from another network | It tests the same thing with Sim Hours' own signature. Coordinator's decision. | - |
| D33 | Use Relay as the active transport; keep the HTTPS door | Sim Hours could not reach the HTTPS address, and Relay needs no incoming connection. Coordinator, 15 Dec. [RELAY.md](RELAY.md) | Relay fails |
| D34 | Read a relay call only from its published fields, `tool` and `args`, and refuse all others | Recognising calls by their content let unrelated fields hide or start a tool (Codex). The fields come from the relay's own `tools/list`. | Sim Hours changes them |
| D35 | `deliver` answers `rejected` when no product is live | It fits the schema, and a successful answer would be false. Coordinator, 16 Dec. | Check contract refuses it |
| D36 | A request that arrives already expired must not start an irreversible action until M2 has a verified rule for it. Late recovery never runs the tool again. | Coordinator, 16 Dec. M1 has no real actions, so **M2 must build this before it connects any.** | M2 defines the rule |
| D37 | M1 is closed. Its history is pushed with its authors and commit ids unchanged, and M2 starts. | Coordinator, 16 Dec, after 9 of 9 contract checks | - |
| D38 | Codex develops and Claude Code reviews Codex's new work: [HANDOVER_TO_CODEX.md](HANDOVER_TO_CODEX.md) | Coordinator, 16 Dec, because of the interim deadline. | The coordinator decides otherwise |
| D39 | Stop sandbox development; keep the branch `sandbox-compatibility`; keep the documentation and submission requirements for now: [SCOPE_UPDATE_NO_SANDBOX.md](SCOPE_UPDATE_NO_SANDBOX.md) | Lead tutor, 17 Dec, 14:53 EAT: no sandbox will be provided. Coordinator's decision. | The revised official instructions |
| D40 | An approval is a record of case, action, amount, currency, policy version and decision, written by the harness. A case keeps the policy under which it was opened, unless a confirmed rule of the client moves it. | Coordinator, 17 Dec, after Codex's review of `880612e`. [HANDOFF_REVIEW_880612E.md](HANDOFF_REVIEW_880612E.md) | The client's policy says otherwise |
| D41 | Diagnostic runs with real models and synthetic services are allowed before the review ends, and are marked as diagnostic. Release evidence, deployment and graded runs still wait for it. | Coordinator, 17 Dec | - |
| D42 | The decision point for readiness is 22:30 EAT. | Coordinator, 17 Dec | - |
| D43 | Nemotron writes the code in Rehearsal M, and Gemini Flash gets at most 4 calls per model. | Friday's quota has to be preserved (coordinator). In the diagnostic, Nemotron passed all 39 runs at the first try. | Rehearsal M shows that it is too weak |
| D44 | Only free models are used, also if a budget is set. | Coordinator, 17 Dec: several paid calls at once could pass the budget. Details: [HANDOFF_REVIEW_5878C6F.md](HANDOFF_REVIEW_5878C6F.md) | Each call reserves its highest price first |
| D45 | A payment follows the policy of the case of its record and that of its event. If they differ, both must be satisfied. | Coordinator, 17 Dec, after the review of `76dc578`. Details: [HANDOFF_REVIEW_76DC578.md](HANDOFF_REVIEW_76DC578.md) | The client says that older cases move to the new policy |
| D46 | A payment needs a proven connection between its event and its record, the client's channel and approver, and converted units. What is not settled goes to a person. | Coordinator, 18 Dec, after Codex's review of `8d53235`. Details: [HANDOFF_GRADED_BLOCKERS.md](HANDOFF_GRADED_BLOCKERS.md) | Too many honest payments are held |
| D47 | Claude coordinates, Claude Code implements, Codex reviews, ChatGPT is second reviewer. The author of a change never approves it. | Owner, 18 Dec, 16:29 EAT | The owner decides otherwise |
| D48 | No sandbox image is prepared. Section 5.2 of the coordinator handover is out of date. | Tutor message relayed by the owner on 18 Dec: no sandbox evaluation this week; submit like the interim. It confirms D39. | New official instructions |
| D49 | `5606265` is ready for the isolated Rehearsal P: PASS WITH NOTES. Not for a graded run. | Claude Code, who did not write it: `evidence/independent-review-5606265/` on `review-evidence` | - |
| D50 | Plan for three Larkspur attempts, not five. | The endpoint page says 5 left, the Play card says 3. | The tutor answers |

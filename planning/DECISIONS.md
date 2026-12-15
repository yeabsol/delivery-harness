# Decisions

Newest last. A decision that changes section 2 of [PLAN.md](PLAN.md) needs the owner.

| # | Decision | Why | Revisit when |
|---|---|---|---|
| D1 | Python 3.12, not 3.13 as first proposed | Aider's current release supports 3.10 to 3.12 only. One image should fit both. | Aider is rejected as the coding harness |
| D2 | MCP Python SDK 2.3.0, low-level server | The contract's schemas are unpublished. The low-level server keeps unknown fields instead of dropping or refusing them. | The official schemas arrive |
| D3 | Stateless MCP with JSON answers, no event streams | A restart loses no session, and tunnels that cannot carry event streams still work. | Sim Hours needs streaming |
| D4 | The signature is required on every path and method except `/healthz` | One rule, nothing to forget. Unpublished: whether Sim Hours signs MCP handshake calls too. If not, its calls will be refused and the log will say so. | The contract check runs |
| D5 | A repeated `webhook-id` is refused with 409, after the signature is checked | The tutor's instruction. Checking the signature first stops a stranger from using up ids. **Risk:** see Q11 in [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md). | Q11 is answered |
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
| D16 | ngrok for the fixed address, Cloudflare quick tunnel for short tests | The quick tunnel needs no account, but its address changes. It also refused a client that identifies as an AI crawler (HTTP 403). | The owner's ngrok account gives no fixed address |
| D17 | Commits by the development agent carry its own name | No Git identity was set on this computer, and the owner's email should not be published without being asked. | The owner chooses an identity |
| D18 | A request is credited to the version that was handling it when the answer was given. If a later attempt finishes on another version, the outcome names that one and the first answer stays as it was. | Brief requirement 7: a repeat gets the first result, and every delivery names its version. | - |
| D19 | Tokens are replaced until an order is accepted, deleted if it is refused, and never touched afterwards. Orphans are removed at start. | The two databases cannot share one transaction. | - |
| D20 | State files with loose permissions are repaired; links and files of another user are refused | Repair is safe for our own files. A link could lead the tokens elsewhere. | - |
| D21 | Only keyed calls, calls declared read-only, and calls that never left are repeated. Anything else raises `WorldOutcomeUnknown`. Replaces the part of D13 about 503. | An error does not prove that nothing happened. | The official schemas mark safe tools |
| D22 | A supplied `Origin` must be in `HARNESS_ALLOWED_ORIGINS`, which is empty by default; a missing one is fine | The MCP transport specification requires 403 for an invalid Origin and says nothing about a missing one. | Sim Hours turns out to send one |
| D23 | Each Compose service lists its variables; `.env` is not passed whole | The tunnel held the GitHub and model keys. | - |
| D24 | Evidence goes to `<workdir>/evidence/<kind>/<run>/<product>.jsonl` every few seconds after a change and at shutdown | Records survive a crash, and runs never share a file. A delivery belongs to the run of its product's newest accepted order, because the published `deliver` fields have no run id. | The official schema names a run |

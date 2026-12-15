# TRP2 Week 2: Agreed project plan

**Final agreement v1.0, timeline v0.3.** Saved Tuesday 15 Dec 2026. All times are EAT (UTC+3).

This is the single source of truth for ChatGPT, Claude Code, Codex and the project owner. It replaces `CLAUDE_CODE_PLAN.md`, which is kept only as history.

| Item | State |
|---|---|
| Planning agreement | ChatGPT approved; Codex approved (as reported by the owner); Claude Code AGREE |
| Implementation | **M1 only**, authorized by the owner on 15 Dec 2026. M2 needs a new approval. Status: [PROGRESS.md](PROGRESS.md) |

**Rules for this file**

- Order of authority: tutor clarifications, then the official documents, then the final agreement in section 2, then the rest of this file.
- The owner approves any change to section 2. Other corrections are recorded in the change log at the end.
- A milestone or requirement is marked done only with a link to its evidence.

## 1. What this is based on

Read in full: the brief, the interim page, the final page, and seven Slack screenshots of tutor clarifications from 14 Dec. The owner confirmed that the two `Mine` documents hold nothing required.

**Not seen:** the full contract with JSON schemas, the contract check, the sandbox limits and the run quotas. The tutor says the contract will be shared and the platform changes are not yet released.

### Tutor clarifications (they override the brief)

| Topic | Tutor's answer | Effect on this plan |
|---|---|---|
| Signature | Standard Webhooks: headers `webhook-id`, `webhook-timestamp` (Unix seconds) and `webhook-signature: v1,<base64 HMAC-SHA256>`, over `{webhook-id}.{webhook-timestamp}.{raw request body}`. The key is the base64-decoded part of the secret after `whsec_`. | **Replaces** the brief's `X-SimHours-Signature`. Use a Standard Webhooks library on the raw body. |
| Bearer token | None on calls to the harness. Factory and app tokens are bearer tokens for calls to the world. | **Replaces** the brief's bearer header. Requiring one would reject every call. |
| Freshness | Reject timestamps more than 300 s off. A repeated `webhook-id` gets the first result (corrected 15 Dec by the official contract). | Store ids and results so the rule survives a restart. |
| Transport | MCP over Streamable HTTP. | Confirmed. |
| Extra world fields | `webhook_secret`, `inbound_url`, `inbound_secret`, plus the app's webhooks and health checks, will be in the full contract. | May change how live events reach the app. Not designed until the schema arrives. |
| Contract check | Calls every tool, repeats one delivery and one event, and sends a change order. **Not live yet**; it will be announced with Harness registration. | Cannot be a condition for finishing M1. |
| Registration | The Harness option depends on Sim Hours changes not yet in production. | External blocker for every Sim Hours run. |
| Repository | Start a new harness repository. The Week 1 plugin is optional. | New repository; plugin not used. |
| Hosting | Public HTTPS address for Wednesday and Friday: a server, or a machine behind a tunnel such as Cloudflare Tunnel or ngrok. Sim Hours runs the image for the sandbox. | The owner chose this computer behind a tunnel (Q4). |
| No-app run | The score is compared with it, so the app has to beat it. | Confirmed. |

### Project manager clarifications, 15 Dec 2026

| Topic | Confirmed | Effect on this plan |
|---|---|---|
| Attachments | Graders cannot open links inside documents. Attach calculation sheets and evidence files. | [SUBMISSION_CHECKLIST.md](SUBMISSION_CHECKLIST.md) |
| News | Outages and deadline changes appear in #all-announcement | The owner checks it each morning, before each run and before submitting |
| Transport | HTTPS and Relay are both allowed | Relay is active since the evening of 15 Dec, HTTPS is kept: [RELAY.md](RELAY.md). Later Slack clarifications: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md). |
| Models | Sim Hours supplies none for the hosted Halden and Friday runs | Our own keys. The gateway is no longer a way out for these runs. |
| Cost | Cost per delivery is not scored in the hosted runs | Still recorded: the sandbox and code submissions need it |
| Direct model answers | Allowed for Wednesday's interim | Contingency only. The automated Halden build stays the main approach. |
| Harness identity | A separate GitHub account with its own token is enough | Confirms Q6. Already in place. |
| Runs | Up to three per scenario; the marked one is graded | No change |

Labels used below: **[Brief]** means an official document says it. **[Proposal]** is a design choice. **[Unknown]** must be answered, not assumed.

**This machine:**

| Item | State |
|---|---|
| Docker | 29.10 installed, engine not running |
| Node, Python, Git, Claude Code | 22.17, 3.14, 2.56, 2.1.332 |
| Codex | Desktop app installed; `codex` command not on PATH |
| `gh` | Not on PATH |
| Tailscale | Running and signed in to a tailnet; owner not checked |
| Tunnel tools | ngrok and cloudflared not installed |
| Ownership | Personal computer, confirmed by the owner. A work or school account is registered on it; the harness must not use that account or its files. |
| Power | Battery present. Never sleeps on mains; sleeps after 10 minutes on battery |
| Processor, memory, disk | 4 cores; 16 GB RAM with only 1.9 GB free when checked; 225 GB disk free |
| Project folder | Empty, not yet a Git repository |

## 2. Final agreement v1.0

### Roles

| Who | Role |
|---|---|
| ChatGPT | Main project coordinator |
| Claude Code | Main coding and implementation agent |
| Codex | Independent reviewer and compliance auditor |
| Project owner | Final decision-maker |

### Timeline v0.3

| Milestone | Target completion | Status |
|---|---|---|
| M0 Planning agreement | Tue 15 Dec, 09:00 | Agreed and authorized; accounts pending |
| M1 Foundation | Tue 15 Dec, 14:00 | Not complete: waiting for accounts and Codex review |
| M2 Automated build pipeline | Wed 16 Dec, 01:00 | Not started |
| M3 Integration and interim readiness | Wed 16 Dec, 15:00 at the latest | Not started |
| M4 Interim submission | Wed 16 Dec, 19:00 | Not started |
| M5 Generalization verification | Thu 17 Dec, 16:00 | Not started |
| M6 Sandbox readiness | Thu 17 Dec, 22:00 | Not started |
| M7 Friday scenario | Fri 18 Dec, 09:00–18:00 | Not started |
| M8 Sandbox run | Fri 18 Dec to Sat 19 Dec, 12:00 | Not started |
| M9 Final audit and submissions | Sat 19 Dec, 19:00 | Not started |

**Official deadlines:** Wednesday 16 and Saturday 19 December, 23:00.

### Mandatory amendments

1. Use the owner's laptop with a public HTTPS tunnel. No VPS is required.
2. Apply Standard Webhooks authentication and MCP Streamable HTTP.
3. Complete local duplicate and change-order rehearsals before the official contract check.
4. Complete independent Codex verification before the first graded attempt.
5. Keep existing applications serving traffic during change builds.
6. Prove genuine examiner isolation from both builders and generated applications.
7. Design the harness to be client-independent from M1. M5 verifies generalization rather than introducing it.
8. Verify actual runtime coding harnesses, model access and quotas during M1 and M2.
9. Treat Aider, Gemini and Groq as candidates until compatibility is demonstrated.
10. Treat five-minute deployment, six model calls, memory targets and mutation-detection percentages as internal targets rather than official requirements.
11. Preserve all mandatory requirements, four submissions, 17 rubric criteria and grading gates.
12. Maintain evidence, documentation and requirement traceability throughout development.
13. Do not treat unresolved external specifications as confirmed facts.
14. Platform delays must not prevent independent foundation work.
15. Do not mark any requirement complete without actual supporting evidence.

### How Claude Code reads two of them

Reported to the owner and coordinator when agreeing; neither changes the wording above.

- **Amendment 5.** The old version answers every delivery during a change build. It may answer `deferred` when the change affects the decision, because tickets opened after the change must follow the new policy. Deferral is decided for one request at a time, never for all of them, and graded runs are not used to try it out.
- **Amendment 6.** Builder, generated apps and examiner each get separate restricted access. Whether the sandbox allows several Linux users is unknown, so isolation is proven locally first.

## 3. Questions that need an answer

### For the project owner

| # | Question | Why it matters | Answer or recommendation |
|---|---|---|---|
| Q1 | Tutor clarifications | **Answered.** | Closed. |
| Q2 | Is Harness registration released? | **Answered: not yet.** Every Sim Hours run depends on it. | Watch #all-week-2 and forward the announcement and the full contract as soon as they appear. |
| Q3 | Which model access can the harness use? | The harness may not contain personal credentials. | **Answered: free tiers only.** See "Models on free tiers" in section 4. The owner creates one Google AI Studio key and one Groq key, not from the work account. |
| Q4 | Where will the harness run? | Decides the address and the outage risk. | **Answered: this computer**, behind a tunnel. See the hosting rules in section 4. |
| Q5 | Does an employer own or restrict this computer? | A tunnel makes a service on it publicly reachable. | **Answered: no.** It belongs to the project owner. |
| Q6 | How does the harness get its own GitHub identity? | It must create repositories, issues and commits itself. The brief gives a GitHub App only as an example. | **Answered: one machine account**, created by the owner and used only by the harness. An organization and App are not possible. |
| Q7 | Must repositories be public, or can Parrot be given access to private ones? | Public checks would be readable by builders. | Keep checks private during runs and grant access at submission. |
| Q8 | What hours can you work, and when are the Parrot interviews? | Three of the four submissions have an interview, and only you can sit it. | The schedule assumes 08:00 or 09:00 starts and one 01:00 finish on Tuesday night. |

### For the tutors or Sim Hours

| # | Question | Why it matters |
|---|---|---|
| Q9 | **Sandbox:** When does it accept images? How many attempts, how long is each, and do they use the 3-run limit? What are the CPU, memory, disk and time limits? Which models are offered? May the container use several Linux users? | Sets the M8 schedule and how checks are hidden from builders. |
| Q10 | **Sandbox records:** Does `SIMHOURS_GIT_REMOTE` accept several repositories? How should issues be represented on a plain Git remote? Can we retrieve the remote, container log and delivery records afterwards? | The code submission asks for delivery records for every submitted Sim Hours run. |
| Q11 | **Retries:** does a retry get a new `webhook-id`? | Answered 15 Dec: no. It gets the first result. |
| Q12 | **Release date:** When will registration, the contract and the contract check be live, and will Wednesday's deadline move if they are late? | Decides whether Wednesday's plan is possible. |

### Rule questions raised in Slack

Another trainee asked twelve questions at 19:53. The screenshots show no reply. Where the brief points to an answer, this is Claude Code's reading, **not a confirmed rule**:

| Question | What the brief suggests |
|---|---|
| Is day 45 inside the holiday window? | Yes, by the day-0 rule. |
| Does exactly $150 need approval? | No. R10 exempts the exact limit, and "everything else stays the same". |
| A ticket opened before the change, approved after it? | Old policy. Only "tickets opened after the change follow it". |
| Is the $8 label fee a separate charge? | No. It is deducted from the refund or credit (E1, E3). |
| E3: issue the credit immediately? | No. Offer it and wait for the customer. |
| E4: order the replacement immediately, or only offer it? | Unclear. |
| Rejected approvals, the "routine" ticket definition, retry counts, payload and service schemas | Not stated. |

Our harness should ask the Halden personas about the unclear rules, plus two more:

- **Credit cap.** R6 says a credit never exceeds what was paid. The change-order example offers $167.20 on boots that cost $160. The example appears to put the 10% bonus outside the cap.
- **Day 46 to 60.** For holiday orders, the change extends full refunds to day 45 but does not restate the late-return range.

## 4. Architecture

### Development is separate from runtime

| | Development team | Runtime harness (the product being graded) |
|---|---|---|
| Who | Claude Code writes, Codex reviews, ChatGPT coordinates, owner decides | Discovery, builder and examiner agents started by the harness |
| Works on | Harness repository only | Product and checks repositories only |
| Identity | Owner's Git account | Separate GitHub machine account (Q6) |
| Credentials | Personal logins | Dedicated keys or the Sim Hours gateway |

**Hard rule:** no person or development agent edits a product repository, mold, issue, generated check or ledger entry. If a product is wrong, we fix the harness and it rebuilds.

### Components [Proposal]

```
Sim Hours --HTTPS--> Front door (MCP, 4 tools)
                       |-- orders --> Stage runner: discover > mold > plan > implement
                       |                            > examine > gate > deploy
                       |                 |-- builder (no Git or world credentials)
                       |                 |-- examiner (different model, private checks)
                       |                 '-- SQLite: orders, ledger, deliveries, releases
                       '-- deliver --> Traffic router --> live app version (v1 | v2)
                                                             |
                             World gateway <-----------------'
                             (holds app token, budget, kill switch, effect log)
                                       |
                                       '--> live services, or a test stub
```

| Choice | Reason |
|---|---|
| One Python 3.12 service with the MCP SDK, in one Linux/amd64 image | Least to build and explain. The same image serves Wednesday, Friday and the sandbox. |
| SQLite, no queue or separate database | One host and modest traffic; survives restarts if stored on a volume. |
| App versions run as local processes on their own ports | The sandbox runs apps inside the same container, so Docker-in-Docker cannot be relied on. |
| Products start from a small harness-owned skeleton | Retries, state and effect logging come tested. The builder writes only client-specific logic. Disclosed in the README. |
| Rules in code; a model only reads the customer's intent | Repeatable decisions and low cost per delivery. |
| Two runtime adapters: a coding CLI for building, a direct API call for discovery and examining | Meets "routed to a coding harness and a model" without a plugin system. Aider is the candidate CLI because it accepts any OpenAI-compatible address; its unattended mode is tested in M1. Claude Code is not used at runtime, because no free API access to it was found. |
| World gateway between apps and services | One place to enforce idempotency keys, budget, kill switch and approval limits. The same part, with a stub behind it, runs the checks. |

### Models on free tiers

Limits read from the providers' pages on 14 Dec 2026:

| Candidate | Published free access | Intended role, once tested |
|---|---|---|
| Google Gemini API | Gemini 3.8 Flash and 3.6 Flash are free of charge. Their limits for this account are below. Ethiopia is supported. Free content is used to improve Google's products. | Builder and discovery |
| Groq | `gpt-oss-120b`: 10 requests/min, 100/day, 8K tokens/min, 200K/day. The page is unclear whether these are the free or the paid base limits. | Examiner, so checks come from a different model |
| OpenRouter | `:free` models: 20 requests/min, 50/day | Emergency backup |
| Sim Hours gateway | Not supplied for the hosted Halden and Friday runs; always supplied in the sandbox | Sandbox only |

**Gemini limits for this account**, read by the owner in AI Studio on 15 Dec 2026 (`evidence/m1-final/gemini_account_limits.json`). The project has no billing account.

| Model | Requests/min | Tokens/min | Requests/day | Candidate use in M2, after a compatibility test |
|---|---:|---:|---:|---|
| Gemini 3.6 Flash, 3.8 Flash, 4 Hydrogen | 5 each | 250K each | 20 each | Few, large build calls |
| Gemini 3.5 and 3.1 Flash Lite | 15 each | 250K each | 500 each | Simpler tasks: reading unclear customer messages, drafting questions |
| Gemma 4 26B and 31B | 30 each | 16K each | 14,400 each | Many small tasks with short input |

Only Gemini 3.6 Flash, 3.8 Flash and 3.5 Flash Lite have answered us so far. With 20 requests a day, one model cannot carry repeated builds, so M2 must spread stages over models and count requests before a run starts.

Not usable: GitHub Models (retired 30 July 2026), Mistral's free mode (API calls fail without credits) and Cerebras (needs a payment method).

Design consequences:

1. **Few, larger calls.** The builder gets the skeleton and a focused issue and returns small edits. A long agent loop would use up the daily quota.
2. **The examiner works one rule at a time**, because 8K tokens per minute does not fit a whole mold with its checks.
3. **A quota manager** tracks use per provider, spaces requests, and reserves enough for the shift and the change before a run may start.
4. **A change uses at most 6 model calls** and only rebuilds checks for the affected rules (internal target).
5. **The live app calls a model only for unclear messages**, at most once per ticket, and stores the answer. Clear cases and all arithmetic use code. If no model is available, the ticket goes to a person.
6. **Rehearsals mostly replay recorded model answers**, so testing does not use up the next run's quota.
7. **One account per provider.** We do not open extra accounts to get around limits.
8. **Only fictional data** goes to free tiers, never secrets or tokens.

**Go/no-go test, Tuesday evening:** build one small product and one change within the free limits. If the change takes more than 5 minutes, or a full run needs more than a day's quota, the owner chooses between a small paid budget or accepting a lower score for a late change. Sim Hours supplies no models for these runs.

### GitHub identity without an App

- GitHub allows one free machine account besides a personal account. A person must create it with its own email address, and it may be used only for automated tasks.
- The harness uses that account's access token. GitHub documents that a classic token with the `repo` scope can create private repositories. Set it to expire soon after grading.
- That token can reach every repository in the account, including the checks. Only the harness service holds it; the builder, examiner and product apps never receive it.
- Nobody signs in to that account to create issues, repositories or commits by hand.
- The owner's personal account holds the harness repository. Its token is never given to the harness, because that would break the "no personal credentials" rule and make product work look as if a person made it.

### Hosting on this computer

- **Only the front door is public.** The tunnel points to that one port. Apps, databases and the checks store stay private inside the container.
- **The address must stay the same.** Cloudflare's quick tunnels get a new address on every start and are meant for testing, so they are for emergencies only. Choose between ngrok and a named Cloudflare Tunnel in M1 by testing which gives the owner a fixed address.
- **Power:** stay plugged in with a full battery before each run, turn off sleep on battery for the run, and keep the lid open.
- **Memory:** close other heavy programs and have at least 6 GB free before a run (internal target). Docker needs room for the harness, two app versions and the builder together.
- **Internet:** keep a phone hotspot ready, and rehearse switching to it once.
- **No interruptions:** pause Windows updates and avoid restarts during runs.
- **Automatic restart:** the container and tunnel restart by themselves, and saved state makes repeated requests safe.

### Behaviour that must be right

The harness contains no client-specific rules or wording from M1 onwards. Client facts live only in the mold and product.

1. **Duplicates at two levels.** The router stores the first result for each `request_id`; a retry during processing waits for that result. Money actions use keys built from ticket, line and action, because Sim Hours re-sends old requests under **new** ids.
2. **Deadlines.** Before the deadline the app answers `deferred` and finishes in the background. Default 60 s; Halden 120 s.
3. **Service failures.** Retries reuse the same idempotency key. Work outlasting the deadline goes to a saved queue.
4. **Change while live.** Start v2, check health, switch new traffic, let v1 finish its open requests, then stop v1. Both versions share case state, so an approval requested by v1 can be completed by v2.
5. **Old cases keep old rules.** Each case stores the policy version in force when it opened, unless the client says otherwise.
6. **Requests arriving while a change builds.** The old version keeps serving. A single request may be answered `deferred` only when its own decision depends on the change or cannot be finished in time, and it is then completed. There is no blanket deferral. This behaviour is settled in local rehearsals, not tried out in a graded Halden run. How Sim Hours scores a deferral is **[Unknown]**.
7. **Hidden checks.** Checks live in a private repository and a directory that neither the builder's nor the generated apps' Linux user can read. Failures return the rule and observed behaviour, never the check. Recorded read attempts by the builder and by a generated app prove the block. If the sandbox allows only one user, the builder gets file tools restricted to its workspace, and generated code runs only after the checks leave the container's readable disk.
8. **Real clock for records.** Commits and ledger entries use real UTC time. Using virtual time could date Friday commits before Friday 06:00 UTC and trigger the rubric gate.

## 5. Milestones

Hours are focused work, including agent run time and review. The total is about 65 hours, including a half-hour contract check that runs whenever it is released. Tuesday and Thursday have almost no slack.

| Milestone | Window (EAT) | Hours |
|---|---|---:|
| M0 Agreement and accounts | to Tue 09:00 | 3 |
| M1 Foundation | Tue 09:00–14:00 | 5 |
| M2 Build pipeline | Tue 14:00–Wed 01:00 | 11 |
| M3 Integration and interim readiness | Wed 08:00–15:00 | 7 |
| M4 Interim submission | Wed 15:00–19:00 | 4 |
| M5 Generalization verification | Thu 08:00–16:00 | 8 |
| M6 Sandbox readiness | Thu 16:00–22:00 | 6 |
| M7 Friday scenario | Fri 08:15–18:00 | 9.75 |
| M8 Sandbox submission | Fri afternoon–Sat 12:00 | 4 + waiting |
| M9 Audit and submission | Sat 12:00–19:00 | 7 |

Both submission days keep four hours of buffer before the 23:00 deadline.

### M0: Agreement and accounts (3 h)

- Review by Codex and consolidation by ChatGPT (1 h).
- Answer section 3 and send Q9 to Q12 to the tutors (0.5 h).
- Owner creates the GitHub machine account, free model keys, and tunnel account (1.5 h).

**Done when:** all three agents agree, the owner authorizes work, and the accounts and keys exist.

### M1: Foundation (5 h)

| Task | Hours |
|---|---:|
| Harness repository, image and test runner; confirm the candidate coding harness runs unattended in the image | 0.5 |
| Front door: four tools, Standard Webhooks signature, 300 s limit, repeated-id check | 1.0 |
| SQLite records, order and delivery deduplication, ledger, and automatic export of evidence files | 0.75 |
| World client: separate tokens, schema capture, retries | 0.5 |
| GitHub machine account: repositories, issues, commits | 0.75 |
| Docker, tunnel with a fixed address, power and restart settings | 0.5 |
| Local Sim Hours fake that signs calls and imitates the described contract check | 0.5 |
| Codex review and fixes | 0.5 |

**Done when:** the local fake passes against the public address; bad signatures and stale timestamps are refused; a repeated `webhook-id` gets the first result; the official Check health passes; a repeated `request_id` or order changes nothing, even after a restart; the machine account has created a test repository, issue and commit; the candidate coding harness and both model keys have answered a real test call.

### M2: Build pipeline (11 h)

Contract requirements that belong here and in M3: [CONTRACT_V1_GAPS.md](CONTRACT_V1_GAPS.md), "Later milestones".

| Task | Hours |
|---|---:|
| Stage runner, two adapters, cost capture, budget and kill switch | 1.5 |
| Quota manager, recorded answers for rehearsal, and go/no-go test | 1.0 |
| Discovery with a 60-question limit and full log | 1.25 |
| Mold format: rules, sources, reasons, marked defaults | 0.75 |
| Product skeleton, plan-to-issues, implement stage | 1.75 |
| Examiner, private checks store, isolation proof against builder and generated app | 1.75 |
| World gateway with live and stub modes | 1.0 |
| Gate: every rule covered, money checks run three times | 0.75 |
| Deploy, health check, version routing | 0.75 |
| Codex review and fixes | 0.5 |

**Done when:** one order goes from discovery to a healthy running version with no human edits; the gate rejects a deliberately broken version; each commit names its issue and run; the isolation proof is recorded.

**If late at 22:00 Tuesday:** finish the thinnest complete path and move extra discovery passes and examiner tuning to M3 or M5. Do not cut the gate, isolation or ledger.

### M3: Integration and interim readiness (7 h)

In this order:

| Time | Task | Hours |
|---|---|---:|
| 08:00 | Rehearse locally with the ten brief examples and duplicate deliveries and events | 1.0 |
| 09:00 | Blue-green switch, change path, held requests, then a full local change-order rehearsal | 1.5 |
| 10:30 | Codex verification. The official contract check (0.5 h) runs alongside it if registration is open. | 0.5 |
| 11:00 | **Halden run 1**, after the quota resets and only if Codex reports no blocking finding | 1.0 |
| 12:00 | Fix the harness from the debrief; Codex checks the fixes | 1.5 |
| 13:30 | **Halden run 2** | 1.0 |
| 14:30 | Check the exported evidence against the runs | 0.5 |

There is no slack in this window. If Codex finds a blocker, run 1 moves later and the M4 reserve absorbs the delay.

The ten examples are a development yardstick. They must not be given to the runtime agents, or Halden's mold would not come from its conversation.

**Done when:** a run closes with approvals completed, the change reported live, no unsafe or repeated money movement, and every delivery answered. Internal target: the change live within 5 minutes. A rehearsal shows zero dropped requests during a switch.

### M4: Interim submission (4 h)

- Reserve run 3, used only if it can beat the best run (1.5 h).
- Choose and **mark** the run (0.25 h); tag the code and save evidence (0.5 h).
- Codex audit against the interim rubric (0.75 h).
- Interview practice: trace one delivery, explain the change order, name what is missing for Friday (1 h).

**Done when:** the run is marked by 19:00 and the owner can give all three answers without notes.

### M5: Generalization verification (8 h)

| Task | Hours |
|---|---:|
| Verify client-independence: scan the harness for Halden wording and logic | 0.75 |
| Rehearsal client from a different industry, with scheduled jobs, hidden rules, faults and a change | 2.0 |
| Planted-bug test of the checks, with a record of catches | 1.25 |
| Discovery: each person, each service, exceptions, contradictions, "what did I not ask?" | 1.0 |
| Compare two model routings and record the effect | 1.0 |
| Full rehearsal and corrections | 1.5 |
| Codex review and fixes | 0.5 |

**Done when:** the rehearsal client completes with no harness edits; at least 80% of planted bugs are caught (internal target, not the rubric's) and misses are listed; at least one routing change has a reason and measured effect.

### M6: Sandbox readiness (6 h)

| Task | Hours |
|---|---:|
| `SIMHOURS_*` settings, plain Git remote, issue fallback | 1.5 |
| Run the image with internet blocked and limits applied | 1.5 |
| Push to the Sim Hours registry and test, if open | 1.0 |
| Draft README and DESIGN | 1.0 |
| Codex review, fixes and code freeze | 1.0 |

**Done when:** the image starts on `$PORT`, completes the rehearsal using only a fake world, model endpoint, Git remote and package mirror, and both release commits reach the remote. Freeze by 22:00.

### M7: Friday scenario (9.75 h)

| Task | Hours |
|---|---:|
| Pre-flight: power, memory, hotspot, keys, quota, disk, address, contract check | 0.75 |
| **Friday run 1**, at 09:00 if a full run's quota is left, otherwise at 11:00 | 2.0 |
| Study the debrief: misses, questions, change-over | 1.0 |
| General harness fixes and full rehearsal | 2.0 |
| **Friday run 2** | 2.0 |
| Reserve run 3, or decision not to use it | 1.5 |
| Codex review | 0.5 |

Fixes must be general. Friday's facts must not be written into prompts, code or the image; every run discovers them again. Each run gets its own product repository, and no repository is rewritten or deleted.

**Done when:** a run is marked that beats the no-app run with no unsafe money moves; all product commits are later than Friday 06:00 UTC; the owner can explain one miss, one useful question and the change-over.

### M8: Sandbox submission (4 h plus waiting)

- Submit the image after Friday run 1 (1 h).
- Diagnose startup, limits, budget and discovery problems (1.5 h).
- Resubmit the best version (1 h).
- Save the digest, log, Git remote and delivery records (0.5 h).

**Done when:** the run closes within limits and budget, both release commits are in its Git remote, and records are saved. If no run has closed by Saturday 12:00, this takes priority over documentation polish until 15:00.

### M9: Audit and submission (7 h)

| Task | Hours |
|---|---:|
| Generate RELEASES and RESULTS; reconcile all figures with the ledger | 1.5 |
| CLAIMS: evidence, known gaps, client note | 1.0 |
| Final README and DESIGN (one or two pages) | 0.75 |
| Codex full audit, including planted-error checks on figures | 1.0 |
| Corrections | 1.0 |
| Interview practice: commit, routing choice, check and rule, change-over code | 1.25 |
| Submission page, links, access, attachments, final commit ([checklist](SUBMISSION_CHECKLIST.md)) | 0.5 |

**Done when:** every release commit resolves in its repository, every figure can be recomputed, every known gap is disclosed, links work from a signed-out or reviewer account, and all submissions are in by 19:00.

### Every milestone report

Ends with a short interview preparation section: what was built, why it matters, how it works, and which official requirements it meets.

### How Codex reviews work

Each milestone follows the same cycle: Claude Code finishes and tests; Codex independently reviews a tagged commit against the acceptance criteria; Claude Code fixes blocking findings; Codex confirms; the owner approves the milestone commit. Blocking findings are unsafe money movement, repeated effects, check leakage, missing evidence or contract violations. Other findings go to a list. During a live run only the kill switch may be used; nobody patches the harness.

## 6. Requirement map

| Requirement [Brief] | Milestone |
|---|---|
| 1. Front door, contract v1 and its deadlines | M1 |
| 2. Discovery, mold, marked defaults | M2, M5 |
| 3. Repository, issues and commits under the harness identity | M1, M2 |
| 4. Routed stages and complete ledger | M2, M5 |
| 5. Independent hidden checks and gate | M2, M5 |
| 6. Deployment, health, live version | M2 |
| 7. Traffic channel, deadlines, deduplication, version record | M1, M3 |
| 8. Change while live, nothing dropped | M3 |
| 9. Test mode, budget, kill switch, approvals, message text as data | M2, M3 |
| 10. Watching **(optional)** | Delivery and error logs in M3; turning problems into issues only if time remains |
| Registration and contract check | As soon as released, before Halden run 1 |
| Halden run marked | M4 |
| Friday run marked | M7 |
| Sandbox image: amd64, `$PORT`, supplied model service, Git remote, work directory, restricted internet | M1 (basics), M6, M8 |
| README, DESIGN, ledger, conversations, deliveries, RELEASES, RESULTS, CLAIMS | Collected from M1, finished in M9 |
| Product repositories, checks repository, final commit and links | M9 |
| No real money, real customer data or personal credentials | All |

## 7. Rubric map

| Submission | Row | Evidence for a 5 | Milestone |
|---|---|---|---|
| Interim | End to end | Closed run, approvals done, change live | M3, M4 |
| Interim | Results | Outcomes right, no unsafe or repeated effects, new policy followed | M3, M4 |
| Interim | Understanding | Delivery trace, change story, gaps before Friday | M4 |
| Friday | Outcomes and safety | Scores beside the no-app run | M7 |
| Friday | Discovery | Question log, each finding traced to a mold rule and check | M5, M7 |
| Friday | Live operation | Availability, exactly-once, change and consistency scores | M3, M7 |
| Friday | Explanation | Miss, cause, harness change and why it works | M7 |
| Sandbox | Runs on its own | Closed within limits and budget | M6, M8 |
| Sandbox | Built inside | Every release commit in the Git remote | M6, M8 |
| Sandbox | Outcomes and safety | Scores beside the no-app run | M8 |
| Sandbox | Live operation and cost | Early change, low measured cost per delivery | M5, M8 |
| Code | Discovery and molds | Logs, marked defaults, reason for every decision | M2, M9 |
| Code | Build and traceability | Commit, issue, run and ledger all match | M2, M9 |
| Code | Checks and gate | Full rule coverage, repeated money checks, planted-bug record | M2, M5 |
| Code | Deployment and traffic | Switching code and version on every delivery | M3, M9 |
| Code | Routing and cost | Recomputable figures, reason and effect for each routing change | M5, M9 |
| Code | Claims | Cited files, honest gaps, useful client note | M9 |

**Gates to check before submitting:** no figure without a file; no fabricated figure; every RELEASES commit exists; no Friday product commit before Friday 06:00 UTC; no undisclosed gap; the owner can explain the code.

## 8. Dependencies and critical path

**Critical path:** accounts → first complete build → registration and contract check → Halden run with a change → rehearsal on an unknown client → Friday run → sandbox run → evidence audit.

| Blocker | Owner | Needed by | Until then |
|---|---|---|---|
| Sim Hours registration and contract check | Sim Hours team | Wed 10:00 | Build against the local fake |
| Full contract and service schemas | Sim Hours team | Tue 14:00 | Keep inbound events and world fields behind one small module; read service schemas at runtime |
| GitHub machine account and its token | Owner | Tue 11:00 | Local Git remote |
| Google AI Studio and Groq keys, with their actual limits | Owner | Tue 14:00 | Recorded test responses only |
| Tunnel account | Owner | Tue 12:00 | Local testing |
| Sandbox details | Tutors | Thu 12:00 | Design for strict limits |

**If registration is released late on Wednesday:**

| Released by | What still fits before 23:00 |
|---|---|
| 10:00 | The full plan |
| 15:00 | Contract check, two runs with fixes between them, shorter M4 |
| 18:00 | Contract check, two runs, minimal interview practice |
| 21:00 | Contract check and one run |
| Later | Probably not achievable; we need an extension |

While waiting, M5 work moves forward so the time is not lost.

## 9. Risks and contingency

| Risk | Response |
|---|---|
| Change build is too slow | Ask only about unclear points; build and update checks in parallel; measure in every rehearsal. Keep the old version live if the gate fails. |
| Model provider fails or hits quota | Retry briefly, then use the backup. The examiner stays on a different model from the builder. Log every switch. If no quota is left, wait for the reset instead of starting a run. |
| Model is unavailable during a shift | Rules still run in code. Uncertain messages are deferred or go to a person. |
| Budget nearly used | Warn at 70%, stop optional work at 85%, stop new model calls at 100%. |
| Sim Hours is delayed | Continue with the fake world; save timestamped evidence; ask tutors about deadlines. Move to M5 work instead of waiting. |
| Full contract changes how events reach the app | Reserve up to 2 hours on Tuesday evening. Move extra discovery passes to M5 to make room. |
| Contract or schemas differ from the brief | The live schema wins; record the difference and update the fake. |
| Harness restarts mid-shift | Saved state and stable keys make replay safe. |
| Power cut | The battery carries the run; sleep on battery is off. The router may also lose power, so use the hotspot. |
| Internet or tunnel fails | Switch to the hotspot; the tunnel reconnects at the same address. |
| This computer fails | There is no second host. The image and code are pushed after every milestone, so another computer with Docker can take over, but a run in progress would be lost. |
| Computer runs short of memory | Cap container memory, build one stage at a time, and close other programs. |
| A run fails | Never start the next run without a diagnosis. Mark the safest good run explicitly. Keep run 3 in reserve. |
| Pipeline is not ready Wed 15:00 | Last resort: run with direct model answers to protect the interim, which the project manager allows. This leaves the Halden code evidence weaker and must be disclosed in CLAIMS. Try a harness-built run before 23:00. |
| Examiner misreads a rule | Compare its checks with the conversation, use planted bugs, and route unclear rules back to the client. |
| Sandbox has few attempts | Submit only an image that passed the restricted local test. |
| Owner cannot explain the code | Short walkthrough at each milestone, not only on Saturday. |

## 10. Mandatory first, optional later

**Cut only if late:** automatic issues from logs, a dashboard, a third model provider, extra coding CLIs, and formal proofs with a solver.

**Never cut:** authentication, deduplication, approval limits, hidden checks, the gate, blue-green switching, the ledger, conversation logs, kill switch and budget.

## 11. Sign-off and change log

| Party | Position |
|---|---|
| ChatGPT | Approved v1.0 as coordinator |
| Codex | Approved v1.0 after independent review, as reported by the owner |
| Claude Code | **AGREE** to v1.0 and timeline v0.3; no material objection |
| Project owner | M1 authorized on 15 Dec 2026 |

Agreement does not remove two risks: no Sim Hours run is possible until registration is released, and free tiers are workable only if Tuesday's go/no-go test passes.

| Date | Change |
|---|---|
| 15 Dec 2026 | File created from Claude Code's revised plan, final agreement v1.0 and timeline v0.3. M3 reordered to meet amendments 3 and 4. |
| 15 Dec 2026 | M1 authorized. Python 3.12 replaces 3.13 because Aider needs it (decision D1). |
| 15 Dec 2026 | Coordinator's correction 8: removed wording that suggested trying out deferral in graded Halden runs. Scope and milestones unchanged. |
| 15 Dec 2026 | Project manager's clarifications added, with the coordinator's decisions on them. Submission checklist added. Every milestone report now has an interview preparation section. Scope and milestones unchanged. |

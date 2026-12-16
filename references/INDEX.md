# References index

Saved copies of the official Sim Hours help pages (`simhours.10academy.org/practice/help`), downloaded by the owner on 15 December 2026. Reviewed the same day. The live site wins if it differs from a copy.

**Privacy:** only this index is in Git. The copies are ignored by Git. They were searched for keys, tokens and email addresses on 15 December; none were found. Search again whenever a file is added.

**Friday:** lines 217, 238, 259 and 267 of the Factory guide mention Friday's scenario. Do not read line 267, search for that scenario, or open its preview before Friday 18 December, 06:00 UTC. To read the guide without those lines:

```
grep -viE "larkspur|friday" "references/simhours/Factory contract v1 & schema guide.md"
```

## Documents

All are in `references/simhours/`.

| Document | Relevance | Use it for | Milestone |
|---|---|---|---|
| **Factory contract v1 & schema guide.md** | **Main source** | The four tools, deadlines, retries, world tools, webhooks, Relay, test steps, grading axes | M1 to M4 |
| **My agents.md** | **High** | Registration, Relay key, Check health, Check contract, starting runs | M1, M3 |
| Play.md | Medium. Read "Phases" and "Scenarios your endpoint plays". | Phase clocks, `phase_closed`, where a phase's real deadline is shown | M2, M3 |
| My runs.md | Medium | Run record, debrief, score by phase, no-app baseline | M3, M4 |
| Reference.md | Medium | Says that the site's Reference page lists API routes and MCP tools. The list itself is not in the copy. | M2 |
| Connect.md | Low | Personal access from an AI client. Not the harness's connection. | - |
| Ask Swan.md | Low | How to ask the official assistant; about 30 questions an hour | Any |
| Preview the scenario.md | Low | What a preview shows. **Not for Friday's scenario.** | M2 |
| Worlds.md, Learn the world.md | Low | Reading a world's diagram and documents | M2 |
| How Sim Hours works.md | Low. Its six scoring axes are for incident runs, **not** for Factory runs. | Vocabulary | - |
| Waves.md | Low | Ranked sittings and attempt rules | - |
| Home, Ladders, My memory, My progress, Notifications, Open-ended scenarios, Scenarios to write, Settings, Your exploration | None for the harness | - | - |

**Not here:** the Week 2 assignment guide, the Halden Trail assignment page, and the Slack messages. The requirements taken from the guide are in `planning/REQUIREMENTS.md`; the Slack clarifications are in `planning/CONTRACT_V1_GAPS.md`.

## Who said what

When sources disagree, the higher row wins for facts about the platform. The owner and the coordinator decide what we build and when.

| Kind | Where | Examples |
|---|---|---|
| **Official requirement** | Factory guide, My agents | Deadlines, retry rules, acknowledge then reply, `contract_version` is `"1"` |
| **Tutor clarification** | `planning/CONTRACT_V1_GAPS.md`, `planning/PLAN.md` | Real runs use `/api/mcp` without a run id |
| **Peer suggestion**: useful, not proof | `planning/CONTRACT_V1_GAPS.md` | Reuse the session; passing Check contract is not enough |
| **Coordinator decision** | `planning/DECISIONS.md` | Relay within M1; no M2 before approval |
| **Unresolved** | `planning/OPEN_QUESTIONS.md` | Q24, Q25, Q26 |

A tutor may correct an official page. Record both, and say which one we follow.

## Does this settle the Relay questions?

| Question | Answer |
|---|---|
| Which fields of a `call` hold the tool and its inputs? (Q24) | Not in these pages. **The relay's own `tools/list` gives them: `tool` and `args`.** See `planning/RELAY.md`. |
| What should a `probe` be answered with? (Q24) | Not in these pages. The relay says `{status, body}`, but does not describe the request. |
| Where do deadlines come from? | The guide says `sent_wall_ms`. The real message has `deadline` instead. We follow the real message. |
| Acknowledge, deadlines, repeats, limits | Yes, and `bff5a05` follows them. |
| Does a Relay endpoint need signatures? | No. Both main pages say so. |

## Contradictions and missing facts

| # | Finding | What we do |
|---|---|---|
| 1 | The guide shows `world.mcp_url` with `/runs/<run_id>`. The lead tutor says real runs have no run id. | Accept the address that the order gives |
| 2 | The guide counts 11 contract rules. My agents names 8 kinds, among them `deadline` and `output_schema`, which the guide's list leaves out. Slack says 9 checks for Relay. | Meet all the named rules; do not rely on a count |
| 3 | The guide's tool list says `ask_person`; its scenario section says `world_ask` | Read the name from the world's `tools/list` |
| 4 | Webhook events are `approval.decided` and `refund.settled` in one section, `teamchat.decided` and `payments.settled` in another | Unresolved. Check the first real event (M2). |
| 5 | Service tools have different names in general and for Halden Trail, such as `payments_get` and `payments_get_order` | Read `tools/list` for each run |
| 6 | Check health and Check contract share a daily limit. **The number is not given.** | Press only when the harness is ready |
| 7 | Real-time limit of the build phase: no number. Play.md says the run's **Phase card** shows "the real deadline when the phase has one". | Q25: read it there when the first practice run opens |
| 8 | `halden-trail` can be started from the practice library or as an assignment. Play.md says practice never counts for an assignment; My agents says an assignment run uses an attempt. | Q26: confirm before the first Halden run |
| 9 | During Check contract the world is not real. The guide advises calling it only if its address starts with `https://`. | M2, before any background call to the world |
| 10 | An assignment may allow only one transport. The pages do not say which one each assignment allows. | The owner checks the assignment page |
| 11 | The guide names `sent_wall_ms` in relay messages. The real health check had `sent_at`, `deadline` and `deadline_ms` instead. | Use `deadline` |

# Verified Delivery Harness

A harness that takes a client's request for an app from a conversation to a checked, running app, and then serves that app's live traffic. Built for TRP2 Week 2.

**State on 19 December 2026.** The whole pipeline works in rehearsals: interview, specification, build, independent checks, gate, release and change order. In the final client scenario, Larkspur Pantry, it has **not released an app**: the gate refused both apps that were built. Our best result is 94 of 100 on Halden Trail, with the earlier interim harness. Read [CLAIMS.md](CLAIMS.md) first; it says what is proven and what is not.

| Document | What it answers |
|---|---|
| [DESIGN.md](DESIGN.md) | How it works and why |
| [CLAIMS.md](CLAIMS.md) | Each claim with its file, and every gap we know |
| [RESULTS.md](RESULTS.md) | Scores, gate rounds, models and costs, written by a script |
| [RELEASES.md](RELEASES.md) | Every release, its commit and what it served, written by a script |
| [conversations/](conversations), [ledger/](ledger), [deliveries/](deliveries) | The records of each run, one JSON line per question, stage or delivery |

`python scripts/build_submission.py --check` confirms that the generated files still match the records in `evidence/`.

## Start it

You need Docker. Commands run from this folder.

```
copy .env.example .env
docker compose build harness
docker compose up -d harness
```

1. Put the registration secret (`whsec_...`) in `secrets/registration_secret`. The harness reads it on every request, so no restart is needed. Without it, every call is refused.
2. For a fixed public address, set `NGROK_AUTHTOKEN` and `NGROK_URL` in `.env`, then run `docker compose --profile fixed up -d tunnel`.
3. For a short test without an account, run `docker compose --profile quick up -d tunnel-quick`. Its address changes at every start.

The front door is `https://<address>/mcp`. `/healthz` is the only address that answers without a signature.

## Test it

```
docker build --target test -t trp2-harness:test .
docker run --rm --network none trp2-harness:test
docker run --rm --network none trp2-harness:test python scripts/plant_bugs.py
```

`python scripts/check_compose.py` checks that each container gets only its own credentials. `python -m harness.evidence /data`, inside the harness container, compares the exported records with the database.

The `plant_bugs.py` command plants bugs one at a time and checks that the tests notice.

Live checks need credentials in `.env` and say `BLOCKED` without them:

```
docker compose run --rm --entrypoint python harness scripts/verify_github.py
docker compose run --rm --entrypoint python harness scripts/probe_models.py --list
docker compose run --rm --entrypoint python harness scripts/probe_models.py
```

## Models

| Job | Model in the last release candidate |
|---|---|
| Interview, plan, reading messages | Free Gemini models |
| Specification | Free Gemini model, with the paid builder as fallback |
| Writing the app | `anthropic/claude-sonnet-5.5` through OpenRouter |
| Writing and reviewing the checks | `openai/gpt-5.6-luna` through OpenRouter, never the builder's model |

Paid calls stay within `HARNESS_PAID_CAP_USD`: the worst price of a call is reserved before it is sent.

## Where things are

| Path | What it holds |
|---|---|
| `src/harness/auth.py` | Standard Webhooks signature check and replay protection |
| `src/harness/server.py`, `service.py`, `contracts.py` | The four tools, background work, delivery handling |
| `src/harness/store.py` | SQLite state; run tokens are in a separate file |
| `src/harness/world.py` | Client for the world's tools, one token per role |
| `src/harness/forge.py` | Repositories, issues and commits under the harness's identity |
| `src/harness/pipeline.py` | The stages of an order, the gate, release and change |
| `src/harness/discovery.py`, `mold.py` | Interview, and the specification ("mold") |
| `src/harness/builder.py`, `jail.py` | Writes the app in a confined folder |
| `src/harness/examiner.py`, `templates.py`, `checks.py` | Independent checks, and how they are run |
| `src/harness/gateway.py`, `approvals.py` | Every call of an app to the client's services; approval limits |
| `src/harness/apps.py` | Runs versions side by side and switches |
| `src/harness/interim.py` | The interim harness for Halden Trail, with hand-written rules |
| `src/harness/models.py`, `routing.py` | Model providers, including the Sim Hours gateway settings |
| `scripts/simhours_fake.py` | Local stand-in for Sim Hours; **not** the official contract check |
| `planning/` | Working papers, some of them out of date: agreed plan, progress, decisions, open questions, requirement and rubric maps |
| `evidence/` | Recorded results of development checks |
| `<work directory>/evidence/` | Ledger and deliveries of real runs, written by the harness itself, one folder per run |
| `ledger/`, `conversations/`, `deliveries/` | Records of the real runs, exported from the databases |

## Credits

Reused, unmodified, as dependencies: the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), the [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks) library, Uvicorn, Starlette, Pydantic and pytest. Exact versions and hashes are in `requirements.txt` and `requirements-dev.txt`. The tunnel uses the official cloudflared or ngrok image.

Everything in `src/`, `scripts/` and `tests/` was written for this project by Claude Code and Codex under the owner's direction. Each reviewed work of the other; ChatGPT was a second reviewer.

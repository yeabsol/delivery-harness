# Verified Delivery Harness

A harness that takes a client's request for an app from a conversation to a checked, running app, and then serves that app's live traffic. Built for TRP2 Week 2.

**State: M1 foundation.** The front door, storage, world client, repository automation and model adapters exist. The harness cannot build or run an app yet; that is M2. An order stays `queued` and says so. See [planning/PROGRESS.md](planning/PROGRESS.md) for what is proven and what is not.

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

## Coding harnesses and models

Checked live on 15 December 2026 with free tiers, see [planning/M1_FINAL.md](planning/M1_FINAL.md): Aider as coding harness; Gemini, Groq and OpenRouter models. None is connected to a build pipeline yet, so `describe` still reports empty lists.

`scripts/probe_aider_live.py` repeats the Aider check wherever `aider` is installed.

## Where things are

| Path | What it holds |
|---|---|
| `src/harness/auth.py` | Standard Webhooks signature check and replay protection |
| `src/harness/server.py`, `service.py`, `contracts.py` | The four tools, background work, delivery handling |
| `src/harness/store.py` | SQLite state; run tokens are in a separate file |
| `src/harness/world.py` | Client for the world's tools, one token per role |
| `src/harness/forge.py` | Repositories, issues and commits under the harness's identity |
| `src/harness/models.py` | Model providers, including the Sim Hours gateway settings |
| `scripts/simhours_fake.py` | Local stand-in for Sim Hours; **not** the official contract check |
| `planning/` | Agreed plan, progress, decisions, open questions, requirement and rubric maps |
| `evidence/` | Recorded results of development checks |
| `<work directory>/evidence/` | Ledger and deliveries of real runs, written by the harness itself, one folder per run |
| `ledger/`, `conversations/`, `deliveries/` | Records of real runs; empty until a run happens |

## Credits

Reused, unmodified, as dependencies: the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), the [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks) library, Uvicorn, Starlette, Pydantic and pytest. Exact versions and hashes are in `requirements.txt` and `requirements-dev.txt`. The tunnel uses the official cloudflared or ngrok image.

Everything in `src/`, `scripts/` and `tests/` was written for this project by Claude Code under the owner's direction, and is reviewed by Codex.

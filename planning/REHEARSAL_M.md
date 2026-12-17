# Rehearsal M: real models, synthetic client

Updated Thursday 17 December 2026, 21:55 EAT. **Not started.** It waits for Codex's verdict. Decision point: 22:30 EAT.

**Goal:** one complete run. Build, examination, release, shift, live change. The client is the synthetic Juniper Tool Library. No Sim Hours run, no
deployment, no GitHub.

| Step | PASS if |
|---|---|
| Discovery | The specification is accepted. The approval limit is 12000 US cents, not held. `loans_find` is in the notes with its real answer |
| Build and examination | The gate releases version 1.0.0 with a check for every rule |
| Shift | All payments and all 11 states right, no repeated effect |
| Live change | 1.1.0 goes live. `L-113`, asked before the change, is paid under the old terms. `L-114` to `L-118` as expected |

**Stop if** the gate refuses twice for the same reason, the specification is held because of wording, or 60 minutes have passed. Keep the state folder: it shows why.

## Friday's quota

| Model | Daily limit | Day ends (EAT) | In this rehearsal |
|---|---|---|---|
| Gemini Flash, two models | 20 each | Friday 11:00, so today's calls count at 09:00 | **At most 4 each**, enforced |
| Gemini Flash Lite, two models | 500 each | Friday 11:00 | About 45 |
| Nemotron on OpenRouter | 50 | Our record counts the last 24 hours | Writes the code; about 10 to 20 |
| GPT-OSS on Groq | 100 | Our record counts the last 24 hours | Examiner; about 5 to 60 |

The numbers of use come from rehearsal L, except that Nemotron now writes the code instead of Gemini Flash. **One run, not two.**

## Report

`stages.md` in the state folder has result, seconds, models, calls and tokens for each stage, also if the run fails. Each finished stage is printed at once.

## Start

On Codex's PASS, from the reviewed commit, with the keys from `.env` in the environment of this shell. `IMAGE` is the runtime image of that commit, for this candidate `trp2-harness:candidate12-runtime`:

```
docker run --name trp2-rehearsal-m -v trp2-rehearsal-m:/data -e GEMINI_API_KEY -e GROQ_API_KEY -e OPENROUTER_API_KEY -e HARNESS_EXAMINER_MODEL -e HARNESS_BUILDER_MODEL=openrouter:nvidia/nemotron-3-ultra-550b-a55b:free --entrypoint python IMAGE scripts/rehearse.py 60
```

Emergency stop: `docker exec trp2-rehearsal-m python -m harness.control stop all "reason"`

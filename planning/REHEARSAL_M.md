# Rehearsal M: real models, synthetic client

Prepared Thursday 17 December 2026. **Not started.** It waits for Codex's verdict on the candidate. Decision point: 20:45 EAT.

**Goal:** one complete run. Build, examination, release, shift, live change. The client is the synthetic Juniper Tool Library. No Sim Hours run, no
deployment, no GitHub.

| Step | PASS if |
|---|---|
| Discovery | The specification is accepted. The approval limit is 12000 US cents, not held |
| Build and examination | The gate releases version 1.0.0 with a check for every rule |
| Shift | All payments and all 11 states right, no repeated effect |
| Live change | 1.1.0 goes live. `L-113`, asked before the change, is paid under the old terms. `L-114` to `L-118` as expected |

**Stop if** the gate refuses twice for the same reason, the mold is held because of wording, or half of the day's builder quota is used. Keep the state
folder in each case: it shows why.

**Quota:** a run like L used about 45 Gemini Lite, 10 Nemotron, 11 Gemini Flash and 5 Groq calls. The Gemini day ends at 11:00 EAT, so every Gemini call now
also counts for Friday 09:00 to 11:00. Gemini Flash allows 20 calls a day, so **one run, not two**.

**Time:** rehearsals J to L took 20 to 49 minutes and never reached a release. The change build comes on top.

Start, with the keys from `.env` already in the environment of this shell:

```powershell
docker run --name trp2-rehearsal-m -v trp2-rehearsal-m:/data -e GEMINI_API_KEY -e GROQ_API_KEY -e OPENROUTER_API_KEY -e HARNESS_BUILDER_MODEL -e HARNESS_EXAMINER_MODEL --entrypoint python trp2-harness:candidate9-runtime scripts/rehearse.py 60
```

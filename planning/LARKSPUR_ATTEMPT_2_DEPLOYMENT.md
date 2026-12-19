# Larkspur attempt 2 deployment preparation

**Deployed on Saturday 19 December 2026, 19:29 EAT, on the coordinator's instruction of 19:30.** Container `trp2-larkspur-a2` (`ca6eafd190b8`) is running, `/healthz` answers 200 and the relay is connected. Check health, Check contract and the graded run have not been done; the owner starts them after the coordinator's go. Claude Code wrote this commit; nobody else has reviewed it yet, and no full suite has run on it.

Frozen commit `36f35f65e56e0d5f23efd16c158d028f786ae5cc` on `codex/attempt-3`. Runtime image `trp2-harness:larkspur-a2-36f35f6`, ID `sha256:0513f71578af20580e5f0540c765a4821d2a8cb2cd2a692dcf5b08e82707f759`, linux/amd64, user `harness`, built from the Git archive of that commit.

## Paid models

| Role | Model on OpenRouter | Price per million tokens, in / out (public list, 19 Dec 2026, 18:10 EAT) | Estimated cost per run |
|---|---|---|---|
| Builder (implement, fix) | `anthropic/claude-sonnet-5.5` | 2.00 / 10.00 USD | about 0.90 USD: 8 calls of 16,000 tokens in and 8,000 out |
| Examiner (examine, review) | `openai/gpt-5.6-luna` | 0.20 / 1.20 USD | about 0.25 USD: 55 calls of 4,000 in and 3,000 out |

Together about **1.15 USD per run**, including one change order. The number of examiner calls comes from the last rehearsal (38 calls); the token counts of the new models are assumptions, because no paid call has been made. Interview, specification, plan and reading stay on free models.

Three limits hold the spending down (hard cap 3 USD in total, coordinator, 19 December 2026, 19:00 EAT):

1. **At OpenRouter (strongest):** the program's key has a limit of 3 USD a week, reset on Monday 03:00 Addis time (confirmed on the key).
2. **In the harness:** `HARNESS_PAID_CAP_USD`, at most 3 and never more than the key has left. Before a paid call leaves, its worst possible price is added to everything spent so far. If that passes the cap, the free models take over. The cap counts per data volume.
3. **Per call:** OpenRouter may not route a call to a host that charges more than the prices above.

Because the worst case is reserved, the builder moves to free models before the cap is really spent, at about 2.50 USD of 3.

**Test calls: PASS**, 19:28 EAT with the program's key (3 USD a week, nothing used before). Builder 23 tokens in, 9 out, 0.000136 USD; examiner 16 in, 9 out, 0.000014 USD. The key then had 2.99985 left, so `HARNESS_PAID_CAP_USD` and `SIMHOURS_BUDGET_USD` are 2.99 in the env file.

## Owner preparation

1. Have the program's OpenRouter key (3 USD a week) ready. Paste it only into the file of step 3, never into a chat.
2. In Sim Hours: **My agents → Endpoints → New endpoint**. Name `trp2-larkspur-a2`, **Factory** (`factory@1.0.0`), **Relay**. Save the one-time Relay key in `secrets/larkspur-a2-relay-key`.
3. Create `secrets/larkspur-a2.env` from the file of attempt 1, without its old OpenRouter key. This prints no values. Then open the file in an editor and paste the program's key after `OPENROUTER_API_KEY=`:

```powershell
$skip = '^(HARNESS_BUILDER_MODEL|HARNESS_EXAMINER_MODEL|SIMHOURS_BUDGET_USD|HARNESS_PAID_CAP_USD|OPENROUTER_API_KEY)='
if (Test-Path ./secrets/larkspur-a2.env) { throw 'The env file already exists' }
$lines = @(Get-Content ./secrets/larkspur-a1.env | Where-Object { $_ -notmatch $skip }) + 'HARNESS_BUILDER_MODEL=openrouter:anthropic/claude-sonnet-5.5' + 'HARNESS_EXAMINER_MODEL=openrouter:openai/gpt-5.6-luna' + 'SIMHOURS_BUDGET_USD=3' + 'HARNESS_PAID_CAP_USD=3' + 'OPENROUTER_API_KEY='
[IO.File]::WriteAllLines("$PWD/secrets/larkspur-a2.env", $lines)
```

To run on free models only, set the old pair and leave out `HARNESS_PAID_CAP_USD`.

## Check the key, then set the cap

Free, calls no model. It prints what the key has used and left, and the highest allowed cap. If it says STOP, lower `HARNESS_PAID_CAP_USD` in the env file to the figure that it prints and run it again. Run it once more right before the deployment.

```powershell
docker run --rm --pull never --env-file ./secrets/larkspur-a2.env --entrypoint python 'sha256:0513f71578af20580e5f0540c765a4821d2a8cb2cd2a692dcf5b08e82707f759' scripts/key_budget.py --check
```

## Test calls after approval

One small call for each model, through the same code as the run. It prints the model, the tokens and the price. Enter the cost in `ledger/larkspur-paid-models.md`.

```powershell
docker run --rm --pull never --env-file ./secrets/larkspur-a2.env --entrypoint python 'sha256:0513f71578af20580e5f0540c765a4821d2a8cb2cd2a692dcf5b08e82707f759' scripts/try_paid_pair.py
```

Stop if either line does not say `ok`, and report the exact error.

## Local commands after approval

Run from `C:/Users/Dell/Desktop/trp-week2` in PowerShell. The container publishes no ports and uses its own network, volume, key file and env file.

```powershell
$name = 'trp2-larkspur-a2'
$image = 'sha256:0513f71578af20580e5f0540c765a4821d2a8cb2cd2a692dcf5b08e82707f759'
if (docker ps -a --filter "name=^/$name$" -q) { throw 'Container already exists' }
if (docker volume ls --filter 'name=^trp2-larkspur-a2-data$' -q) { throw 'Attempt volume already exists' }
if (docker network ls --filter 'name=^trp2-larkspur-a2-net$' -q) { throw 'Attempt network already exists' }
docker run --rm --pull never --env-file ./secrets/larkspur-a2.env --entrypoint python $image scripts/key_budget.py --check
if ($LASTEXITCODE -ne 0) { throw 'The cap is higher than what the key has left' }
$keyFile = (Resolve-Path -LiteralPath './secrets/larkspur-a2-relay-key' -ErrorAction Stop).Path
$envFile = (Resolve-Path -LiteralPath './secrets/larkspur-a2.env' -ErrorAction Stop).Path
docker network create trp2-larkspur-a2-net
if ($LASTEXITCODE -ne 0) { throw 'Network creation failed' }
docker volume create trp2-larkspur-a2-data
if ($LASTEXITCODE -ne 0) { throw 'Volume creation failed' }
docker run -d --pull never --name $name --platform linux/amd64 --restart unless-stopped --network trp2-larkspur-a2-net --memory 2g --cap-drop ALL --security-opt no-new-privileges:true --env-file $envFile -e HARNESS_PIPELINE=1 -e HARNESS_INTERIM_DIRECT=0 -e HARNESS_RELAY_KEY_FILE=/run/larkspur/relay_key --mount 'type=volume,source=trp2-larkspur-a2-data,target=/data' --mount "type=bind,source=$keyFile,target=/run/larkspur/relay_key,readonly" $image
if ($LASTEXITCODE -ne 0) { throw 'Harness start failed' }
Start-Sleep -Seconds 5
docker exec $name python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/healthz').status)"
docker logs --tail 30 $name
```

Then the owner runs **Check health** on `trp2-larkspur-a2`. Use **Check contract** only as separately authorized. Start the graded run only after the coordinator's go and the owner's yes, and truthfully declare AI agent use. Attempt 1 (`trp2-larkspur-a1`) is separate: its container, volume and keys stay as they are.

## Costs during the run

```powershell
docker exec trp2-larkspur-a2 python scripts/show_costs.py
```

Copy the totals into `ledger/larkspur-paid-models.md` after the run.

## Rollback

Before a graded run starts, stop only this container with `docker stop trp2-larkspur-a2`. Keep its container, volume and logs. The owner can disable only the new endpoint. `docker start trp2-larkspur-a2` continues the same attempt. If a graded run is live, the coordinator and the owner decide first. To stop paid spending at once without stopping the harness, set the key's limit at OpenRouter to 0: refused calls cost nothing and the free models take over.

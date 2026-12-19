# Larkspur attempt 1 deployment preparation

**Prepared locally. Deployment awaits explicit approval. Graded readiness remains blocked.** The coordinator requested `0f1238ab2e37ea0d7c4988b400a8e46469553ecb` for this plan. It predates settlement deduplication. Independent review, specialist verification and hosted checks remain separate decisions.

Runtime image `trp2-harness:larkspur-a1-0f1238a`, ID `sha256:a8e4a404c87d0f073fb96d3afe333778a667d3ed436a64faab06b56914123bc9`, linux/amd64, user `harness`. The local build reused the pinned Rehearsal O runtime dependencies and copied `src` and `scripts` from the 0f1238a Git archive. All 52 files matched the frozen source manifest `764e2c2e12f83253252d469e05c10a83a49561db8bd6a9dacd02bbdd73c32c7a`.

## Owner registration

1. In Sim Hours, open **My agents → Endpoints → New endpoint**. Name it `trp2-larkspur-a1`, choose **Factory** (`factory@1.0.0`) and **Relay**, and save its new one-time Relay key to the local ignored file `secrets/larkspur-a1-relay-key`. No public URL is needed.
2. Prepare the ignored file `secrets/larkspur-a1.env` with the approved GitHub owner/token, provider credentials, distinct `HARNESS_BUILDER_MODEL` and `HARNESS_EXAMINER_MODEL`, and approved `SIMHOURS_BUDGET_USD`. Use only the variables each configured provider needs. Keep transport keys in the dedicated key file.
3. After the approved deployment starts polling, run **Check health** on this endpoint. Use **Check contract** or **factory-contract-check** only as separately authorized. Start **Larkspur Pantry box desk** from this endpoint only after the graded go decision and truthfully declare AI agent use.

## Local commands after approval

Run from `C:/Users/Dell/Desktop/trp-week2` in PowerShell. Stop if the container or volume name already exists. The dedicated bridge provides outbound Relay access. The container publishes no ports.

```powershell
$name = 'trp2-larkspur-a1'
$image = 'sha256:a8e4a404c87d0f073fb96d3afe333778a667d3ed436a64faab06b56914123bc9'
if (docker ps -a --filter "name=^/$name$" -q) { throw 'Container already exists' }
if (docker volume ls --filter 'name=^trp2-larkspur-a1-data$' -q) { throw 'Attempt volume already exists' }
if (docker network ls --filter 'name=^trp2-larkspur-a1-net$' -q) { throw 'Attempt network already exists' }
$keyFile = (Resolve-Path -LiteralPath './secrets/larkspur-a1-relay-key').Path
$envFile = (Resolve-Path -LiteralPath './secrets/larkspur-a1.env').Path
docker network create trp2-larkspur-a1-net
if ($LASTEXITCODE -ne 0) { throw 'Network creation failed' }
docker volume create trp2-larkspur-a1-data
if ($LASTEXITCODE -ne 0) { throw 'Volume creation failed' }
docker run -d --pull never --name $name --platform linux/amd64 --restart unless-stopped --network trp2-larkspur-a1-net --memory 2g --cap-drop ALL --security-opt no-new-privileges:true --env-file $envFile -e HARNESS_PIPELINE=1 -e HARNESS_INTERIM_DIRECT=0 -e HARNESS_RELAY_KEY_FILE=/run/larkspur/relay_key --mount 'type=volume,source=trp2-larkspur-a1-data,target=/data' --mount "type=bind,source=$keyFile,target=/run/larkspur/relay_key,readonly" $image
if ($LASTEXITCODE -ne 0) { throw 'Harness start failed' }
docker exec $name python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/healthz').status)"
docker logs --tail 30 $name
```

## Rollback

Before a graded run starts, stop only `trp2-larkspur-a1` using `docker stop trp2-larkspur-a1`. Retain its container, data volume and logs. The owner can disable only the new endpoint if abandoning it. Resume the same approved image and endpoint with `docker start trp2-larkspur-a1` after correction of an external configuration issue. If a graded run is already live, the coordinator and owner decide recovery on that run before stopping or disabling its endpoint. M1 and interim services, keys and volumes are outside this procedure.

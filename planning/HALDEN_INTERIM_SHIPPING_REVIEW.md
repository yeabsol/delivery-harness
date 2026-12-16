# Interim shipping correction and practice deployment

Review the commit immediately after `b8e7a60` on `interim/halden-direct`. The change is limited to replacement eligibility and refund preflight. A covered in-stock replacement and free return label can proceed when the original shipping amount is unknown. An out-of-stock or declined replacement still requires a verified shipping amount before any refund. A positive shipping refund requires a distinct verified shipping line and remaining balance. Aggregate approval, per-line caps and stable payment keys remain in force.

Claude’s probe exercises a `shipping` object, a `shipping_line` object and a line marked `kind: shipping`. The tests run each fixture through in-stock, out-of-stock and declined cases, including duplicate deliveries. These are alternative fixture formats. Their results do not confirm which shape Halden publishes. The candidate preserves the earlier safe handoff for an unverified shipping refund. Factory practice scheduling remains deferred until the job’s requirements are confirmed.

## Isolated Factory practice deployment commands

Run from the repository root using the short SHA of the reviewed commit. The owner supplies the Relay key for a separately registered practice endpoint at `secrets/interim_relay_key`. The existing `.env` supplies the dedicated Gemini and GitHub configuration. The commands keep the interim project, volume and Relay registration separate from live M1.

```powershell
$reviewedCandidate = '<reviewed short commit SHA>'
$env:HARNESS_INTERIM_IMAGE = "trp2-harness:interim-$reviewedCandidate"
$interimCompose = @('compose', '--project-name', 'trp2-week2-interim', '--env-file', '.env', '--file', 'compose.interim.yaml')

if (-not (Test-Path -LiteralPath '.\secrets\interim_relay_key' -PathType Leaf)) {
    throw 'The separate practice Relay key file is missing.'
}
docker image inspect $env:HARNESS_INTERIM_IMAGE --format '{{.Id}} {{.Os}}/{{.Architecture}} {{.Config.User}}'
if ($LASTEXITCODE) { throw 'The reviewed local image is missing.' }
docker @interimCompose config --quiet
if ($LASTEXITCODE) { throw 'The isolated interim Compose configuration is invalid.' }

$m1Before = docker inspect trp2-week2-harness-1 --format '{{.Id}} {{.State.StartedAt}}'
if ($LASTEXITCODE) { throw 'Could not record the current M1 instance.' }
docker @interimCompose up -d --no-build --pull never harness
if ($LASTEXITCODE) { throw 'The interim service did not start.' }
docker @interimCompose ps harness
$m1After = docker inspect trp2-week2-harness-1 --format '{{.Id}} {{.State.StartedAt}}'
if ($LASTEXITCODE -or $m1Before -ne $m1After) { throw 'The M1 instance needs verification.' }
```

For an interim-only stop, use `docker @interimCompose stop harness` in the same PowerShell session. Start the ungraded `factory-contract-check` only on the isolated practice registration. This runbook does not start a Sim Hours run.

## Interview preparation

Explain that replacement eligibility comes from verified order, condition and customer preference. Shipping money becomes relevant on the refund path. An unknown shipping amount stays unknown through a stock failure, so it cannot accidentally become an item-only refund.

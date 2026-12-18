# Rehearsal N starter, prepared on 18 Dec 2026 after the restart. NOT RUN.
# Use only after: Codex freezes a candidate that fixes F1 and F2, Claude Code's review passes, and the coordinator approves.
# Run from the repository root (where .env is). Usage: bash planning/rehearsal-n/start_rehearsal_n.sh <full commit sha> <runtime image sha256 id>
set -eu
export MSYS_NO_PATHCONV=1
COMMIT="${1:?full commit sha of the approved candidate}"; WANT="${2:?sha256 id of its runtime image}"
IMAGE="trp2-harness:rehearsal-n-runtime"
[ "${#COMMIT}" = 40 ] || { echo "NOT STARTED: give the full 40-character commit"; exit 1; }
[ "$COMMIT" != a3e4265f671ecdf508d00c062f459d3b73c18f4b ] || { echo "NOT STARTED: a3e4265 is blocked (F1, F2)"; exit 1; }
[ "$(docker image inspect "$IMAGE" --format '{{.Id}}')" = "$WANT" ] || { echo "NOT STARTED: $IMAGE is not $WANT"; exit 1; }
[ "$(docker image inspect "$IMAGE" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$COMMIT" ] \
  || echo "note: the image has no revision label; check by hand that it was built from git archive $COMMIT --target runtime"
[ -z "$(docker ps -aq --filter name=^trp2-rehearsal-n$)" ] || { echo "NOT STARTED: container trp2-rehearsal-n exists"; exit 1; }
[ -z "$(docker volume ls -q --filter name=^trp2-rehearsal-n$)" ] || { echo "NOT STARTED: volume trp2-rehearsal-n exists"; exit 1; }
while IFS='=' read -r k v; do case "$k" in GEMINI_API_KEY|GROQ_API_KEY|OPENROUTER_API_KEY|HARNESS_EXAMINER_MODEL) export "$k=$(printf %s "$v" | tr -d '\r"')";; esac; done < "${ENV_FILE:-.env}"
echo "examiner: $HARNESS_EXAMINER_MODEL"; date "+started %F %T %z"
docker run -d --name trp2-rehearsal-n -v trp2-rehearsal-n:/data -e GEMINI_API_KEY -e GROQ_API_KEY -e OPENROUTER_API_KEY -e HARNESS_EXAMINER_MODEL \
  -e HARNESS_BUILDER_MODEL=openrouter:nvidia/nemotron-3-ultra-550b-a55b:free -e HARNESS_REHEARSE_FLASH_CALLS=4 \
  --entrypoint python "$IMAGE" scripts/rehearse.py 60
echo "follow: docker logs -f trp2-rehearsal-n | grep stage_finished"
echo "stop:   docker exec trp2-rehearsal-n python -m harness.control stop all \"reason\""

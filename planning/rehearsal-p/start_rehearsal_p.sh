# Rehearsal P starter, copied from the Rehearsal O starter on 18 Dec 2026. NOT RUN.
# Use only after: Claude Code's review of the candidate passes and the coordinator approves. The containers and volumes of Rehearsals M, N and O stay untouched.
# Run from the repository root (where .env is). Usage: bash planning/rehearsal-p/start_rehearsal_p.sh <full commit sha> <runtime image sha256 id>
set -eu
export MSYS_NO_PATHCONV=1
COMMIT="${1:?full commit sha of the approved candidate}"; WANT="${2:?sha256 id of its runtime image}"
IMAGE="trp2-harness:rehearsal-p-runtime"
[ "${#COMMIT}" = 40 ] || { echo "NOT STARTED: give the full 40-character commit"; exit 1; }
case "$COMMIT" in a3e4265f671ecdf508d00c062f459d3b73c18f4b|c46a3c2a3b7123b57f539e52750c2ef2c67b4c1f|7536599060d50581f83b238db1b276f9864d6d07|68d34dd31598fc1e9a14a0b877f3f87eccf481e7|173e675aec2b6ac576fff581852ba313c33d3fcc) echo "NOT STARTED: $COMMIT was blocked or already rehearsed"; exit 1;; esac
[ "$(docker image inspect "$IMAGE" --format '{{.Id}}')" = "$WANT" ] || { echo "NOT STARTED: $IMAGE is not $WANT"; exit 1; }
[ "$(docker image inspect "$IMAGE" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$COMMIT" ] \
  || echo "note: the image has no revision label; check by hand that it was built from git archive $COMMIT --target runtime"
[ -z "$(docker ps -aq --filter name=^trp2-rehearsal-p$)" ] || { echo "NOT STARTED: container trp2-rehearsal-p exists"; exit 1; }
[ -z "$(docker volume ls -q --filter name=^trp2-rehearsal-p$)" ] || { echo "NOT STARTED: volume trp2-rehearsal-p exists"; exit 1; }
while IFS='=' read -r k v; do case "$k" in GEMINI_API_KEY|GROQ_API_KEY|OPENROUTER_API_KEY|HARNESS_EXAMINER_MODEL) export "$k=$(printf %s "$v" | tr -d '\r"')";; esac; done < "${ENV_FILE:-.env}"
echo "examiner: $HARNESS_EXAMINER_MODEL"; date "+started %F %T %z"
docker run -d --name trp2-rehearsal-p -v trp2-rehearsal-p:/data -e GEMINI_API_KEY -e GROQ_API_KEY -e OPENROUTER_API_KEY -e HARNESS_EXAMINER_MODEL \
  -e HARNESS_BUILDER_MODEL=openrouter:nvidia/nemotron-3-ultra-550b-a55b:free -e HARNESS_REHEARSE_FLASH_CALLS=4 \
  --entrypoint python "$IMAGE" scripts/rehearse.py 60
echo "follow: docker logs -f trp2-rehearsal-p | grep stage_finished"
echo "stop:   docker exec trp2-rehearsal-p python -m harness.control stop all \"reason\""

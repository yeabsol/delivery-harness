#!/bin/bash
# usage: rehearse.sh <name> [minutes] ; keys go through the environment
cd /c/Users/Dell/Desktop/trp-week2; export MSYS_NO_PATHCONV=1
set -a; . <(sed 's/\r$//' .env); set +a
mkdir -p "/c/Users/Dell/AppData/Local/Temp/rehearsals/$1"
docker run --rm --user 10001:10001 --name "rehearse-$1" --security-opt no-new-privileges --cap-drop ALL --memory 2g \
 -e GEMINI_API_KEY -e GROQ_API_KEY -e OPENROUTER_API_KEY -e HARNESS_GITHUB_OWNER -e HARNESS_GITHUB_TOKEN -e HARNESS_BUILDER_MODEL -e HARNESS_EXAMINER_MODEL -e HARNESS_REHEARSE_ON_GITHUB -e HARNESS_MODEL_RECORDINGS \
 -v "C:/Users/Dell/Desktop/trp-week2/src:/app/src:ro" -v "C:/Users/Dell/Desktop/trp-week2/scripts:/app/scripts:ro" -v "rehearsal-$1:/data" \
 --entrypoint python ${IMAGE:-trp2-aider:probe} scripts/rehearse.py ${2:-60}

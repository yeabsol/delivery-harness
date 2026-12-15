"""Does each service receive only the credentials it needs? Uses made-up values, never the real .env.

    python scripts/check_compose.py [compose file]        (needs Docker Compose, starts nothing)
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
TUNNEL = {"NGROK_AUTHTOKEN"}
HARNESS = {"HARNESS_GITHUB_TOKEN", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"}
MAY_HOLD = {"harness": HARNESS, "tunnel": TUNNEL, "tunnel-quick": set()}


def main(compose: Path) -> dict:
    names = [line.split("=")[0] for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
             if line and not line.startswith("#")]
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(compose, Path(folder) / "compose.yaml")
        (Path(folder) / ".env").write_text("".join(f"{n}=synthetic-{n}\n" for n in [*names, "UNRELATED_SECRET"]))
        out = subprocess.run(["docker", "compose", "--profile", "quick", "--profile", "fixed", "config", "--format", "json"],
                             cwd=folder, capture_output=True, text=True, check=True).stdout
    report = {"compose": compose.name, "services": {}}
    for name, service in json.loads(out)["services"].items():
        text, env = json.dumps(service), service.get("environment") or {}
        held = {n for n in [*HARNESS, *TUNNEL, "UNRELATED_SECRET"] if f"synthetic-{n}" in text}
        report["services"][name] = {"variables": sorted(env), "credentials": sorted(held),
                                    "unexpected": sorted(held - MAY_HOLD.get(name, set())),
                                    "missing": sorted(MAY_HOLD.get(name, set()) - held)}
    ok = all(not s["unexpected"] and not s["missing"] for s in report["services"].values())
    return report | {"result": "PASS" if ok else "FAIL"}


if __name__ == "__main__":
    result = main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "compose.yaml")
    print(json.dumps(result, indent=2))
    sys.exit(result["result"] != "PASS")

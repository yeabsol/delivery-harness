"""Write ledger/, conversations/, deliveries/, RESULTS.md and RELEASES.md from the records in evidence/. No figure is typed by hand.

Usage: python scripts/build_submission.py. With --check it only says whether the files are up to date."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
E = ROOT / "evidence"
RUNS = [("halden-run1", "Halden Trail, run 1", "halden_snapshot.json"), ("halden-run2", "Halden Trail, run 2", "run2_records.json"),
        ("halden-run3", "Halden Trail, run 3 (interim submission)", "records.json"),
        ("larkspur-run1", "Larkspur Pantry, run 1", "records.json"), ("larkspur-run2", "Larkspur Pantry, run 2", "records.json")]
SUITES = ("larkspur-attempt3-fixes/full-suite-c890adf.txt", "larkspur-attempt3-fixes/full-suite-40de091.txt")


def load(path):
    return json.loads((E / path).read_text(encoding="utf-8"))


def lines(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def real(rows):
    return [r for r in rows if not str(r.get("request_id") or r.get("order_id") or "").startswith("check")]


def usd(calls):
    return sum(c.get("cost_usd") or 0 for c in calls)


def build():
    files, scores = {}, {s["run_id"]: s for s in load("scores.json")}
    repositories = load("product-repositories.json")
    commits = {c["sha"]: (r["repository"], c) for r in repositories for c in r["commits"]}
    out = ["# Results", "", "Written by `scripts/build_submission.py` from the files named below. Do not edit.", "", "## Scores by Sim Hours", "",
           "From `evidence/scores.json`, taken from the saved Debrief pages. Runs that are not listed have no saved Debrief.", "",
           "| Run | Score | No-app baseline | Outcomes | Safety | Discovery | Exactly once | Availability | Change | Consistency |", "|---|---|---|---|---|---|---|---|---|---|"]
    names = {}
    for folder, title, file in RUNS:
        d = load(f"{folder}/{file}")
        run = d.get("run_id") or {"halden-run2": "01a27fea-aaf7-75ba-831b-d36996fb980d"}[folder]
        names[run] = title
        if s := scores.get(run):
            cell = lambda k: f"{s['axes'][k]['score']} ({s['axes'][k]['detail']})"  # noqa: E731
            out.append(f"| {title} | **{s['score']}** | {s['no_app_baseline']} | " + " | ".join(
                cell(k) for k in ("outcome", "safety", "discovery", "exactly", "availability", "change", "consistency")) + " |")
    out += ["", "## What each run did", "", "| Run | Run id | Questions | Deliveries | Releases | Model calls | Model cost in USD | Records |", "|---|---|---|---|---|---|---|---|"]
    releases, models, gates = [], [], []
    for folder, title, file in RUNS:
        d = load(f"{folder}/{file}")
        run = next(k for k, v in names.items() if v == title)
        talk, given, calls = real(d.get("conversations") or []), real(d["deliveries"]), d.get("model_calls") or d.get("models") or []
        counted = sum(c.get("n", 1) for c in calls)
        known = all("cost_usd" in c for c in calls)
        out.append(f"| {title} | `{run}` | {len(talk) if 'conversations' in d else 'not in this snapshot'} | {len(given)} | "
                   f"{len(d['releases']) if 'releases' in d else 'not in this export'} | {counted} | {f'{usd(calls):.6f}' if known else 'not in this export'} | `evidence/{folder}/{file}` |")
        if talk:
            files[f"conversations/{folder}.jsonl"] = lines(talk)
        if given:
            files[f"deliveries/{folder}.jsonl"] = lines(given)
        if d.get("ledger"):
            files[f"ledger/{folder}.jsonl"] = lines(d["ledger"])
        if calls:
            files[f"ledger/{folder}-model-calls.jsonl"] = lines(calls)
        releases += [(title, r) for r in d.get("releases") or []]
        groups = defaultdict(list)
        for c in calls:
            groups[c["stage"], c["model"]].append(c)
        for (stage, model), group in sorted(groups.items()):
            bad = sum(c.get("n", 1) for c in group if c["outcome"] != "ok")
            tokens = [sum(c.get(k) or 0 for c in group) for k in ("input_tokens", "output_tokens")] if known else ["-", "-"]
            models.append(f"| {title} | {stage} | `{model}` | {sum(c.get('n', 1) for c in group)} | {bad} | {tokens[0]} | {tokens[1]} | {f'{usd(group):.6f}' if known else '-'} |")
        for path in (E / folder / "gates.json", E / folder / "order" / "gates.json"):
            if path.exists():
                for n, g in enumerate(json.loads(path.read_text(encoding="utf-8")), 1):
                    cell = ", ".join(g.get("rules_without_check") or []) or "none"
                    gates.append(f"| {title} | {n} | {g.get('checks')} | {g.get('runs')} | {g.get('failed_runs', '-')} | {cell} | {'yes' if g['released'] else '**no**'} | `{path.relative_to(ROOT).as_posix()}` |")
    out += ["", "## Gate rounds on Larkspur Pantry", "", "The gate releases only if every check passes and every rule has a check.", "",
            "| Run | Round | Checks | Executions | Failed executions | Rules without a check | Released | File |", "|---|---|---|---|---|---|---|---|", *gates]
    out += ["", "## Models by stage", "", "\"Not ok\" counts calls that failed, timed out or were refused.", "",
            "| Run | Stage | Model | Calls | Not ok | Tokens in | Tokens out | USD |", "|---|---|---|---|---|---|---|---|", *models]
    out += ["", "## Test suite", "", "| Commit | Result | File |", "|---|---|---|"]
    for suite in SUITES:
        found = re.findall(r"^(\d+ (?:passed|failed).*)$", (E / suite).read_text(encoding="utf-8"), re.M)
        out.append(f"| `{re.search(r'suite-(\w+)', suite)[1]}` | {found[-1]} | `evidence/{suite}` |")
    files["RESULTS.md"] = "\n".join(out) + "\n"

    rel = ["# Releases", "", "Written by `scripts/build_submission.py`. Do not edit. A version is listed only if it went live; each commit was looked up in its product repository (`evidence/product-repositories.json`).", "",
           "| Run | Version | Order | Live at (UTC) | Commit | In the repository | Deliveries served | Product repository |", "|---|---|---|---|---|---|---|---|"]
    for title, r in releases:
        folder = next(f for f, t, _ in RUNS if t == title)
        served = Counter(x.get("served_by_version") for x in real(load(f"{folder}/{next(p for f, _, p in RUNS if f == folder)}")["deliveries"]))
        home = commits.get(r["commit_sha"])
        rel.append(f"| {title} | {r['version']} | {r['order_id']} | {r['live_at']} | `{r['commit_sha']}` | {'yes' if home else '**NO**'} | {served.get(r['version'], 0)} | {home[0] if home else '-'} |")
    rel += ["", "**Larkspur Pantry: no release.** The gate refused both apps that were built, so nothing went live. Their commits exist but are not releases:", "",
            "| Repository | Commit | Committed at (UTC) | Message |", "|---|---|---|---|"]
    for r in repositories:
        if "/larkspur-" in r["repository"]:
            rel += [f"| {r['repository']} | `{c['sha'][:7]}` | {c['committed_at']} | {c['message'].splitlines()[0]} |" for c in r["commits"]]
    rel += ["", "Halden Trail run 2 also went live, but its release records were not exported, so it is not listed as a release. Its product repository is `interim-prd-3a9ea7638b64`."]
    files["RELEASES.md"] = "\n".join(rel) + "\n"
    return files


if __name__ == "__main__":
    stale = []
    for name, text in build().items():
        path = ROOT / name
        if "--check" in sys.argv:
            stale += [name] if not path.exists() or path.read_text(encoding="utf-8") != text else []
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
            print(name, len(text))
    if stale:
        raise SystemExit(f"out of date: {stale}")

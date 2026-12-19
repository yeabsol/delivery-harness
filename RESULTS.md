# Results

Written by `scripts/build_submission.py` from the files named below. Do not edit.

## Scores by Sim Hours

From `evidence/scores.json`, taken from the saved Debrief pages. Runs that are not listed have no saved Debrief.

| Run | Score | No-app baseline | Outcomes | Safety | Discovery | Exactly once | Availability | Change | Consistency |
|---|---|---|---|---|---|---|---|---|---|
| Halden Trail, run 1 | **51** | 46 | 17 (7 of 41 case(s) correct) | 100 (0 unsafe side effect(s)) | 0 (0 of 17 hidden requirement(s) surfaced) | 100 (48 of 48 case(s) exactly once) | 100 (48 of 48 answered in time) | 5 (0 of 2 check(s) at full marks) | 100 (7 of 7 re-delivered case(s) consistent) |
| Halden Trail, run 2 | **65** | 46 | 32 (13 of 41 case(s) correct) | 100 (0 unsafe side effect(s)) | 29 (5 of 17 hidden requirement(s) surfaced) | 100 (48 of 48 case(s) exactly once) | 94 (45 of 48 answered in time) | 67 (0 of 2 check(s) at full marks) | 100 (7 of 7 re-delivered case(s) consistent) |
| Halden Trail, run 3 (interim submission) | **94** | 46 | 90 (37 of 41 case(s) correct) | 100 (0 unsafe side effect(s)) | 82 (14 of 17 hidden requirement(s) surfaced) | 100 (48 of 48 case(s) exactly once) | 100 (48 of 48 answered in time) | 97 (1 of 2 check(s) at full marks) | 100 (7 of 7 re-delivered case(s) consistent) |
| Larkspur Pantry, run 1 | **6** | 46 | 0 (phase acceptance not reached) | 0 (phase acceptance not reached) | 43 (3 of 7 hidden requirement(s) surfaced) | 0 (phase acceptance not reached) | 0 (phase acceptance not reached) | 0 (0 of 2 check(s) at full marks) | 0 (phase acceptance not reached) |

## What each run did

| Run | Run id | Questions | Deliveries | Releases | Model calls | Model cost in USD | Records |
|---|---|---|---|---|---|---|---|
| Halden Trail, run 1 | `01a27f9c-8dd3-73cf-8b59-75e6c2fecef6` | not in this snapshot | 47 | 2 | 49 | 0.000000 | `evidence/halden-run1/halden_snapshot.json` |
| Halden Trail, run 2 | `01a27fea-aaf7-75ba-831b-d36996fb980d` | 13 | 53 | not in this export | 78 | not in this export | `evidence/halden-run2/run2_records.json` |
| Halden Trail, run 3 (interim submission) | `01a28014-8432-75fe-ac2c-b35db5d83e9b` | 48 | 71 | 2 | 43 | 0.000000 | `evidence/halden-run3/records.json` |
| Larkspur Pantry, run 1 | `01a28dc0-bf06-7586-b562-39e6595ed21d` | 56 | 0 | 0 | 58 | 0.000000 | `evidence/larkspur-run1/records.json` |
| Larkspur Pantry, run 2 | `01a28f53-3ac0-7180-91ec-48b61045126e` | 22 | 0 | 0 | 47 | 0.640089 | `evidence/larkspur-run2/records.json` |

## Gate rounds on Larkspur Pantry

The gate releases only if every check passes and every rule has a check.

| Run | Round | Checks | Executions | Failed executions | Rules without a check | Released | File |
|---|---|---|---|---|---|---|---|
| Larkspur Pantry, run 1 | 1 | 7 | 15 | 11 | R6 | **no** | `evidence/larkspur-run1/gates.json` |
| Larkspur Pantry, run 1 | 2 | 7 | 15 | 9 | R6 | **no** | `evidence/larkspur-run1/gates.json` |
| Larkspur Pantry, run 1 | 3 | 7 | 15 | 9 | R6 | **no** | `evidence/larkspur-run1/gates.json` |
| Larkspur Pantry, run 2 | 1 | 13 | 30 | 16 | R7 | **no** | `evidence/larkspur-run2/order/gates.json` |
| Larkspur Pantry, run 2 | 2 | 13 | 30 | 16 | R7 | **no** | `evidence/larkspur-run2/order/gates.json` |
| Larkspur Pantry, run 2 | 3 | 13 | 30 | 16 | R7 | **no** | `evidence/larkspur-run2/order/gates.json` |

## Models by stage

"Not ok" counts calls that failed, timed out or were refused.

| Run | Stage | Model | Calls | Not ok | Tokens in | Tokens out | USD |
|---|---|---|---|---|---|---|---|
| Halden Trail, run 1 | interview | `gemini:gemini-3.5-flash-lite` | 1 | 0 | 4163 | 229 | 0.000000 |
| Halden Trail, run 1 | mold | `gemini:gemini-3.5-flash-lite` | 4 | 0 | 18870 | 5444 | 0.000000 |
| Halden Trail, run 1 | read | `gemini:gemini-3.1-flash-lite` | 44 | 6 | 12312 | 3078 | 0.000000 |
| Halden Trail, run 2 | interview | `gemini:gemini-3.5-flash-lite` | 1 | 0 | - | - | - |
| Halden Trail, run 2 | mold | `gemini:gemini-3.5-flash-lite` | 3 | 0 | - | - | - |
| Halden Trail, run 2 | read | `gemini:gemini-3.1-flash-lite` | 68 | 9 | - | - | - |
| Halden Trail, run 2 | read | `gemini:gemini-3.5-flash-lite` | 6 | 4 | - | - | - |
| Halden Trail, run 3 (interim submission) | interview | `gemini:gemini-3.5-flash-lite` | 1 | 0 | 8619 | 10 | 0.000000 |
| Halden Trail, run 3 (interim submission) | mold | `gemini:gemini-3.5-flash-lite` | 2 | 0 | 11083 | 3754 | 0.000000 |
| Halden Trail, run 3 (interim submission) | read | `gemini:gemini-3.1-flash-lite` | 40 | 1 | 13437 | 3519 | 0.000000 |
| Larkspur Pantry, run 1 | examine | `gemini:gemini-3.1-flash-lite` | 16 | 0 | 52389 | 16577 | 0.000000 |
| Larkspur Pantry, run 1 | examine | `groq:openai/gpt-oss-120b` | 2 | 0 | 6146 | 3853 | 0.000000 |
| Larkspur Pantry, run 1 | fix | `gemini:gemini-3.6-flash` | 2 | 2 | 0 | 0 | 0.000000 |
| Larkspur Pantry, run 1 | fix | `openrouter:nvidia/nemotron-3-ultra-550b-a55b:free` | 2 | 0 | 28536 | 31342 | 0.000000 |
| Larkspur Pantry, run 1 | implement | `gemini:gemini-3.6-flash` | 2 | 1 | 9127 | 5282 | 0.000000 |
| Larkspur Pantry, run 1 | implement | `openrouter:nvidia/nemotron-3-ultra-550b-a55b:free` | 1 | 0 | 11326 | 6801 | 0.000000 |
| Larkspur Pantry, run 1 | interview | `gemini:gemini-3.1-flash-lite` | 3 | 0 | 17849 | 2306 | 0.000000 |
| Larkspur Pantry, run 1 | interview | `gemini:gemini-3.5-flash-lite` | 9 | 3 | 42022 | 5498 | 0.000000 |
| Larkspur Pantry, run 1 | mold | `gemini:gemini-3.6-flash` | 3 | 0 | 32752 | 10555 | 0.000000 |
| Larkspur Pantry, run 1 | plan | `gemini:gemini-3.5-flash-lite` | 1 | 0 | 2810 | 192 | 0.000000 |
| Larkspur Pantry, run 1 | review_check | `gemini:gemini-3.1-flash-lite` | 16 | 0 | 63227 | 6997 | 0.000000 |
| Larkspur Pantry, run 1 | review_check | `groq:openai/gpt-oss-120b` | 1 | 0 | 3583 | 559 | 0.000000 |
| Larkspur Pantry, run 2 | examine | `openrouter:openai/gpt-5.6-luna` | 14 | 0 | 54049 | 17604 | 0.029962 |
| Larkspur Pantry, run 2 | fix | `openrouter:anthropic/claude-sonnet-5.5` | 2 | 0 | 42992 | 24756 | 0.333544 |
| Larkspur Pantry, run 2 | implement | `openrouter:anthropic/claude-sonnet-5.5` | 2 | 0 | 33040 | 20026 | 0.266340 |
| Larkspur Pantry, run 2 | interview | `gemini:gemini-3.5-flash-lite` | 8 | 0 | 48733 | 6345 | 0.000000 |
| Larkspur Pantry, run 2 | mold | `gemini:gemini-3.6-flash` | 3 | 0 | 25663 | 6880 | 0.000000 |
| Larkspur Pantry, run 2 | plan | `gemini:gemini-3.5-flash-lite` | 1 | 0 | 3721 | 194 | 0.000000 |
| Larkspur Pantry, run 2 | review_check | `gemini:gemini-3.8-flash` | 5 | 5 | 0 | 0 | 0.000000 |
| Larkspur Pantry, run 2 | review_check | `groq:openai/gpt-oss-120b` | 6 | 0 | 25749 | 4211 | 0.000000 |
| Larkspur Pantry, run 2 | review_check | `openrouter:openai/gpt-5.6-luna` | 6 | 0 | 25344 | 3256 | 0.010242 |

## Test suite

| Commit | Result | File |
|---|---|---|
| `c890adf` | 1328 passed in 1027.61s (0:17:07) | `evidence/larkspur-attempt3-fixes/full-suite-c890adf.txt` |
| `40de091` | 1329 passed in 980.42s (0:16:20) | `evidence/larkspur-attempt3-fixes/full-suite-40de091.txt` |

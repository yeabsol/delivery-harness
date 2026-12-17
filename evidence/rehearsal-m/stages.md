| Stage | Result | Seconds | Models: calls, input+output tokens |
|---|---|---|---|
| discover | ok | 91.1 | gemini-3.5-flash-lite 21 (0 failed), 74279+8644 tokens |
| mold | ok | 349.0 | gemini-3.5-flash-lite 1 (0 failed), 5365+14 tokens; gemini-3.6-flash 3 (0 failed), 19063+10191 tokens |
| plan | ok | 8.1 | gemini-3.5-flash-lite 1 (0 failed), 3105+263 tokens |
| scaffold | ok | 0.0 | none |
| implement | ok | 169.1 | nvidia/nemotron-3-ultra-550b-a55b:free 1 (0 failed), 7804+7201 tokens |
| examine | ok | 3.8 | openai/gpt-oss-120b 1 (0 failed), 2683+2221 tokens |
| examine | ok | 2.0 | gemini-3.1-flash-lite 1 (0 failed), 2862+292 tokens |
| examine | ok | 5.7 | gemini-3.1-flash-lite 2 (0 failed), 5792+1487 tokens |
| examine | ok | 2.0 | gemini-3.1-flash-lite 1 (0 failed), 2857+320 tokens |
| examine | ok | 3.8 | gemini-3.1-flash-lite 1 (0 failed), 2872+1093 tokens |
| examine | failed | 10.4 | gemini-3.1-flash-lite 3 (0 failed), 9015+3411 tokens |
| examine | ok | 5.0 | gemini-3.1-flash-lite 1 (0 failed), 2891+1046 tokens |
| examine | ok | 3.5 | gemini-3.1-flash-lite 1 (0 failed), 2850+1208 tokens |
| examine | ok | 2.6 | gemini-3.1-flash-lite 1 (0 failed), 2872+885 tokens |
| examine | ok | 2.1 | gemini-3.1-flash-lite 1 (0 failed), 2852+411 tokens |
| examine | ok | 1.9 | gemini-3.1-flash-lite 1 (0 failed), 2850+411 tokens |
| implement | ok | 96.3 | nvidia/nemotron-3-ultra-550b-a55b:free 1 (0 failed), 9829+5641 tokens |
| evaluate | failed | 36.2 | gemini-3.1-flash-lite 5 (0 failed), 18754+1478 tokens; openai/gpt-oss-120b 1 (0 failed), 3488+2600 tokens |
| fix | ok | 275.6 | nvidia/nemotron-3-ultra-550b-a55b:free 1 (0 failed), 11709+12896 tokens |
| evaluate | failed | 34.3 | gemini-3.1-flash-lite 4 (0 failed), 15185+1345 tokens |
| fix | ok | 665.5 | nvidia/nemotron-3-ultra-550b-a55b:free 1 (0 failed), 11262+30351 tokens |
| evaluate | failed | 13.4 | none |

| Model | Calls | Failed | Input | Output | Outside stages |
|---|---|---|---|---|---|
| gemini:gemini-3.1-flash-lite | 22 | 0 | 71652 | 13387 | 0 |
| gemini:gemini-3.5-flash-lite | 23 | 0 | 82749 | 8921 | 0 |
| gemini:gemini-3.6-flash | 3 | 0 | 19063 | 10191 | 0 |
| groq:openai/gpt-oss-120b | 2 | 0 | 6171 | 4821 | 0 |
| openrouter:nvidia/nemotron-3-ultra-550b-a55b:free | 4 | 0 | 40604 | 56089 | 0 |

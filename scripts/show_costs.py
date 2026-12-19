"""What each model was asked and what it cost, from the harness's own records. Reads only."""

import os
import sqlite3
from pathlib import Path

if __name__ == "__main__":
    file = Path(os.environ.get("SIMHOURS_WORKDIR") or "data") / "state" / "harness.sqlite3"
    with sqlite3.connect(f"file:{file}?mode=ro", uri=True) as db:
        for row in db.execute("""SELECT stage, model, outcome, COUNT(*), COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0),
                                 ROUND(COALESCE(SUM(cost_usd),0),6) FROM model_calls GROUP BY 1,2,3 ORDER BY 7 DESC"""):
            print(*row, sep=" | ")
        print("total USD:", db.execute("SELECT ROUND(COALESCE(SUM(cost_usd),0),6) FROM model_calls").fetchone()[0])

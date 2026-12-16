import sqlite3,sys,glob
for f in glob.glob("/data/**/harness.sqlite3",recursive=True):
    d=sqlite3.connect(f); d.row_factory=sqlite3.Row
    print(f, "integrity:", d.execute("pragma integrity_check").fetchone()[0])
    for t in [r[0] for r in d.execute("select name from sqlite_master where type='table'")]:
        cols=[c[1] for c in d.execute(f"pragma table_info({t})")]
        for c in ("state","outcome","status"):
            if c in cols: print("  ",t,c,[tuple(r) for r in d.execute(f"select {c},count(*) from {t} group by {c}")])

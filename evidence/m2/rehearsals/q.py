import sqlite3
d=sqlite3.connect("/data/state/harness.sqlite3"); d.row_factory=sqlite3.Row
for r in d.execute("select seq,person,question,answer from conversations"): print(r["seq"],r["person"],"|",r["question"][:150],"|",r["answer"][:110])
for r in d.execute("select stage,model,input_tokens,output_tokens,latency_ms,outcome,substr(note,1,420) n from model_calls"): print(tuple(r))
for r in d.execute("select stage,harness,model,outcome,duration_ms,commit_sha,note from ledger"): print(tuple(r))

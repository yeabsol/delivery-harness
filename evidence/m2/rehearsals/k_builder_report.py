import json,glob,sys
sys.path[:0]=["/app/src"]
from harness.pipeline import _report
from harness.checks import Result
d=glob.glob("/data/orders/*/")[0]; L=lambda n: json.load(open(d+n+".json"))
print(_report(L("mold"),[Result(**r) for r in L("results-5")]))

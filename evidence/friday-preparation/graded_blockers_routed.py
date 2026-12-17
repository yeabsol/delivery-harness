"""Runs one of Codex's scripts unchanged, but with the channel that the new policy needs in every guard that asks for an approval."""
import runpy, sys
import harness.mold as m
old = m.Guard.__init__
def init(self, *a, **k):
    old(self, *a, **k)
    if self.approval_tool and self.approval_route is None: object.__setattr__(self, "approval_route", {"channel": "c"})
m.Guard.__init__ = init
runpy.run_path(sys.argv[1], run_name="__main__")

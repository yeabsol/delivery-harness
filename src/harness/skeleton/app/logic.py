"""The client's rules. Written from mold/mold.json by the builder."""

from .kit import rejected


def handle(event, ctx):
    return rejected("Nothing is built yet.")

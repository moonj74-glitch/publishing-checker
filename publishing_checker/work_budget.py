"""A shared diagnostic work budget; exact equality does not use heuristics."""

from contextvars import ContextVar
from difflib import SequenceMatcher
from functools import wraps
from time import monotonic

# Estimated cost units, not operations: matcher() charges cells x the longest paragraph length,
# about 100 times the real work. Measured 2026-11-06 (Linux, 4 CPUs): a 160,000-word book of
# 2,400 paragraphs and 800 footnotes, every footnote edited, charged 290 million units and took
# 2.5 s with 13 MB; at 60 million it fell back to the whole-text comparison (first difference
# only). Time stays bounded by MAX_SECONDS and memory by the per-call caps in matcher().
MAX_WORK = 400_000_000
MAX_MATCH_CELLS = 250_000
MAX_FEATURE_CHARS = 20_000
MAX_TOKENS = 8192
MAX_SECONDS = 15
ACTIVE = ContextVar("comparison_budget", default=None)


class DetailLimit(Exception):
    pass


class WorkBudget:
    def __init__(self):
        self.remaining = MAX_WORK
        self.deadline = monotonic() + MAX_SECONDS

    def charge(self, amount=1):
        self.remaining -= amount
        if self.remaining < 0 or monotonic() > self.deadline:
            raise DetailLimit("Detailed comparison reached its work or time limit.")


def charge(amount=1):
    budget = ACTIVE.get()
    if budget is not None:
        budget.charge(amount)


def bounded(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        token = ACTIVE.set(WorkBudget()) if ACTIVE.get() is None else None
        try:
            return fn(*args, **kwargs)
        finally:
            if token is not None:
                ACTIVE.reset(token)
    return wrapped


def matcher(a, b):
    # Charge worst-case cells * comparison cost before entering difflib, which
    # has no cancellation hook. Every call is capped as well as the whole run.
    cells = (len(a) + 1) * (len(b) + 1)
    width = max((len(x) for x in a), default=1) + max((len(x) for x in b), default=1)
    cost = cells * max(1, width)
    if cells > MAX_MATCH_CELLS or cost > 40_000_000:
        raise DetailLimit("Detailed sequence matching exceeds its safety budget.")
    charge(cost)
    return SequenceMatcher(None, a, b, autojunk=False)

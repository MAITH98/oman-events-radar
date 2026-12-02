"""Shared test fixtures: the real sources.json, its rules and venue aliases, an adapter context and ev()."""

import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from radar import adapters, model  # noqa: E402

D = dt.date
with open(os.path.join(ROOT, "sources.json"), encoding="utf-8") as _fh:
    CFG = json.load(_fh)
RULES = CFG["rules"]
ALIASES = CFG["venue_aliases"]
CTX = adapters.Context(today=D(2026, 12, 1), root=ROOT)


def ev(title, start, **kw):
    return model.Event(title, start, **kw)

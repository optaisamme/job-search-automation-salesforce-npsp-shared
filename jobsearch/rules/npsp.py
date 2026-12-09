"""NPSP labeling. Labels only explicit mentions of the Nonprofit Success Pack.
Never infers NPSP from the employer being a nonprofit. Nonprofit Cloud is distinct."""
from __future__ import annotations

import re

from ..text import excerpt

NPSP_RE = re.compile(r"\bnon[\s-]?profit\s+success\s+pack\b|\bNPSP\b", re.I)
NPC_RE = re.compile(r"\bnon[\s-]?profit\s+cloud\b", re.I)


def detect(text: str) -> dict:
    hits = [excerpt(text[max(0, m.start() - 100): m.end() + 100]) for m in NPSP_RE.finditer(text)]
    npc = [excerpt(text[max(0, m.start() - 100): m.end() + 100]) for m in NPC_RE.finditer(text)]
    return {"npsp": bool(hits), "npsp_excerpts": hits[:3], "nonprofit_cloud_mentioned": bool(npc),
            "nonprofit_cloud_excerpts": npc[:3]}

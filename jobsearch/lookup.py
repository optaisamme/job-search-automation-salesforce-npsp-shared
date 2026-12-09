"""Jobs whose link could not be checked automatically, so the employer's own posting
should be looked up (a third-party listing, or a site that blocks automated checks)."""
from __future__ import annotations

import json
import urllib.parse

from .agencies import is_agency


def needs_employer_posting(db) -> list[dict]:
    from .report import seen_recently_sql
    rows = db.execute(
        "SELECT id, employer, title, canonical_url, source_urls, reasons, verification, first_seen FROM jobs "
        "WHERE closed_at IS NULL AND status = 'Needs Verification'" + seen_recently_sql(db) +
        " ORDER BY first_seen DESC, id").fetchall()
    out = []
    for r in rows:
        link = employer_search_link(r)
        if not link:
            continue
        ver = json.loads(r["verification"] or "{}") or {}
        out.append({
            "job_id": r["id"], "employer": (r["employer"] or "").strip(), "title": r["title"],
            "current_link": (json.loads(r["source_urls"] or "[]") or [r["canonical_url"]])[0],
            "why": ver.get("status") or "third-party",
            "search_link": link,
            "first_seen": (r["first_seen"] or "")[:10],
        })
    return out


def employer_search_link(r) -> str | None:
    """A web search for the employer's own posting, for a job whose link could not be checked (a third-party
    listing, or a site that blocks automated checks). None when the link was checked or the employer is unknown."""
    reasons = " ".join(json.loads(r["reasons"] or "[]"))
    ver = json.loads(r["verification"] or "{}") or {}
    link_problem = ver.get("status") in ("blocked", "unverified", "js_required", "error") or "third-party" in reasons
    employer = (r["employer"] or "").strip()
    if not link_problem or not employer or not r["title"] or is_agency(employer):
        return None
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(f'"{employer}" "{r["title"]}" careers')

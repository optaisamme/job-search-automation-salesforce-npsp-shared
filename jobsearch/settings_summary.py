"""'Your settings for this search': the settings a search used, shown at the top of its report."""
from __future__ import annotations

import re
from pathlib import Path

# Relative to reports/latest.md on github.com: this repository's settings file (it has no questionnaire)
CHANGE_LINK = "../config/search_profile.toml"


def _list(items) -> str:
    items = [str(x) for x in (items or []) if str(x).strip()]
    return ", ".join(items) if items else "none"


def _plain(pattern: str) -> str:
    """'account\\s+executive' -> 'account executive' (title patterns, shown in plain words)."""
    p = re.sub(r"\\s[+*]|\\s", " ", pattern)
    p = re.sub(r"\\b|\.\?|[()?^$\\]", "", p)
    return re.sub(r"\s+", " ", p).strip()


def rows(root: Path, prof: dict, exp: dict) -> list[list[str]]:
    from .rules import salary, certs
    from .titles import TitleMatcher
    from .adapters.aggregators import search_size, SEARCH_SIZE_DEFAULTS
    cand = prof.get("candidate", {}) or {}
    tr = prof.get("title_rules", {}) or {}
    out = [["Job titles", _list(t.get("family") for t in prof.get("titles", []))],
           ["Search words", _list((prof.get("search") or {}).get("queries"))],
           ["Where you can work", f"Remote only; the job must allow {cand.get('home_state', 'New Mexico')}"],
           ["Lowest single salary", f"${salary.SINGLE_MIN:,}"],
           ["Lowest start of a salary range", f"${salary.RANGE_LOWER_MIN:,}"],
           ["A salary range must end above", f"${salary.RANGE_UPPER_GT:,}"],
           ["Salesforce Cloud rule", "a job is left out if it requires prior experience with a named Salesforce Cloud"],
           ["Certifications you could get before being hired", _list(n for n, _ in certs.ALLOWED)],
           ["Title words to skip", _list([_plain(p) for p in tr.get("exclude", [])] + list(tr.get("exclude_words", [])))],
           ["Employers to skip", _list((prof.get("employer_rules") or {}).get("exclude"))],
           ["Skills-based matching", TitleMatcher(prof, exp.get("skills", [])).skills.summary()],
           ["Your skills (experience profile)", _list(s.get("name") for s in exp.get("skills", []))]]
    sz = search_size({"search_size": prof.get("search_size") or {}})
    out.append(["How many jobs to look through",
                ("Recommended: " if sz == SEARCH_SIZE_DEFAULTS else "")
                + f"{sz['newest_jobs_per_site']:,} newest jobs per site, {sz['jobs_per_search_word']:,} for each search word, "
                  f"Jobicy up to {sz['jobicy_max_jobs']:,}"])
    return out


def section(pairs: list[list[str]] | None, link: str = CHANGE_LINK, title: str = "Your settings for this search") -> list[str]:
    if not pairs:
        return []
    cell = lambda x: str(x).replace("|", "/").replace("\n", " ")
    L = [f"## {title}", "", f"[click here to change these settings]({link})", "",
         "| Setting | Your answer |", "|---|---|"]
    L += [f"| {cell(k)} | {cell(v)} |" for k, v in pairs]
    return L + [""]

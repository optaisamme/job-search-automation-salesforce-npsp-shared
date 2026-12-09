"""Write RESULTS.md: one page showing what the job search currently has for you.

Rewritten after every run, whether or not anything new was found:
  * jobs that currently pass all rules (with application links),
  * near misses (failed exactly one rule) that are still listed,
  * what was new in the last run,
  * where everything else is.
Also appended to the GitHub Actions run page when run inside GitHub Actions.
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys  # noqa: E402
sys.path.insert(0, str(ROOT))


def _j(v, default):
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def _rule(rules, name):
    for r in rules or []:
        if r.get("rule") == name:
            return r.get("reason", "")
    return ""


def _cell(x) -> str:
    """Table cell text: a "|" inside a job title or company name would break the table."""
    return str(x if x is not None else "").replace("|", "/").replace("\n", " ")


def build() -> str:
    dbp = ROOT / "data/jobs.sqlite"
    if not dbp.exists():
        return "# Job search results\n\nNo search has run yet.\n"
    db = sqlite3.connect(dbp)
    db.row_factory = sqlite3.Row
    last = db.execute("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    from jobsearch.report import seen_recently_sql
    # not found in the last 3 searches: most likely taken down, not listed
    qualified = db.execute("SELECT * FROM jobs WHERE status='Qualified' AND closed_at IS NULL" + seen_recently_sql(db) +
                           " ORDER BY first_seen DESC").fetchall()
    from jobsearch.report import near_misses
    near = near_misses(db)
    out_path = ROOT / "out/outbox.json"
    outbox = _j(out_path.read_text(), {}) if out_path.exists() else {}

    L = ["# Job search results", ""]
    if last:
        c = _j(last["counts"], {})
        L += [f"**Last search:** {last['finished_at']} UTC. Checked {c.get('discovered', 0)} listings; "
              f"{c.get('title_matched', 0)} matched your job titles"
              + (f" and {c['skills_matched']} matched your skills" if c.get("skills_matched") else "") + ".", ""]
    from jobsearch.settings_summary import section as settings_section, rows as settings_rows
    used = _j(last["counts"], {}).get("settings_used") if last else None
    if not used:   # searches before 2026-11-07 did not save their settings: show the current ones
        try:
            from jobsearch.pipeline import load_config
            used = settings_rows(ROOT, *load_config(ROOT))
        except Exception:  # noqa: BLE001
            used = None
    L += settings_section(used, link="config/search_profile.toml", title="Your settings for the last search")
    L += ["## New in the last search", ""]
    from jobsearch.report import new_in_run, new_jobs_table
    ids, near_new = new_in_run(db, last["id"]) if last else ([], 0)
    if ids:
        L.append(f"**{len(ids)} new job{'s' if len(ids) != 1 else ''} that match all your rules**")
        L += [""] + new_jobs_table(db, ids)
    elif near_new:
        L += ["No new qualifying jobs. New near misses are in the near-miss table below.", ""]
    else:
        L += ["Nothing new in the last search. The jobs below were already reported earlier.", ""]

    from jobsearch.report import _label, _salary_cell
    from jobsearch.skills_match import SKILLS_FAMILY

    def match_rows(rows, skills=False):
        from jobsearch.report import skills_matched_cell
        out = ["| Job | Company |" + (" Skills matched |" if skills else "") + " Salary | Location | Apply | First found |",
               "|---|---|" + ("---|" if skills else "") + "---|---|---|---|"]
        for r in rows:
            ver = _j(r["verification"], {}) or {}
            link = ver.get("apply_url") or r["apply_url"] or r["canonical_url"] or ""
            route = (" (third-party site, link not checked)" if (ver.get("detail") or "").startswith("Listed in the Himalayas job feed")
                     else " (third-party)" if ver.get("apply_route") == "third_party" else "")
            sal = _salary_cell(r)
            sk = f"{skills_matched_cell(r)} | " if skills else ""
            out.append(f"| {_cell(_label(r))} | {_cell(r['employer'])} | {_cell(sk[:-3]) + ' | ' if sk else ''}{_cell(sal)} | {_cell(r['location_text'])} | "
                       f"[Apply]({link}){route} | {(r['first_seen'] or '')[:10]} |")
        return out

    by_title = [r for r in qualified if r["family"] != SKILLS_FAMILY]
    by_skills = [r for r in qualified if r["family"] == SKILLS_FAMILY]
    L += [f"## Jobs that currently match all your rules ({len(qualified)})", ""]
    L += match_rows(by_title) if by_title else ["None right now." if not by_skills else "None with your job titles right now."]
    if by_skills:
        L += ["", f"### Matches by skills (other titles) ({len(by_skills)})", "",
              "Their title is not one of yours, but the listing has your required keywords and enough of your skills.", ""]
        L += match_rows(by_skills, skills=True)
    L += ["", f"## Near Misses: Jobs that did not match one of your rules ({len(near)})", "",
          "Jobs that are not remote are not listed.", ""]
    if near:
        from jobsearch.sources_summary import found_by
        L += ["| Job | Company | Why it did not match | Link | Found by | First found |", "|---|---|---|---|---|---|"]
        from jobsearch.report import near_miss_reason, unchecked_note, near_miss_link
        for r in near:
            why = ("; ".join(near_miss_reason(x) for x in (_j(r["reasons"], []) or [])) + unchecked_note(r)).replace("|", "/")
            link = near_miss_link(r)
            L.append(f"| {_cell(_label(r))} | {_cell(r['employer'])} | {_cell(why)} | [Link]({link}) | {_cell(found_by(r))} | {(r['first_seen'] or '')[:10]} |")
    else:
        L.append("None right now.")
    from jobsearch.lookup import needs_employer_posting
    look = needs_employer_posting(db)
    L += ["", f"## Jobs whose link could not be checked automatically ({len(look)})", "",
          "These come from job sites that block automated checks, or only from a third-party site. "
          "The automation does not get around those blocks. Use **Find employer posting** to search for the "
          "same job on the employer's own website, then apply there.", ""]
    if look:
        L += ["| Job | Company | Listing found | Find the employer's posting | First found |", "|---|---|---|---|---|"]
        for x in look:
            L.append(f"| {_cell(x['title'])} | {_cell(x['employer'])} | [Listing]({x['current_link']}) | "
                     f"[Find employer posting]({x['search_link']}) | {x.get('first_seen', '')} |")
    else:
        L.append("None right now.")
    if last:
        from jobsearch.sources_summary import section as where_section
        L += [""] + where_section(_j(last["sources"], []), last["started_at"], last["finished_at"])
    L += ["", "## Full report", "",
          "The jobs found in the last search (matches, jobs that need checking, and near misses) are in "
          "[reports/latest.md](reports/latest.md).", ""]
    L += [""] + _manual_boards()
    return "\n".join(L)


def _manual_boards() -> list[str]:
    """One-click searches on popular boards this tool does not search automatically."""
    import tomllib
    from jobsearch import manual_boards
    try:
        with open(ROOT / "config/search_profile.toml", "rb") as f:
            queries = tomllib.load(f).get("search", {}).get("queries", [])
    except (OSError, ValueError):
        queries = []
    return manual_boards.section(queries, True, "New Mexico")


def main() -> int:
    text = build()
    (ROOT / "RESULTS.md").write_text(text)
    # only now, with the page written, are this search's new jobs recorded as shown
    outbox_p = ROOT / "out/outbox.json"
    if outbox_p.exists() and (ROOT / "data/jobs.sqlite").exists():
        from jobsearch.pipeline import record_shown
        record_shown(ROOT / "data/jobs.sqlite", json.loads(outbox_p.read_text()).get("notification_ids", []))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            base = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY', '')}/blob/main/"
            f.write(text.replace("](reports/", "](" + base + "reports/").replace("](config/", "](" + base + "config/")
                    + f"\n\nFull results page: {base}RESULTS.md\n")
    print("Wrote RESULTS.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

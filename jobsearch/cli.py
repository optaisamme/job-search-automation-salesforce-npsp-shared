"""Command line interface.

  python -m jobsearch run [--dry-run] [--sources a,b] [--no-render]
  python -m jobsearch outbox prepare            # re-verify pending alerts, write out/outbox.json
  python -m jobsearch outbox mark --ids 1,2 --status delivered|failed --channel gmail_draft --ref <id> [--error msg]
  python -m jobsearch outbox list
  python -m jobsearch report
  python -m jobsearch boards add --ats greenhouse --board <token> --employer "<name>"
  python -m jobsearch status
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import pipeline
from .store import Store

ROOT = Path(__file__).resolve().parent.parent


def _setup_logging(root: Path):
    (root / "logs").mkdir(exist_ok=True)
    fmt = logging.Formatter('{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)r}')
    h1 = logging.FileHandler(root / "logs/jobsearch.log")
    h1.setFormatter(fmt)
    h2 = logging.StreamHandler(sys.stderr)
    h2.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[h1, h2])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="jobsearch")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--db", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--sources", default=None)
    r.add_argument("--no-render", action="store_true")
    o = sub.add_parser("outbox")
    o.add_argument("action", choices=["prepare", "mark", "list"])
    o.add_argument("--ids", default="")
    o.add_argument("--status", choices=["delivered", "failed"], default=None)
    o.add_argument("--channel", default="gmail_draft")
    o.add_argument("--ref", default=None)
    o.add_argument("--error", default=None)
    o.add_argument("--no-render", action="store_true")
    sub.add_parser("report")
    b = sub.add_parser("boards")
    b.add_argument("action", choices=["add", "list"])
    b.add_argument("--ats")
    b.add_argument("--board")
    b.add_argument("--employer")
    sub.add_parser("status")
    sub.add_parser("needs-employer-posting",
                   help="list open jobs whose only link is third-party or blocked, so the employer's own posting can be looked up")
    a = ap.parse_args(argv)
    root = Path(a.root)
    db = Path(a.db) if a.db else root / "data/jobs.sqlite"
    _setup_logging(root)

    if a.cmd == "run":
        info = pipeline.run(root, db, dry_run=a.dry_run, sources=a.sources.split(",") if a.sources else None,
                            use_renderer=not a.no_render)
        print(json.dumps({k: info[k] for k in ("run_id", "mode", "is_baseline", "counts", "report")}, indent=2))
        print(json.dumps([{k: s[k] for k in ("name", "state", "detail", "fetched", "matched")} for s in info["sources"]], indent=2))
        return 0
    if a.cmd == "outbox":
        if a.action == "prepare":
            out = pipeline.prepare_outbox(root, db, use_renderer=not a.no_render)
            (root / "out").mkdir(exist_ok=True)
            (root / "out/outbox.json").write_text(json.dumps(out, indent=2))
            print(json.dumps(out, indent=2))
            return 0
        st = Store(db)
        if a.action == "list":
            for n in st.db.execute("SELECT n.id, n.kind, n.status, n.attempts, n.channel_ref, j.employer, j.title FROM notifications n JOIN jobs j ON j.id=n.job_id ORDER BY n.id"):
                print(dict(n))
            return 0
        if not a.status or not a.ids:
            print("--ids and --status required", file=sys.stderr)
            return 2
        for nid in [int(x) for x in a.ids.split(",") if x.strip()]:
            st.mark_notification(nid, a.status, channel=a.channel, ref=a.ref, error=a.error)
        print(f"marked {a.ids} {a.status}")
        return 0
    if a.cmd == "report":
        st = Store(db)
        last = st.db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        info = {"started_at": last["started_at"] if last else None, "mode": last["mode"] if last else None,
                "is_baseline": bool(last["is_baseline"]) if last else False,
                "sources": json.loads(last["sources"] or "[]") if last else [], "errors": json.loads(last["errors"] or "[]") if last else []}
        from . import report
        print(report.build(st, info, root / "reports"))
        return 0
    if a.cmd == "boards":
        boards = pipeline.load_boards(root)
        if a.action == "list":
            print(json.dumps(boards, indent=2))
            return 0
        pipeline.save_boards(root, boards, [{"ats": a.ats, "board": a.board, "employer": a.employer}])
        print("added")
        return 0
    if a.cmd == "needs-employer-posting":
        st = Store(db)
        rows = st.db.execute(
            "SELECT id, employer, title, canonical_url, source_urls, reasons, verification, authoritative FROM jobs "
            "WHERE closed_at IS NULL AND status = 'Needs Verification' ORDER BY id").fetchall()
        from .agencies import is_agency
        out = []
        for r in rows:
            reasons = " ".join(json.loads(r["reasons"] or "[]"))
            ver = json.loads(r["verification"] or "{}") or {}
            blocked = ver.get("status") in ("blocked", "unverified", "js_required", "error") or "third-party" in reasons
            # only jobs where the link check is the problem (not jobs rejected by a filter rule)
            if not blocked or is_agency(r["employer"]):
                continue  # link is not the problem, or a recruiting agency hides the real employer
            if r["employer"] and r["title"]:
                out.append({"job_id": r["id"], "employer": r["employer"], "title": r["title"],
                            "current_link": (json.loads(r["source_urls"] or "[]") or [r["canonical_url"]])[0],
                            "why": ver.get("status") or "third-party"})
        print(json.dumps(out, indent=1))
        return 0
    if a.cmd == "status":
        st = Store(db)
        for r_ in st.db.execute("SELECT id, started_at, finished_at, mode, is_baseline, success, counts FROM runs ORDER BY id DESC LIMIT 5"):
            print(dict(r_))
        print("baseline_done:", st.baseline_done())
        print("pending notifications:", len(st.pending_notifications()))
        return 0
    return 1

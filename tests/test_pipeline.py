"""Pipeline, verification, dedupe, newness and notification tests (TEST FIXTURES only)."""
import json

from jobsearch import pipeline, verify
from jobsearch.models import RawPosting
from jobsearch.store import Store

from conftest import FakeClient, gh_job, setup_board, job_page, GOOD_DESC


def run(root, client, sources=("ats_watchlist",)):
    return pipeline.run(root, root / "data/jobs.sqlite", sources=list(sources), use_renderer=False, client=client, fixtures=True)


def notifs(root):
    st = Store(root / "data/jobs.sqlite")
    return [dict(r) for r in st.db.execute("SELECT * FROM notifications ORDER BY id")]


def jobs(root):
    st = Store(root / "data/jobs.sqlite")
    return [dict(r) for r in st.db.execute("SELECT * FROM jobs ORDER BY id")]


# ---------------------------------------------------------------- verification
def test_verified_job_qualifies(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    info = run(root, c)
    j = jobs(root)[0]
    assert j["status"] == "Qualified", j["reasons"]
    assert j["npsp"] == 1
    assert json.loads(j["verification"])["apply_route"] == "employer_ats"
    assert info["is_baseline"]


def test_closed_job_detected_via_ats_api(root):
    c = FakeClient()
    job = gh_job(1, "Salesforce Administrator")
    setup_board(c, [job])
    del c.routes["https://boards-api.greenhouse.io/v1/boards/acme/jobs/1?pay_transparency=true"]
    p = RawPosting("greenhouse", job["absolute_url"], "Acme Nonprofit", job["title"], "", ats="greenhouse",
                   ats_board="acme", ats_job_id="1", canonical_url=job["absolute_url"], apply_url=job["absolute_url"], authoritative=True)
    assert verify.verify(c, p, use_renderer=False).status == "closed"


def test_misleading_http_200_closed_page(root):
    c = FakeClient()
    c.set("https://careers.example.org/jobs/77", job_page("Salesforce Administrator", "Example Org", apply=False, closed=True))
    p = RawPosting("employer_page", "x", "Example Org", "Salesforce Administrator", "", canonical_url="https://careers.example.org/jobs/77",
                   apply_url="https://careers.example.org/jobs/77", authoritative=True)
    v = verify.verify(c, p, use_renderer=False)
    assert v.http_status == 200 and v.status == "closed"


def test_generic_careers_redirect(root):
    c = FakeClient()
    c.set("https://example.org/jobs/77", "<html><title>Careers</title><body>Join our team! See open roles.</body></html>",
          final_url="https://example.org/careers")
    p = RawPosting("employer_page", "x", "Example Org", "Salesforce Administrator", "", canonical_url="https://example.org/jobs/77",
                   apply_url="https://example.org/jobs/77", authoritative=True)
    v = verify.verify(c, p, use_renderer=False)
    assert v.status == "generic" and v.final_url == "https://example.org/careers"


def test_redirect_to_different_job(root):
    c = FakeClient()
    c.set("https://job-boards.greenhouse.io/acme/jobs/5", job_page("Data Engineer", "Acme"),
          final_url="https://job-boards.greenhouse.io/acme/jobs/9")
    p = RawPosting("employer_page", "x", "Acme", "Salesforce Administrator", "", canonical_url="https://job-boards.greenhouse.io/acme/jobs/5",
                   apply_url="https://job-boards.greenhouse.io/acme/jobs/5", authoritative=True)
    assert verify.verify(c, p, use_renderer=False).status == "mismatch"


def test_page_without_apply_route_not_verified(root):
    c = FakeClient()
    c.set("https://example.org/jobs/1", job_page("Salesforce Administrator", "Example Org", apply=False))
    p = RawPosting("employer_page", "x", "Example Org", "Salesforce Administrator", "", canonical_url="https://example.org/jobs/1",
                   apply_url="https://example.org/jobs/1", authoritative=True)
    assert verify.verify(c, p, use_renderer=False).status == "unverified"


def test_third_party_listing_with_working_link_qualifies_labeled(root):
    c = FakeClient()
    url = "https://remoteok.com/remote-jobs/salesforce-administrator-9"
    c.set("https://remoteok.com/api", [{"legal": "notice"}, {
        "id": 9, "url": url, "apply_url": url, "position": "Salesforce Administrator",
        "company": "Unknown Co", "location": "USA", "description": GOOD_DESC}])
    c.set(url, job_page("Salesforce Administrator", "Unknown Co"))
    run(root, c, sources=("remoteok",))
    j = jobs(root)[0]
    assert j["status"] == "Qualified"
    assert json.loads(j["verification"])["apply_route"] == "third_party"


def test_third_party_listing_with_dead_link_needs_verification(root):
    c = FakeClient()
    c.set("https://remoteok.com/api", [{"legal": "notice"}, {
        "id": 9, "url": "https://www.linkedin.com/jobs/view/1", "apply_url": "https://www.linkedin.com/jobs/view/1",
        "position": "Salesforce Administrator", "company": "Unknown Co", "location": "USA", "description": GOOD_DESC}])
    run(root, c, sources=("remoteok",))
    assert jobs(root)[0]["status"] == "Needs Verification"
    assert not any("linkedin.com" in u for u in c.calls)


# ---------------------------------------------------------------- dedupe
def test_duplicate_across_boards(root):
    c = FakeClient()
    job = gh_job(1, "Salesforce Administrator")
    setup_board(c, [job])
    c.set("https://remoteok.com/api", [{"legal": "notice"}, {
        "id": 3, "url": "https://remoteok.com/remote-jobs/3", "company": "Acme Nonprofit", "position": "Sr. Salesforce Administrator",
        "description": GOOD_DESC, "location": "USA", "apply_url": job["absolute_url"]}])
    run(root, c, sources=("ats_watchlist", "remoteok"))
    js = jobs(root)
    gh = [j for j in js if j["ats_job_id"] == "1"]
    assert len(gh) == 1
    srcs = json.loads(gh[0]["source_urls"])
    assert any("remoteok.com" in s for s in srcs)  # third-party copy merged into the employer record


# ---------------------------------------------------------------- baseline / newness
def test_baseline_suppresses_alerts_and_repeat_suppression(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    n = notifs(root)
    assert len(n) == 1 and n[0]["status"] == "suppressed_baseline"
    run(root, c)
    assert len(notifs(root)) == 1  # no repeat


def test_new_job_after_baseline_queued_once(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Business Systems Analyst")])
    info = run(root, c)
    assert info["counts"]["notifications_queued"] == 1
    pend = [x for x in notifs(root) if x["status"] == "pending"]
    assert len(pend) == 1 and pend[0]["kind"] == "new"
    run(root, c)
    assert len([x for x in notifs(root) if x["status"] == "pending"]) == 1


def test_minor_edit_not_new(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    setup_board(c, [gh_job(1, "Salesforce Administrator", desc=GOOD_DESC + "<p>Updated 2026-10-15.</p>")])
    run(root, c)
    assert len(jobs(root)) == 1 and len(notifs(root)) == 1


def test_newly_verified_label(root):
    c = FakeClient()
    nosal = GOOD_DESC.replace("<p>The base salary range for this role is $95,000 - $115,000.</p>", "")
    setup_board(c, [gh_job(1, "Salesforce Administrator", desc=nosal)])
    run(root, c)
    assert jobs(root)[0]["status"] == "Needs Verification"
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    n = [x for x in notifs(root) if x["status"] == "pending"]
    assert jobs(root)[0]["status"] == "Qualified"
    assert len(n) == 1 and n[0]["kind"] == "newly_verified"


def test_repost_with_new_id_after_notified_is_suppressed(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)  # baseline (counts as notified)
    setup_board(c, [gh_job(5, "Salesforce Administrator", req="R-200")])
    del c.routes["https://boards-api.greenhouse.io/v1/boards/acme/jobs/1?pay_transparency=true"]
    run(root, c)
    js = jobs(root)
    new = [j for j in js if j["ats_job_id"] == "5"][0]
    assert new["repost_of"] is not None and "Possible repost" in new["repost_note"]
    assert not [x for x in notifs(root) if x["status"] == "pending"]
    old = [j for j in js if j["ats_job_id"] == "1"][0]
    assert old["closed_at"] is not None


def test_repost_of_unnotified_job_is_flagged_not_hidden(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Business Systems Analyst")])
    run(root, c)  # job 2 queued as new
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(8, "Salesforce Business Systems Analyst")])
    del c.routes["https://boards-api.greenhouse.io/v1/boards/acme/jobs/2?pay_transparency=true"]
    run(root, c)
    j8 = [j for j in jobs(root) if j["ats_job_id"] == "8"][0]
    assert j8["repost_of"] is not None
    n = notifs(root)
    # job 2's undelivered alert is cancelled (closed); job 8 alert carries the repost note
    assert [x for x in n if x["job_id"] == j8["id"]][0]["status"] == "pending"
    assert "Possible repost" in json.loads([x for x in n if x["job_id"] == j8["id"]][0]["payload"])["repost_note"]


# ---------------------------------------------------------------- delivery retries
def test_notification_retry_without_duplicates(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Business Systems Analyst")])
    run(root, c)
    out = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    assert len(out["notification_ids"]) == 1 and out["draft"]["subject"].startswith("Job search: 1 new")
    nid = out["notification_ids"][0]
    out_again = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    assert out_again["notification_ids"] == [nid]   # RESULTS.md not written yet: still waiting to be shown
    assert pipeline.record_shown(root / "data/jobs.sqlite", [nid]) == 1
    out2 = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    assert out2["notification_ids"] == [] and out2["draft"] is None   # recorded as shown once; never repeated
    st = Store(root / "data/jobs.sqlite")
    import pytest
    with pytest.raises(ValueError):
        st.mark_notification(nid, "failed")
    run(root, c)
    assert len(notifs(root)) == 2  # still one baseline + one shown


def test_presend_reverification_holds_closed_job(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Business Systems Analyst")])
    run(root, c)
    c.set("https://job-boards.greenhouse.io/acme/jobs/2", job_page("Salesforce Business Systems Analyst", "Acme Nonprofit", apply=False, closed=True))
    out = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    assert out["notification_ids"] == [] and out["held"]


def test_dry_run_does_not_persist(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    pipeline.run(root, root / "data/jobs.sqlite", dry_run=True, sources=["ats_watchlist"], use_renderer=False, client=c, fixtures=True)
    assert not (root / "data/jobs.sqlite").exists()
    assert (root / "reports/dry-run/latest.md").exists()


def test_report_sections(root):
    c = FakeClient()
    bad = GOOD_DESC.replace("$95,000 - $115,000", "$90,000 - $100,000")
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Senior Salesforce Administrator", desc=bad)])
    info = run(root, c)
    md = (root / "reports/latest.md").read_text()
    for h in ("## Jobs that match all your rules", "## Jobs that need checking", "## Near Misses: Jobs that did not match one of your rules", "## Where this search looked", "TEST DATA"):
        assert h in md
    assert "Salary: $90,000-$100,000 (too low)" in md and "not above $100,000" not in md


def test_all_blocked_run_is_not_baseline(root):
    c = FakeClient()  # every URL 404 / nothing returned
    (root / "data/boards.json").write_text("{}")
    info = run(root, c, sources=("ats_watchlist", "web_search_leads"))
    assert not info["is_baseline"]
    assert not Store(root / "data/jobs.sqlite").baseline_done()


def test_closed_lead_marked_closed_not_rejected(root):
    c = FakeClient()
    (root / "data/leads.json").write_text(json.dumps([{"url": "https://job-boards.greenhouse.io/acme/jobs/404", "title": "Salesforce Administrator", "employer": "Acme Nonprofit"}]))
    c.set("https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true", {"jobs": []})
    run(root, c, sources=("web_search_leads", "ats_watchlist"))
    j = jobs(root)[0]
    assert j["status"] == "Closed" and j["closed_at"]


def test_job_board_lead_without_text_is_not_rejected(root):
    c = FakeClient()
    (root / "data/leads.json").write_text(json.dumps([{"url": "https://www.linkedin.com/jobs/view/123", "title": "Salesforce Administrator", "employer": "Acme Nonprofit"}]))
    run(root, c, sources=("web_search_leads",))
    j = jobs(root)[0]
    assert j["status"] == "Needs Verification"
    assert "linkedin.com/jobs/view/123" not in " ".join(c.calls)  # job board never fetched


def test_dedupe_ignores_location_label_differences(root):
    c = FakeClient()
    job = gh_job(1, "Salesforce Administrator")
    setup_board(c, [job])
    c.set("https://remoteok.com/api", [{"legal": "notice"}, {
        "id": 9, "url": "https://remoteok.com/remote-jobs/9", "position": "Salesforce Administrator",
        "company": "Acme Nonprofit", "location": "United States", "description": GOOD_DESC}])
    run(root, c, sources=("ats_watchlist", "remoteok"))
    assert len(jobs(root)) == 1


def test_one_criterion_near_miss_shared_once(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)  # baseline
    bad_salary = GOOD_DESC.replace("$95,000 - $115,000", "$90,000 - $100,000")
    two_fail = bad_salary.replace("anywhere in the United States", "in Canada").replace("Remote - US", "Remote - Canada")
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Senior Salesforce Administrator", desc=bad_salary),
                    gh_job(3, "Salesforce Business Systems Analyst", desc=two_fail)])
    c.set("https://boards-api.greenhouse.io/v1/boards/acme/jobs/3?pay_transparency=true",
          dict(gh_job(3, "Salesforce Business Systems Analyst", desc=two_fail), location={"name": "Remote - Canada"}))
    run(root, c)
    out = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    body = out["draft"]["body"]
    assert "NEAR MISSES" in body and "Senior Salesforce Administrator — Acme Nonprofit" in body
    assert "  • Salary:" in body and "Salesforce Business Systems Analyst" not in body  # two failures: not a near miss
    st = Store(root / "data/jobs.sqlite")
    for nid in out["notification_ids"]:
        st.mark_notification(nid, "delivered", channel="chat", ref="t")
    run(root, c)
    out2 = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    assert out2["draft"] is None  # not repeated


def test_near_miss_does_not_block_later_qualified_alert(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    bad = GOOD_DESC.replace("$95,000 - $115,000", "$90,000 - $100,000")
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Senior Salesforce Administrator", desc=bad)])
    run(root, c)
    out = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    st = Store(root / "data/jobs.sqlite")
    for nid in out["notification_ids"]:
        st.mark_notification(nid, "delivered", channel="chat", ref="t")
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Senior Salesforce Administrator")])
    run(root, c)
    out2 = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    assert out2["draft"] and "NEWLY VERIFIED" in out2["draft"]["body"]


def test_employer_lookup_replaces_blocked_third_party_job(root):
    c = FakeClient()
    (root / "data/boards.json").write_text("{}")
    (root / "data/leads.json").write_text(json.dumps([{"url": "https://www.linkedin.com/jobs/view/1", "title": "Salesforce Administrator",
                                                        "employer": "Acme Nonprofit"}]))
    run(root, c, sources=("web_search_leads",))
    old = jobs(root)[0]
    assert old["status"] == "Needs Verification"
    job = gh_job(7, "Salesforce Administrator")
    setup_board(c, [job], employer="Acme.org")  # employer's board uses a different company name
    (root / "data/leads.json").write_text(json.dumps([{"url": job["absolute_url"], "title": "Salesforce Administrator",
                                                        "employer": "",
                                                        "found_via": f"employer lookup for job {old['id']}"}]))
    run(root, c, sources=("web_search_leads",))
    js = {j["id"]: j for j in jobs(root)}
    assert js[old["id"]]["closed_at"] and "replaced by the employer's own posting" in js[old["id"]]["reasons"]
    assert any(j["ats_job_id"] == "7" and j["status"] == "Qualified" for j in js.values())
    # the third-party copy shows up again later: the replaced job must stay closed
    (root / "data/leads.json").write_text(json.dumps([{"url": "https://www.linkedin.com/jobs/view/1", "title": "Salesforce Administrator",
                                                        "employer": "Acme Nonprofit"}]))
    run(root, c, sources=("web_search_leads",))
    assert {j["id"]: j for j in jobs(root)}[old["id"]]["closed_at"]


def test_web_search_finds_job_and_remembers_company(root, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    (root / "data/boards.json").write_text("{}")
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    c.set("https://api.tavily.com/search", {"results": [
        {"url": "https://job-boards.greenhouse.io/acme/jobs/1", "title": "Job Application for Salesforce Administrator at Acme Nonprofit",
         "content": "Remote within the United States. Salesforce administration."},
        {"url": "https://www.linkedin.com/jobs/view/1", "title": "Salesforce Administrator", "content": "x"}]})
    info = run(root, c, sources=("websearch", "ats_watchlist"))
    js = jobs(root)
    assert len(js) == 1 and js[0]["status"] == "Qualified", [(j["title"], j["status"], j["reasons"]) for j in js]
    assert js[0]["employer"] == "Acme Nonprofit"
    saved = json.loads((root / "data/boards.json").read_text())
    assert [b["board"] for b in saved.get("greenhouse", [])] == ["acme"]
    ws = next(s for s in info["sources"] if s["name"] == "websearch")
    assert ws["state"] == "ok" and "searches" in ws["detail"]
    first = ws["searches"][0]
    assert (first["kept"], first["matches"], first["others"]) == (1, 1, 0), first
    assert all("urls" not in x for x in ws["searches"])
    assert {x["max_results"] for x in ws["searches"]} == {20}   # careers pages and the wider web: Tavily's maximum


def test_web_search_off_without_key(root, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    info = run(root, FakeClient(), sources=("websearch",))
    assert next(s for s in info["sources"] if s["name"] == "websearch")["state"] == "needs_credentials"


def test_web_search_result_titles():
    from jobsearch.adapters.websearch import _clean_title
    assert _clean_title("Job Application for Data Analyst at Acme", "https://job-boards.greenhouse.io/acme/jobs/1") == ("Data Analyst", "Acme")
    assert _clean_title("Acme - Data Analyst", "https://jobs.lever.co/acme/0b1c2d3e-0000-0000-0000-000000000000") == ("Data Analyst", "Acme")
    assert _clean_title("Data Analyst @ Acme", "https://jobs.ashbyhq.com/acme/x") == ("Data Analyst", "Acme")


def test_web_search_rejected_key_reported_as_error(root, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-wrong")
    c = FakeClient()
    c.set("https://api.tavily.com/search", {"detail": {"error": "Unauthorized"}}, status=401)
    info = run(root, c, sources=("websearch",))
    ws = next(s for s in info["sources"] if s["name"] == "websearch")
    assert ws["state"] == "error" and "key was not accepted" in ws["detail"]


def test_himalayas_feed_listing_counts_when_site_blocks_checks():
    import time
    from jobsearch.verify import feed_listing
    from jobsearch.models import Verification
    blocked = Verification("blocked", final_url="https://himalayas.app/companies/x/jobs/y", detail="HTTP 403")
    p = RawPosting("himalayas", "https://himalayas.app/companies/x/jobs/y", "X", "Data Analyst", "",
                   apply_url="https://himalayas.app/companies/x/jobs/y", extra={"expiry": str(int(time.time()) + 86400)})
    v = feed_listing(p, blocked, "now")
    assert v.status == "verified" and v.apply_route == "third_party" and "link itself was not opened" in v.detail
    p.extra["expiry"] = str(int(time.time()) - 60)
    assert feed_listing(p, blocked, "now") is None            # closing date passed
    p.extra["expiry"] = None
    assert feed_listing(p, blocked, "now") is None            # no closing date
    other = RawPosting("remoteok", "u", "X", "Data Analyst", "", extra={"expiry": str(int(time.time()) + 86400)})
    assert feed_listing(other, blocked, "now") is None        # only Himalayas


def test_new_job_sites_parse():
    from jobsearch.adapters.aggregators import TheMuseAdapter, JobicyAdapter, WeWorkRemotelyAdapter
    from jobsearch.adapters.base import SourceStatus
    c = FakeClient()
    c.set("https://www.themuse.com/api/public/jobs?page=1&location=Flexible+%2F+Remote",
          {"page": 1, "page_count": 1, "results": [{"id": 1, "name": "Data Analyst", "contents": "<p>Remote</p>",
           "locations": [{"name": "Flexible / Remote"}], "company": {"name": "Muse Co"},
           "refs": {"landing_page": "https://www.themuse.com/jobs/museco/data-analyst"}}]})
    c.set("https://jobicy.com/api/jobs?count=100&geo=usa",
          {"jobs": [{"jobTitle": "Data Analyst", "companyName": "Jobicy Co", "url": "https://jobicy.com/jobs/1",
                     "jobDescription": "<p>x</p>", "jobGeo": "USA", "jobType": ["Full-Time"],
                     "salaryMin": 95000, "salaryMax": 115000, "salaryCurrency": "USD", "salaryPeriod": "yearly"}]})
    c.set("https://weworkremotely.com/remote-jobs.rss",
          "<rss><channel><item><title>WWR Co: Data Analyst</title><region>USA Only</region>"
          "<link>https://weworkremotely.com/remote-jobs/wwr-data-analyst</link><description>&lt;p&gt;x&lt;/p&gt;</description>"
          "</item></channel></rss>")
    ctx = {"queries": []}
    got = {}
    for A in (TheMuseAdapter, JobicyAdapter, WeWorkRemotelyAdapter):
        got[A.name] = A(c, ctx).search(SourceStatus(A.name))
    assert got["themuse"][0].employer == "Muse Co" and got["themuse"][0].workplace_type == "remote"
    assert got["jobicy"][0].structured_salaries[0]["min"] == 95000
    assert (got["weworkremotely"][0].employer, got["weworkremotely"][0].title) == ("WWR Co", "Data Analyst")


def test_hackernews_who_is_hiring_parse():
    from jobsearch.adapters.aggregators import HackerNewsHiringAdapter
    from jobsearch.adapters.base import SourceStatus
    from jobsearch.titles import TitleMatcher
    c = FakeClient()
    c.set("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=10",
          {"hits": [{"objectID": "9", "title": "Ask HN: Who wants to be hired? (November 2026)"},
                    {"objectID": "8", "title": "Ask HN: Who is hiring? (November 2026)"}]})
    c.set("https://hn.algolia.com/api/v1/items/8", {"children": [
        {"id": 1, "text": 'Acme | Data Analyst | REMOTE (US) | Full-time<p>Apply: <a href="https://acme.example/jobs/1">here</a>'},
        {"id": 2, "text": "Just a comment"}]})
    m = TitleMatcher({"titles": [{"track": "A", "family": "G", "include": [r"\bdata analyst\b"]}]})
    got = HackerNewsHiringAdapter(c, {"queries": [], "title_matcher": m}).search(SourceStatus("hackernews"))
    assert len(got) == 1 and (got[0].employer, got[0].title) == ("Acme", "Data Analyst")
    assert got[0].apply_url == "https://acme.example/jobs/1" and got[0].workplace_type == "remote"


def test_found_company_dropped_after_more_than_5_searches_without_match(root):
    (root / "data/boards.json").write_text(json.dumps({"greenhouse": [
        {"board": "acme", "employer": "Acme Nonprofit", "searches_without_match": 5},
        {"board": "quiet", "employer": "Quiet Co", "searches_without_match": 4}]}))
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    setup_board(c, [gh_job(2, "Office Manager", desc="<p>Run the front office. On site.</p>", board="quiet")], board="quiet", employer="Quiet Co")
    info = run(root, c)
    saved = {b["board"]: b["searches_without_match"] for b in json.loads((root / "data/boards.json").read_text())["greenhouse"]}
    assert saved == {"acme": 0, "quiet": 5}          # match resets; no match counts up
    run(root, c)
    saved = [b["board"] for b in json.loads((root / "data/boards.json").read_text())["greenhouse"]]
    assert saved == ["acme"]                           # 6th search in a row without a match: dropped


def test_report_lists_sites_and_web_search_criteria(root, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    c.set("https://api.tavily.com/search", {"results": [
        {"url": "https://job-boards.greenhouse.io/acme/jobs/1", "title": "Job Application for Salesforce Administrator at Acme Nonprofit",
         "content": "Remote within the United States."}]})
    info = run(root, c, sources=("websearch", "ats_watchlist", "remoteok"))
    md = open(info["report"]).read()
    for text in ("## Where this search looked", "| Web search (Tavily) |", "| Company careers pages |", "| Remote OK |",
                 "### Web search (Tavily) criteria", '"Salesforce Administrator" remote', "company careers pages",
                 "the wider web", "last 30 days", "### Company careers pages read (1)", "\nAcme Nonprofit.\n"):
        assert text in md, text


def test_problems_are_plain_sentences():
    from jobsearch.plain_errors import plain_error
    msg = plain_error("web_search_leads: https://www.careerbuilder.com/job-details/x: AccessBlocked: HTTP 403 at https://www.careerbuilder.com/job-details/x")
    assert "careerbuilder.com refused automated access (error 403)" in msg and "AccessBlocked" not in msg
    assert msg.endswith("Page: https://www.careerbuilder.com/job-details/x")
    assert plain_error("remoteok: query 'Data Analyst': HTTP 404") == 'Remote OK, while searching for "Data Analyst": the page was not found (error 404).'


def test_needs_checking_list_is_one_short_row_per_job(root):
    c = FakeClient()
    no_salary = GOOD_DESC.replace("<p>The base salary range for this role is $95,000 - $115,000.</p>", "")
    setup_board(c, [gh_job(1, "Salesforce Administrator", desc=no_salary)])
    info = run(root, c)
    md = open(info["report"]).read()
    heading = "## Jobs that need checking" if "## Jobs that need checking" in md else "## Needs Verification"
    sec = md[md.index(heading):]
    sec = sec[:sec.find("\n## ", 3)]
    rows = [l for l in sec.splitlines() if l.startswith("| Salesforce Administrator")]
    assert len(rows) == 1 and "no salary listed" in rows[0] and "| [Open](" in rows[0]
    assert "From the posting" not in sec and "Fit with your experience" not in sec


def test_matching_jobs_are_one_short_row_per_job(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    info = run(root, c)
    md = open(info["report"]).read()
    heading = "## Jobs that match all your rules" if "## Jobs that match all your rules" in md else "## Qualified matches"
    sec = md[md.index(heading):]
    sec = sec[:sec.find("\n## ", 3)]
    rows = [l for l in sec.splitlines() if l.startswith("| Salesforce Administrator")]
    assert len(rows) == 1 and "$95,000-$115,000" in rows[0] and "| [Open](" in rows[0]
    assert "From the posting" not in sec and "Result:" not in sec


def test_did_not_match_list_is_a_table(root):
    c = FakeClient()
    bad = GOOD_DESC.replace("$95,000 - $115,000", "$60,000 - $70,000")
    setup_board(c, [gh_job(1, "Salesforce Administrator", desc=bad)])
    info = run(root, c)
    md = open(info["report"]).read()
    sec = md[md.index("## Near Misses: Jobs that did not match one of your rules"):]
    sec = sec[:sec.find("\n## ", 3)]
    assert "| Job | Company | Why it did not match | Link | First found |" in sec
    assert any(l.startswith("| Salesforce Administrator") and "$60,000" in l for l in sec.splitlines())


def test_skills_matcher_rules():
    from jobsearch.skills_match import SkillsMatcher, SKILLS_FAMILY
    skills = [{"name": "NPSP", "keywords": ["npsp"]}, {"name": "Reports", "keywords": ["dashboard", "report"]},
              {"name": "Data quality", "keywords": ["data quality", "dedup"]}, {"name": "Training", "keywords": ["train"]}]
    text = "We run Salesforce with NPSP. Build dashboards, keep data quality high, train staff."
    m = SkillsMatcher({"on": "yes", "required_keywords": ["Salesforce", "NPSP"], "minimum_skills_matched": 3}, skills)
    hit = m.match("Development Operations Coordinator", text)
    assert hit and hit["family"] == SKILLS_FAMILY and len(hit["skills"]) >= 3
    assert m.match("Development Operations Coordinator", text.replace("NPSP", "")) is None      # "all": both keywords needed
    any_rule = SkillsMatcher({"on": "yes", "required_keywords": ["Salesforce", "NPSP"], "required_keywords_rule": "any",
                              "minimum_skills_matched": 2}, skills)
    assert any_rule.match("Coordinator", "Salesforce reports and dashboards; we train users") is not None
    assert SkillsMatcher({"on": "no", "required_keywords": ["Salesforce"]}, skills).match("X", text) is None   # off
    assert m.match("Coordinator", "Salesforce NPSP only") is None                                     # too few skills


def test_skills_match_is_kept_marked_and_listed_separately(root):
    import tomllib
    skills_text = "<p>We use Salesforce with NPSP. Build reports and dashboards, keep data quality high, run imports, and train staff.</p>"
    desc = GOOD_DESC.replace("<p>About the role</p>", "<p>About the role</p>" + skills_text)
    c = FakeClient()
    setup_board(c, [gh_job(1, "Development Operations Coordinator", desc=desc),
                    gh_job(2, "Account Executive", desc=desc)])
    _enable_skills_matching(root)
    info = run(root, c)
    js = {j["title"]: j for j in jobs(root)}
    assert "Account Executive" not in js or js["Account Executive"]["status"] != "Qualified"
    j = js["Development Operations Coordinator"]
    assert j["family"] == "Skills match (other titles)", j["family"]
    md = open(info["report"]).read()
    assert "Development Operations Coordinator" in md and "(skills match)" in md
    row = next(l for l in md.splitlines() if l.startswith("| Company careers pages |"))
    assert "| Matched your skills |" in md and row.rstrip().endswith("| 1 |")   # one skills match from this source
    # the skills list shows which of your skills the listing mentions
    assert "| Job | Company | Skills matched | Salary |" in md
    sk = next(l for l in md.splitlines() if l.startswith("| Development Operations Coordinator"))
    got = json.loads(j["fit"])["skills_matched"]
    assert len(got) >= 3 and "| " + ", ".join(got) + " |" in sk, sk


def _enable_skills_matching(root):
    pass   # on in config/search_profile.toml (Salesforce + NPSP, 3 skills from config/experience_profile.toml)


def test_exclude_words_check_the_title_only():
    from jobsearch.titles import TitleMatcher
    m = TitleMatcher({"titles": [{"track": "A", "family": "A1 Salesforce Administrator", "include": [r"salesforce\s+admin"]}],
                      "title_rules": {"exclude": [], "exclude_words": ["Major Gifts", "Partnerships"]}})
    body = "Salesforce admin role supporting the Major Gifts and Partnerships teams."
    assert m.match("Salesforce Administrator", body)                          # posting text is ignored
    assert m.match("Salesforce Administrator, Major Gifts", body) is None      # title phrase: skipped
    assert m.match("Salesforce Admin - Partnerships", body) is None


def test_jobicy_reads_every_page():
    from jobsearch.adapters.aggregators import JobicyAdapter
    from jobsearch.adapters.base import SourceStatus
    c = FakeClient()
    job = lambda i: {"id": i, "jobTitle": f"Analyst {i}", "companyName": "Co", "url": f"https://jobicy.com/jobs/{i}", "jobDescription": "x"}
    c.set("https://jobicy.com/api/jobs?count=100&geo=usa", {"jobs": [job(1), job(2)], "hasMore": True, "nextCursor": "abc"})
    c.set("https://jobicy.com/api/jobs?count=100&geo=usa&cursor=abc", {"jobs": [job(3)], "hasMore": False})
    got = JobicyAdapter(c, {"queries": []}).search(SourceStatus("jobicy"))
    assert [p.title for p in got] == ["Analyst 1", "Analyst 2", "Analyst 3"]


def test_where_section_shows_limits_time_and_web_search_split():
    from jobsearch.sources_summary import section
    sources = [
        {"name": "himalayas", "state": "ok", "fetched": 900, "matched": 4, "skills_matched": 1,
         "limit": "up to 100 jobs for each search word, plus its 200 newest jobs"},
        {"name": "themuse", "state": "ok", "fetched": 1000, "matched": 0, "skills_matched": 0},   # older search: no limit saved
        {"name": "websearch", "state": "ok", "fetched": 3, "matched": 1, "skills_matched": 0, "searches": [
            {"words": '"Data Analyst" remote', "where": "company careers pages", "period": "last 30 days",
             "max_results": 20, "results": 12, "kept": 5, "matches": 2, "others": 3},
            {"words": '"Data Analyst" job opening apply remote', "where": "the wider web", "period": "last 7 days",
             "max_results": 10, "results": 10, "kept": 4}]},   # older search: matches not recorded
    ]
    md = "\n".join(section(sources, "2026-11-06T10:00:00+00:00", "2026-11-06T10:12:40+00:00"))
    assert "| Himalayas | remote jobs: up to 100 jobs for each search word, plus its 200 newest jobs |" in md
    assert "| The Muse | its newest remote jobs, all fields (how many it read was not recorded for this search) |" in md
    assert "this search took about 13 minutes" in md and "GitHub stops a search after 60 minutes" in md
    assert "| 1 | \"Data Analyst\" remote | company careers pages | last 30 days | 12 | 2 | 3 |" in md
    assert "| last 7 days | 10 | not recorded | not recorded |" in md and "did not record Matches or Other postings" in md
    assert "Up to |" not in md and "Kept as jobs to check" not in md and "Results asked for" not in md
    assert "| Pages dated within | Links returned | Matches | Other postings (not a full match) |" in md and "up to 20 (the most Tavily allows)" in md
    assert "this search took" not in "\n".join(section(sources))   # no times known: no time shown


def test_search_size_setting_changes_pages_read():
    from jobsearch.adapters.aggregators import search_size, _pages
    import tomllib, pathlib
    prof = tomllib.load(open(pathlib.Path(__file__).resolve().parents[1] / "config/search_profile.toml", "rb"))
    assert search_size({"search_size": prof["search_size"]}) == {"newest_jobs_per_site": 1000, "jobs_per_search_word": 200, "jobicy_max_jobs": 5000}
    assert search_size({"search_size": {"newest_jobs_per_site": 1}})["newest_jobs_per_site"] == 20
    assert _pages(200, 20) == 10


def test_results_are_never_posted_as_issues(root):
    """Results go only to the results page. No workflow or script posts them as GitHub issues."""
    import pathlib
    repo = pathlib.Path(__file__).resolve().parents[1]
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    bad_salary = GOOD_DESC.replace("$95,000 - $115,000", "$90,000 - $100,000")
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Senior Salesforce Administrator", desc=bad_salary),
                    gh_job(3, "Salesforce Business Systems Analyst")])
    run(root, c)
    out = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    assert out["match_ids"] and out["near_miss_ids"] and "issue_draft" not in out
    pipeline.record_shown(root / "data/jobs.sqlite", out["notification_ids"])
    st = Store(root / "data/jobs.sqlite")
    shown = st.db.execute("SELECT DISTINCT channel FROM notifications WHERE status='delivered'").fetchall()
    assert {r["channel"] for r in shown} == {"results_page"}
    assert not (repo / "scripts/publish_github_issue.py").exists()
    for wf in (repo / ".github/workflows").glob("*.yml"):
        text = wf.read_text()
        if "jobsearch run" in text:   # workflows that search for jobs
            assert "issues: write" not in text and "publish_github_issue" not in text, wf.name
    for f in list((repo / "jobsearch").rglob("*.py")) + list((repo / "scripts").glob("*.py")):
        if f.name != "apply_questionnaire.py":   # the questionnaire only replies on its own settings issue
            assert "/issues" not in f.read_text(), f


def test_near_misses_section_lists_only_jobs_that_failed_exactly_one_rule():
    import json as _json
    from jobsearch.report import _one_rule_failed
    row = lambda *outs: {"rules": _json.dumps([{"rule": f"r{i}", "outcome": o} for i, o in enumerate(outs)])}
    assert _one_rule_failed(row("fail", "pass", "pass"))
    assert not _one_rule_failed(row("fail", "fail", "pass"))      # two rules failed
    assert _one_rule_failed(row("fail", "unclear", "pass"))       # another rule could not be checked: still listed
    assert not _one_rule_failed(row("pass", "pass"))


def test_near_miss_row_names_rules_that_could_not_be_checked():
    import json as _json
    from jobsearch.report import _reject_table
    r = {"title": "Data Analyst", "employer": "Acme", "first_seen": "2026-11-06", "canonical_url": "https://x.test/1",
         "source_urls": "[]", "family": "", "reasons": _json.dumps(["Location: Allowed-state list omits New Mexico"]),
         "rules": _json.dumps([{"rule": "location", "outcome": "fail"}, {"rule": "salary", "outcome": "unclear"},
                               {"rule": "certifications", "outcome": "unclear"}])}
    row = next(l for l in _reject_table([r]) if l.startswith("| Data Analyst") or "Acme" in l)
    assert "Location: Allowed-state list omits New Mexico (other rules could not be checked: Salary, Certifications)" in row



def test_location_reason_does_not_list_allowed_states():
    from jobsearch.report import drop_state_list, _plain_reason
    old = "Location: Allowed-state list omits New Mexico (alabama, florida, georgia) (per third-party listing; employer posting not confirmed)"
    assert drop_state_list(old) == "Location: Allowed-state list omits New Mexico (per third-party listing; employer posting not confirmed)"
    assert "alabama" not in _plain_reason(old)
    assert drop_state_list("Salary: range $60,000-$70,000 (job site's copy)") == "Salary: range $60,000-$70,000 (job site's copy)"


def test_near_miss_salary_reason_is_short():
    from jobsearch.report import _plain_reason
    long = ("Salary: range $60,000-$70,000: starts at $60,000, below $90,000; ends at $70,000, not above $100,000 "
            "(per third-party listing; employer posting not confirmed)")
    assert _plain_reason(long, short_pay=True) == "Salary: $60,000-$70,000 (too low) (job site's copy)"
    assert _plain_reason("salary: single salary $85,000 < $100,000", short_pay=True) == "Salary: $85,000 (too low)"
    assert _plain_reason("Salary: salary $85,000 is below your minimum of $100,000", short_pay=True) == "Salary: $85,000 (too low)"
    assert _plain_reason("Salary: lowest pay $80,000 is below $90,000", short_pay=True) == "Salary: lowest pay $80,000 (too low)"
    assert _plain_reason("Salary: Hourly/contract compensation only", short_pay=True) == "Salary: Hourly/contract compensation only"


def test_results_page_near_miss_reason_is_short():
    from jobsearch.report import near_miss_reason
    x = ("salary: range $60,000-$70,000: starts at $60,000, below $90,000; ends at $70,000, not above $100,000 "
         "(per third-party listing; employer posting not confirmed)")
    assert near_miss_reason(x) == "Salary: $60,000-$70,000 (too low) (job site's copy)"
    assert near_miss_reason("Location: Allowed-state list omits New Mexico (alabama, utah)") == "Location: Allowed-state list omits New Mexico"


def test_company_list_explains_how_companies_are_added_and_dropped():
    from jobsearch.sources_summary import section
    md = "\n".join(section([{"name": "ats_watchlist", "state": "ok", "fetched": 5, "matched": 1, "companies": ["Acme"]}]))
    assert "### Company careers pages read (1)\n\nHow a company gets on this list: it is added when" in md
    assert "a job matching your job titles or skills is found" in md and "\nAcme.\n" in md
    assert md.index("How a company gets on this list") < md.index("\nAcme.")
    assert "dropped after more than 5 searches in a row with no matching job" in md


def _rebuild_report(root, tmp_name="rebuilt"):
    from jobsearch import report as reportmod
    st = Store(root / "data/jobs.sqlite")
    r = st.db.execute("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    info = {"run_id": r["id"], "started_at": r["started_at"], "finished_at": r["finished_at"],
            "sources": json.loads(r["sources"] or "[]"), "errors": [], "counts": {}, "fixtures": True}
    return open(reportmod.build(st, info, root / tmp_name)).read()


def test_report_lists_only_jobs_found_in_this_search_and_explains_totals(root):
    c = FakeClient()
    bad_salary = GOOD_DESC.replace("$95,000 - $115,000", "$90,000 - $100,000")
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Senior Salesforce Administrator", desc=bad_salary)])
    run(root, c)
    st = Store(root / "data/jobs.sqlite")
    st.db.execute("UPDATE jobs SET last_run_id = last_run_id - 1 WHERE title = 'Senior Salesforce Administrator'")
    st.db.commit()
    md = _rebuild_report(root)
    assert "Senior Salesforce Administrator" not in md          # not found in this search: not carried over
    assert "Totals for this search:" in md
    assert "did not match 0 (0 near misses listed; 0 not remote, not listed; 0 failed 2 or more rules)" in md


def test_results_page_near_misses_use_the_report_rule(root):
    c = FakeClient()
    bad_salary = GOOD_DESC.replace("$95,000 - $115,000", "$90,000 - $100,000")
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Senior Salesforce Administrator", desc=bad_salary)])
    run(root, c)
    st = Store(root / "data/jobs.sqlite")
    row = st.db.execute("SELECT id, rules FROM jobs WHERE title = 'Senior Salesforce Administrator'").fetchone()
    rules = json.loads(row["rules"])
    for x in rules:
        if x["rule"] == "location":
            x["outcome"] = "unclear"          # one rule failed, another could not be checked: still a near miss
    st.db.execute("UPDATE jobs SET rules = ? WHERE id = ?", (json.dumps(rules), row["id"]))
    st.db.commit()
    from jobsearch.report import near_misses
    near = near_misses(st.db)
    assert [r["title"] for r in near] == ["Senior Salesforce Administrator"]
    md = _rebuild_report(root)
    assert "(other rules could not be checked: Location)" in md


def test_left_out_sites_are_grouped_and_labeled_truthfully():
    from jobsearch.adapters.websearch import EXCLUDE_GROUPS, EXCLUDE_DOMAINS
    from jobsearch.adapters.base import NO_FETCH_HOSTS, _host_in
    from jobsearch.sources_summary import HOST_LABELS, section
    groups = dict(EXCLUDE_GROUPS)
    never_open = next(g for label, g in EXCLUDE_GROUPS if label.startswith("Sites this tool never opens"))
    assert all(_host_in("https://" + d + "/x", NO_FETCH_HOSTS) for d in never_open)
    read_directly = groups["Job sites this tool already reads directly"]
    assert set(read_directly) == set(HOST_LABELS)              # exactly the job sites with their own reader
    assert len(EXCLUDE_DOMAINS) == len(set(EXCLUDE_DOMAINS))    # no site in two groups
    md = "\n".join(section([{"name": "websearch", "state": "ok", "fetched": 0, "searches": []}]))
    assert "1. **Sites this tool never opens" in md and "2. **Job sites this tool already reads directly:** himalayas.app" in md
    assert "4. **Social media:** facebook.com" in md


def test_employers_to_skip_are_never_shown(root):
    from jobsearch.employers import EmployerBlock
    b = EmployerBlock(["Acme"])
    assert b.blocked("Acme Nonprofit") and b.blocked("ACME") and b.blocked(None, "acme")
    assert not b.blocked("Acmeworks") and not b.blocked("Beta Org", "betaorg")
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])        # employer: Acme Nonprofit
    run(root, c)
    assert [j["closed_at"] for j in jobs(root)] == [None]
    _skip_employer(root, "Acme Nonprofit")
    info = run(root, c)
    js = jobs(root)
    assert js and all(j["closed_at"] for j in js)                    # the saved job is no longer shown
    md = open(info["report"]).read()
    assert "Employers you skip: Acme Nonprofit" in md
    assert not any(l.startswith("| Salesforce Administrator") for l in md.splitlines())   # no job row


def _skip_employer(root, name):
    p = root / "config/search_profile.toml"
    text = p.read_text()
    head, sep, rest = text.partition("[employer_rules]")
    if sep:
        rest = rest.replace("\nexclude = []", f'\nexclude = ["{name}"]', 1)
        p.write_text(head + sep + rest)
    else:
        p.write_text(text + f'\n[employer_rules]\nexclude = ["{name}"]\n')


def test_report_starts_with_your_settings_and_change_link(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    info = run(root, c)
    md = open(info["report"]).read()
    assert "[click here to change these settings](../config/search_profile.toml)" in md
    assert md.index("## Your settings for this search") < md.index("## Jobs that match all your rules")
    for label in ("| Job titles |", "| Lowest single salary | $100,000 |", "| Employers to skip | none |",
                  "| How many jobs to look through |"):
        assert label in md, label


def test_results_page_starts_with_your_settings(root, monkeypatch):
    import importlib.util, pathlib
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    spec = importlib.util.spec_from_file_location("wrp", pathlib.Path(__file__).parents[1] / "scripts/write_results_page.py")
    wrp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wrp)
    monkeypatch.setattr(wrp, "ROOT", root)
    text = wrp.build()
    assert "[click here to change these settings](config/search_profile.toml)" in text
    assert text.index("## Your settings for the last search") < text.index("## New in the last search")
    assert "| Lowest single salary | $100,000 |" in text


def test_html_codes_in_job_names_are_decoded():
    from jobsearch.pipeline import plain_name
    assert plain_name("Heidrick &amp; Struggles, Inc.") == "Heidrick & Struggles, Inc."
    assert plain_name("hims &amp;#038; hers") == "hims & hers"
    assert plain_name("Acme  Corp ") == "Acme Corp" and plain_name(None) is None


def test_a_bar_in_a_job_title_does_not_break_results_tables(root, monkeypatch):
    import importlib.util, pathlib
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator (CST | PST | EST Timezone)")])
    run(root, c)
    spec = importlib.util.spec_from_file_location("wrp", pathlib.Path(__file__).parents[1] / "scripts/write_results_page.py")
    wrp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wrp)
    monkeypatch.setattr(wrp, "ROOT", root)
    text = wrp.build()
    rows = [l for l in text.splitlines() if l.startswith("| Salesforce Administrator (CST")]
    assert rows and all("CST / PST / EST" in l for l in rows)
    for l in rows:   # same number of cells as the table header
        header = next(h for h in reversed(text[:text.index(l)].splitlines()) if h.startswith("| Job"))
        assert l.count(" | ") == header.count(" | "), (l, header)


def test_company_is_not_dropped_because_its_page_could_not_be_read():
    from jobsearch.pipeline import age_boards, MAX_SEARCHES_WITHOUT_MATCH
    boards = {"greenhouse": [{"board": "acme", "searches_without_match": 2}, {"board": "beta", "searches_without_match": 2}]}
    for _ in range(MAX_SEARCHES_WITHOUT_MATCH + 3):   # acme's page fails every time; beta is read and has no match
        dropped = age_boards(boards, found=set(), failed={("greenhouse", "acme")})
    assert [b["board"] for b in boards["greenhouse"]] == ["acme"] and boards["greenhouse"][0]["searches_without_match"] == 2


def test_failed_careers_page_read_is_recorded(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    c.set("https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true", {"error": "down"}, status=500)
    info = run(root, c, sources=("ats_watchlist",))
    ats = next(s for s in info["sources"] if s["name"] == "ats_watchlist")
    assert "greenhouse:acme" in ats["boards_failed"]


def test_jobs_from_a_site_that_failed_in_the_first_search_are_new_later(root):
    """A partial first search marks only the jobs it found as 'already listed'; jobs found later are new."""
    from jobsearch.report import new_in_run
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)                                                       # first search: job 1 only
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Business Systems Analyst")])
    run(root, c)                                                       # job 2 appears later
    st = Store(root / "data/jobs.sqlite")
    last = st.db.execute("SELECT MAX(id) FROM runs").fetchone()[0]
    rows = st.db.execute("SELECT j.title, n.kind FROM notifications n JOIN jobs j ON j.id=n.job_id WHERE n.run_id=?", (last,)).fetchall()
    assert [(r["title"], r["kind"]) for r in rows if r["kind"] != "near_miss"] == [("Salesforce Business Systems Analyst", "new")]


def test_unsafe_links_are_refused():
    import pytest
    from jobsearch.http import check_url, UnsafeURL, _RedirectRecorder
    public = lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))]
    internal = lambda host, port: [(2, 1, 6, "", ("10.0.0.5", 0))]
    for bad in ("file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)", "http://localhost/", "http://127.0.0.1/",
                "http://169.254.169.254/latest/meta-data/", "http://10.1.2.3/", "http://192.168.1.1/", "http://[::1]/",
                "http://[::ffff:127.0.0.1]/", "http://printer.local/", "https://example.com:8443/", "http://0.0.0.0/"):
        with pytest.raises(UnsafeURL):
            check_url(bad, resolve=public)
    with pytest.raises(UnsafeURL):
        check_url("https://jobs.example.com/1", resolve=internal)          # a public-looking name that points inside
    check_url("https://jobs.example.com/1", resolve=public)                 # normal web address: allowed
    rec = _RedirectRecorder(lambda u: check_url(u, resolve=public))
    with pytest.raises(UnsafeURL):
        rec.check("http://127.0.0.1/admin")                                 # redirects are checked too
    assert _RedirectRecorder.max_redirections == 5


def test_browser_refuses_unsafe_links():
    import shutil, subprocess, json as _json, pathlib, pytest
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    script = pathlib.Path(__file__).resolve().parents[1] / "jobsearch/render.mjs"
    out = subprocess.run(["node", str(script), "--self-test"], capture_output=True, text=True, timeout=60).stdout
    assert all(ok for _, ok in _json.loads(out.strip().splitlines()[-1]))


def test_new_jobs_stay_new_if_the_results_page_was_not_written(root):
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    first0 = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    pipeline.record_shown(root / "data/jobs.sqlite", first0["notification_ids"])
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Business Systems Analyst")])
    run(root, c)
    first = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    second = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)
    assert first["match_ids"] and second["match_ids"] == first["match_ids"]




def test_jobs_that_are_not_remote_are_never_near_misses(root):
    """A hybrid job that fails only the location rule is not a near miss; a remote job that cannot hire in
    New Mexico still is."""
    from jobsearch.report import near_misses
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)  # baseline
    hybrid = GOOD_DESC.replace("anywhere in the United States", "in New York").replace("Remote - US", "New York, NY (Hybrid)")
    no_nm = GOOD_DESC.replace("anywhere in the United States",
                              "in the United States. We are unable to hire employees who reside in New Mexico")
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Senior Salesforce Administrator", desc=hybrid),
                    gh_job(3, "Salesforce Business Systems Analyst", desc=no_nm)])
    c.set("https://boards-api.greenhouse.io/v1/boards/acme/jobs/2?pay_transparency=true",
          dict(gh_job(2, "Senior Salesforce Administrator", desc=hybrid), location={"name": "New York, NY (Hybrid)"}))
    run(root, c)
    st = Store(root / "data/jobs.sqlite")
    rejected = {r["title"]: json.loads(r["reasons"]) for r in st.jobs("status='Rejected'")}
    assert set(rejected) == {"Senior Salesforce Administrator", "Salesforce Business Systems Analyst"}, rejected
    assert [r["title"] for r in near_misses(st.db)] == ["Salesforce Business Systems Analyst"]
    body = pipeline.prepare_outbox(root, root / "data/jobs.sqlite", client=c, use_renderer=False)["draft"]["body"]
    assert "Salesforce Business Systems Analyst" in body and "Senior Salesforce Administrator" not in body


# Ported from the public repo's review (2026-12-01): shared search-engine fixes.

def test_a_job_page_with_odd_data_never_stops_the_search(root):
    """Review 2026-12-01: a job page giving its title as a list crashed the whole search and nothing was saved."""
    import urllib.parse
    c = FakeClient()
    link = "https://careers.example.org/jobs/9"
    feed = {"jobs": [{"guid": "https://himalayas.app/companies/ex/jobs/9", "companyName": "Example Org",
                      "title": "Salesforce Administrator", "description": GOOD_DESC, "applicationLink": link}]}
    for q in ("Salesforce Administrator", "Salesforce Business Systems Analyst"):
        c.set("https://himalayas.app/jobs/api/search?" + urllib.parse.urlencode({"q": q, "country": "US", "page": 1}), feed)
    c.set(link, '<html><script type="application/ld+json">{"@type":"JobPosting","title":["Salesforce Administrator"],'
                '"hiringOrganization":{"name":["Example Org"]},"datePosted":["2026-11-01"]}</script></html>')
    run(root, c, sources=("himalayas",))
    st = Store(root / "data/jobs.sqlite")
    assert st.db.execute("SELECT COUNT(*) FROM runs WHERE finished_at IS NOT NULL").fetchone()[0] == 1
    assert [r["title"] for r in st.jobs("1=1")] == ["Salesforce Administrator"]


def test_different_jobs_are_never_merged_or_hidden_as_reposts(root):
    """Review 2026-12-01: links differing only after "?" (Taleo "?job=111" / "?job=222") were one job, and a second
    open job with the same title was hidden as a "repost"."""
    from jobsearch.store import norm_url
    assert norm_url("https://acme.taleo.net/x/jobdetail.ftl?job=111") != norm_url("https://acme.taleo.net/x/jobdetail.ftl?job=222")
    assert norm_url("https://x.org/jobs/1?utm_source=api&gh_src=abc") == norm_url("https://X.org/jobs/1/")
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)   # first search
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Administrator", req="R-2")])
    run(root, c)
    st = Store(root / "data/jobs.sqlite")
    two = st.jobs("ats_job_id='2'")[0]
    assert two["repost_of"] is None
    kinds = [(n["kind"], n["status"]) for n in st.db.execute("SELECT * FROM notifications WHERE job_id=?", (two["id"],))]
    assert kinds == [("new", "pending")], kinds


def test_a_job_sites_closed_copy_never_closes_the_employers_open_job(root):
    """Review 2026-12-01: a job site's old "expired" page closed the employer's open job and cancelled its alert."""
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)                                     # baseline
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Business Systems Analyst")])
    tp = "https://remoteok.com/remote-jobs/77"
    c.set("https://remoteok.com/api", [{"legal": "x"}, {"id": 77, "url": tp, "apply_url": tp,
          "position": "Salesforce Business Systems Analyst", "company": "Acme Nonprofit", "location": "USA",
          "description": GOOD_DESC}])
    c.set(tp, job_page("Salesforce Business Systems Analyst", "Acme Nonprofit", closed=True))
    run(root, c, sources=("ats_watchlist", "remoteok"))
    j2 = [j for j in jobs(root) if j["ats_job_id"] == "2"][0]
    # next search: remoteok no longer lists it; employer job still open
    c.set("https://remoteok.com/api", [{"legal": "x"}])
    run(root, c, sources=("ats_watchlist", "remoteok"))
    j2 = [j for j in jobs(root) if j["ats_job_id"] == "2"][0]
    assert [n for n in notifs(root) if n["job_id"] == j2["id"] and n["status"] == "pending"]


def test_a_long_retry_after_is_not_waited_for_and_data_mentioning_captcha_is_not_blocked(monkeypatch):
    """Review 2026-12-01: "Retry-After: 86400" made a search sleep for days; a JSON job ad mentioning
    "CAPTCHA" or "access denied" was treated as a blocked site."""
    import io, urllib.error, urllib.request
    from email.message import Message
    from jobsearch.http import HttpClient
    slept = []
    c = HttpClient("test", min_interval=0, sleep=slept.append, check=lambda u: None, respect_robots=False)

    def busy(self, req, timeout=None):
        h = Message(); h["Retry-After"] = "86400"
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", h, io.BytesIO(b""))
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", busy)
    assert c.get("https://api.example.org/jobs").status == 429 and not slept

    class Resp(io.BytesIO):
        status = 200
        def __init__(self, body, ctype):
            super().__init__(body); h = Message(); h["Content-Type"] = ctype; self.headers = h
        def geturl(self): return "https://api.example.org/jobs"
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(urllib.request.OpenerDirector, "open",
                        lambda self, req, timeout=None: Resp(b'{"jobs": [{"description": "Fight fraud: CAPTCHA, access denied pages"}]}',
                                                             "application/json"))
    assert c.get("https://api.example.org/jobs").status == 200


def test_link_checks_stop_when_the_search_runs_out_of_time(root, monkeypatch):
    monkeypatch.setenv("JOBSEARCH_TIME_LIMIT_MINUTES", "0")
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator")])
    run(root, c)
    j = jobs(root)[0]
    assert "ran out of time" in json.loads(j["verification"])["detail"] and j["status"] != "Qualified"


def test_a_site_that_refuses_a_later_page_keeps_the_jobs_already_read():
    """Review 2026-12-01: page 1 gave 20 jobs, page 2 was refused (403), and all 20 were lost."""
    from jobsearch.adapters.aggregators import TheMuseAdapter
    from jobsearch.adapters.base import SourceStatus
    from jobsearch.http import AccessBlocked

    class Client(FakeClient):
        def get(self, url, headers=None, html=False):
            if "page=2" in url:
                raise AccessBlocked("HTTP 403 at " + url)
            return super().get(url, headers, html)
    c = Client()
    page1 = {"page_count": 5, "results": [{"id": i, "name": f"Job {i}", "company": {"name": "Acme"}, "locations": [],
                                            "refs": {"landing_page": f"https://www.themuse.com/jobs/{i}"}} for i in range(20)]}
    c.set("https://www.themuse.com/api/public/jobs?page=1&location=Flexible+%2F+Remote", page1)
    st = SourceStatus("themuse")
    got = TheMuseAdapter(c, {"search_size": {"newest_jobs_per_site": 100}}).run(st)
    assert len(got) == 20 and st.state == "ok" and "refused" in st.errors[0]


def test_robots_txt_server_error_means_not_allowed(monkeypatch):
    """RFC 9309: a robots.txt server error means everything is disallowed; a missing robots.txt means no rules."""
    from jobsearch.http import HttpClient, Response
    c = HttpClient("test", min_interval=0, sleep=lambda s: None, check=lambda u: None)
    answers = {"https://a.example/robots.txt": 503, "https://b.example/robots.txt": 404}
    monkeypatch.setattr(c, "_raw", lambda method, url, headers, data, check_robots=False, retries=None:
                        Response(url, url, answers.get(url, 200), {}, "", []))
    assert c.robots_allowed("https://a.example/jobs/1") is False
    assert c.robots_allowed("https://b.example/jobs/1") is True


def test_a_job_that_fails_to_process_is_skipped_and_logged(root, monkeypatch):
    """The skip handler itself must work: one bad job is logged and the search still finishes."""
    from jobsearch import pipeline as pl
    c = FakeClient()
    setup_board(c, [gh_job(1, "Salesforce Administrator"), gh_job(2, "Salesforce Business Systems Analyst")])
    real = pl.evaluate_posting
    def boom(p, exp, *a, **k):
        if p.title == "Salesforce Business Systems Analyst":
            raise ValueError("odd data")
        return real(p, exp, *a, **k)
    monkeypatch.setattr(pl, "evaluate_posting", boom)
    info = run(root, c)
    assert [j["title"] for j in jobs(root)] == ["Salesforce Administrator"]
    assert any("odd data" in e for e in info["errors"])

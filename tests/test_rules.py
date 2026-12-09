"""Hard-filter tests. All inputs are synthetic TEST FIXTURES, not live listings."""
import pytest

from jobsearch.models import PASS, FAIL, UNCLEAR
from jobsearch.rules import salary, location, cloud, certs, npsp
from jobsearch.text import segment

URL = "https://example.test/job/1"


# ---------------------------------------------------------------- salary boundaries
@pytest.mark.parametrize("lo,hi,expected", [
    (100_000, 100_000, PASS),    # single salary exactly 100k
    (99_999, 99_999, FAIL),
    (90_000, 110_000, PASS),
    (95_000, 105_000, PASS),
    (90_000, 100_000, FAIL),     # range ending exactly at 100k: upper must be STRICTLY greater
    (85_000, 120_000, FAIL),     # lower below 90k
    (90_000, 100_001, PASS),
    (89_999, 150_000, FAIL),
])
def test_salary_amount_boundaries(lo, hi, expected):
    assert salary.evaluate_amounts(lo, hi)[0] == expected


@pytest.mark.parametrize("text,expected", [
    ("Salary: $100,000 per year.", PASS),
    ("The base salary range for this role is $90,000 - $110,000.", PASS),
    ("Base pay range: $95K–$105K annually.", PASS),
    ("Pay range: $90,000 to $100,000 per year.", FAIL),
    ("The annual salary range is $85,000-$120,000.", FAIL),
    ("Salary range $90-110K", PASS),
])
def test_salary_text_parsing(text, expected):
    assert salary.evaluate([], text, URL, True).outcome == expected


def test_salary_ignores_bonus_and_total_comp():
    t = "Total compensation of $150,000 - $180,000 including bonus. Base salary: $80,000 - $95,000."
    r = salary.evaluate([], t, URL, True)
    assert r.outcome == FAIL and r.data["max"] == 95_000


def test_salary_ote_only_is_unclear():
    r = salary.evaluate([], "OTE: $140,000 with uncapped commission.", URL, True)
    assert r.outcome == UNCLEAR


def test_salary_missing_is_unclear():
    assert salary.evaluate([], "Competitive salary and benefits.", URL, True).outcome == UNCLEAR


def test_salary_third_party_listing_counts_but_is_labeled():
    r = salary.evaluate([], "Salary: $120,000 per year", URL, authoritative=False)
    assert r.outcome == PASS and r.evidence[0].source == "third_party"


def test_salary_predicted_is_unclear():
    r = salary.evaluate([{"min": 120000, "max": 130000, "interval": "year", "predicted": True}], "", URL, authoritative=False)
    assert r.outcome == UNCLEAR


def test_salary_hourly_held_separately():
    r = salary.evaluate([], "Pay: $50 - $60 per hour", URL, True)
    assert r.outcome == UNCLEAR and r.data["compensation_type"] == "hourly"


def test_salary_contract_held_separately():
    r = salary.evaluate([], "Salary: $120,000 per year", URL, True, employment_type="Contract")
    assert r.outcome == UNCLEAR and r.data["compensation_type"] == "contract"


def test_salary_location_bands_nm_applicable():
    bands = [
        {"min": 120_000, "max": 140_000, "interval": "year", "label": "Zone A (CA, NY, WA)"},
        {"min": 85_000, "max": 100_000, "interval": "year", "label": "All other US locations"},
    ]
    assert salary.evaluate(bands, "", URL, True).outcome == FAIL


def test_salary_location_bands_nm_named_pass():
    bands = [
        {"min": 120_000, "max": 140_000, "interval": "year", "label": "Tier 1"},
        {"min": 92_000, "max": 115_000, "interval": "year", "label": "New Mexico"},
    ]
    assert salary.evaluate(bands, "", URL, True).outcome == PASS


def test_salary_location_bands_undeterminable_unclear():
    bands = [
        {"min": 120_000, "max": 140_000, "interval": "year", "label": "Zone 1"},
        {"min": 80_000, "max": 98_000, "interval": "year", "label": "Zone 2"},
    ]
    assert salary.evaluate(bands, "", URL, True).outcome == UNCLEAR


def test_salary_all_bands_pass():
    bands = [
        {"min": 120_000, "max": 140_000, "interval": "year", "label": "Zone 1"},
        {"min": 100_000, "max": 120_000, "interval": "year", "label": "Zone 2"},
    ]
    assert salary.evaluate(bands, "", URL, True).outcome == PASS


def test_salary_up_to_only():
    assert salary.evaluate([], "Salary up to $100,000 per year.", URL, True).outcome == FAIL
    assert salary.evaluate([], "Salary up to $130,000 per year.", URL, True).outcome == UNCLEAR


def test_salary_not_confused_by_org_revenue():
    r = salary.evaluate([], "We manage $16.2M in annual donations. Salary: $105,000 per year.", URL, True)
    assert r.outcome == PASS


# ---------------------------------------------------------------- location / NM
def L(loc, text, wt=None):
    return location.evaluate(loc, wt, text, URL, True)


def test_remote_anywhere_us_passes():
    assert L("Remote", "This role is fully remote and open to candidates anywhere in the United States.").outcome == PASS


def test_remote_us_passes_owner_policy():
    assert L("Remote - US", "This is a remote position.").outcome == PASS
    assert L("Remote", "Fully remote role for candidates based in the United States.").outcome == PASS


def test_remote_without_country_is_unclear():
    assert L("Remote", "This is a remote position.").outcome == UNCLEAR


def test_remote_us_with_other_state_label_is_unclear():
    assert L("Remote - Texas", "This is a remote position.").outcome == UNCLEAR


def test_join_us_is_not_a_us_location():
    assert L("Remote", "Join us! This is a remote position.").outcome == UNCLEAR


def test_nm_explicitly_excluded():
    r = L("Remote - US", "Fully remote. We are unable to hire in the following states: Alaska, Hawaii, New Mexico.")
    assert r.outcome == FAIL


def test_nm_excluded_by_abbreviation():
    assert L("Remote", "Remote (US). Excluding residents of CA, NY, NM.").outcome == FAIL


def test_allowed_state_list_without_nm():
    assert L("Remote", "Remote role. Candidates must reside in one of the following states: Texas, Colorado, Arizona.").outcome == FAIL


def test_allowed_state_list_with_nm():
    assert L("Remote", "Remote role. Candidates must reside in one of the following states: Texas, New Mexico, Arizona.").outcome == PASS


def test_anywhere_but_certain_states_is_unclear():
    t = "Remote anywhere in the US. We are not able to hire in all states; eligible states are listed on our careers page."
    assert L("Remote", t).outcome == UNCLEAR


def test_hybrid_rejected():
    assert L("Denver, CO (Hybrid)", "Great team.").outcome == FAIL
    assert L("Remote", "This is a hybrid role with 3 days per week in the office.").outcome == FAIL
    assert L("Austin, TX", "Join us.", wt="hybrid").outcome == FAIL


def test_onsite_not_remote_rejected():
    assert L("Chicago, IL", "Join our team in our downtown office.").outcome == FAIL


def test_non_us_rejected():
    assert L("Remote - Canada", "Fully remote.").outcome == FAIL


def test_new_mexico_not_confused_with_mexico():
    assert L("Remote - New Mexico", "Fully remote.").outcome == PASS


def test_travel_reported_separately():
    r = L("Remote", "Fully remote anywhere in the US. Travel up to 10% for annual team meetings.")
    assert r.outcome == PASS and r.data["travel"]


# ---------------------------------------------------------------- Salesforce Cloud
def C(text):
    return cloud.evaluate(segment(text), URL, True)


def test_cloud_required_rejected():
    t = "Requirements:\n- 3+ years of Salesforce administration\n- Experience with Sales Cloud required"
    assert C(t).outcome == FAIL


def test_cloud_preferred_ok():
    t = "Requirements:\n- 3+ years of Salesforce administration\nPreferred Qualifications:\n- Service Cloud experience"
    assert C(t).outcome == PASS


def test_cloud_a_plus_ok():
    assert C("Qualifications:\n- Marketing Cloud experience is a plus").outcome == PASS


def test_cloud_mixed_sentence_split():
    r = C("Qualifications:\n- Sales Cloud experience required; Service Cloud a plus")
    assert r.outcome == FAIL and r.data["required"][0]["cloud"] == "Sales Cloud"


def test_cloud_responsibility_work_with_is_ok():
    t = "Responsibilities:\n- Administer and configure our Service Cloud instance\nRequirements:\n- 2+ years Salesforce admin experience"
    assert C(t).outcome == PASS


def test_cloud_responsibility_demanding_prior_expertise():
    t = "Responsibilities:\n- Leverage your deep Experience Cloud expertise to own our partner portal"
    assert C(t).outcome == FAIL


def test_cloud_mention_only_ok():
    assert C("About us: we recently migrated to Salesforce Sales Cloud.").outcome == PASS


def test_cloud_ambiguous_example():
    t = "Requirements:\n- Experience with Salesforce products such as Sales Cloud or Service Cloud"
    assert C(t).outcome == UNCLEAR


def test_cloud_no_section_ambiguous():
    assert C("Experience with Revenue Cloud.").outcome == UNCLEAR


def test_cpq_not_revenue_cloud():
    assert C("Requirements:\n- 2+ years Salesforce CPQ experience required").outcome == PASS


def test_npsp_not_nonprofit_cloud_in_cloud_rule():
    assert C("Requirements:\n- Required: experience with Salesforce NPSP").outcome == PASS


def test_nonprofit_cloud_required_rejected():
    assert C("Requirements:\n- Nonprofit Cloud experience required").outcome == FAIL


def test_aws_google_cloud_ignored():
    assert C("Requirements:\n- Experience with AWS or Google Cloud required\n- Salesforce admin experience").outcome == PASS


def test_cloud_or_similar_ok():
    assert C("Requirements:\n- Sales Cloud or similar CRM experience").outcome == PASS


def test_cloud_not_required_wording():
    assert C("Requirements:\n- No Marketing Cloud experience required").outcome == PASS


# ---------------------------------------------------------------- certifications
def CE(text, prof=None):
    return certs.evaluate(segment(text), URL, True, prof)


def test_admin_cert_required_allowed_and_gap():
    r = CE("Requirements:\n- Salesforce Certified Administrator certification required")
    assert r.outcome == PASS
    assert any("not documented" in g for g in r.data["fit_gaps"])


def test_ba_cert_required_allowed():
    assert CE("Requirements:\n- Salesforce Business Analyst certification required").outcome == PASS


def test_other_cert_required_prehire_rejected():
    assert CE("Requirements:\n- Salesforce Platform App Builder certification required").outcome == FAIL
    assert CE("Requirements:\n- Must hold an active PMP certification").outcome == FAIL
    assert CE("Requirements:\n- Salesforce Advanced Administrator certification required").outcome == FAIL


def test_other_cert_preferred_ok():
    assert CE("Preferred:\n- Platform App Builder certification").outcome == PASS
    assert CE("Requirements:\n- Salesforce Advanced Administrator certification preferred").outcome == PASS


def test_post_hire_cert_allowed_with_deadline():
    r = CE("Requirements:\n- Must obtain Salesforce Platform App Builder certification within six months of starting")
    assert r.outcome == PASS
    ph = r.data["post_hire"][0]
    assert "Salesforce Platform App Builder" in ph["names"] and "six months" in ph["deadline"]


def test_post_hire_admin_cert_allowed():
    r = CE("Requirements:\n- Salesforce Administrator certification must be obtained within 90 days of hire")
    assert r.outcome == PASS and r.data["post_hire"]


def test_ambiguous_cert_deadline_unclear():
    assert CE("Requirements:\n- Must obtain Salesforce Platform App Builder certification").outcome == UNCLEAR


def test_cert_alternatives_with_allowed_option():
    assert CE("Requirements:\n- Salesforce Administrator or Platform App Builder certification required").outcome == PASS


def test_cert_alternatives_without_allowed_option():
    assert CE("Requirements:\n- Platform App Builder or Platform Developer I certification required").outcome == FAIL


def test_cert_and_combination_rejected():
    assert CE("Requirements:\n- Salesforce Administrator and Platform App Builder certifications required").outcome == FAIL


def test_degree_not_cert():
    assert CE("Requirements:\n- Bachelor's degree required").outcome == PASS


def test_cert_or_equivalent_experience_ok():
    assert CE("Requirements:\n- Salesforce Advanced Administrator certification or equivalent experience").outcome == PASS


def test_cert_benefit_not_requirement():
    assert CE("Benefits:\n- We pay for Salesforce certifications, including Platform App Builder").outcome == PASS


def test_post_hire_cert_does_not_override_cloud_failure():
    from jobsearch.classify import decide
    t = ("Requirements:\n- Sales Cloud experience required\n"
         "- Must earn Salesforce Sales Cloud Consultant certification within 6 months of hire")
    segs = segment(t)
    rc = cloud.evaluate(segs, URL, True)
    rce = certs.evaluate(segs, URL, True)
    assert rce.outcome == PASS and rc.outcome == FAIL
    status, _ = decide([rc, rce], None, True)
    assert status == "Rejected"


# ---------------------------------------------------------------- NPSP
def test_npsp_detected():
    assert npsp.detect("Experience with Salesforce Nonprofit Success Pack (NPSP) preferred")["npsp"]


def test_nonprofit_employer_not_npsp():
    d = npsp.detect("We are a 501(c)(3) nonprofit organization using Salesforce.")
    assert not d["npsp"]


def test_nonprofit_cloud_is_not_npsp():
    d = npsp.detect("Experience with Salesforce Nonprofit Cloud required.")
    assert not d["npsp"] and d["nonprofit_cloud_mentioned"]


def test_salary_between_and():
    assert salary.evaluate([], "Salary between $95,000 and $115,000 per year.", URL, True).outcome == PASS


def test_salary_not_merged_with_401k():
    r = salary.evaluate([], "Salary: $100,000 per year and 401k matching.", URL, True)
    assert r.outcome == PASS and r.data["min"] == 100_000


def test_office_label_with_remote_us_option_passes():
    assert L("Denver, CO; Remote - United States", "Join our team.").outcome == PASS
    assert L("Denver, CO", "Join our team. This is a remote position.").outcome == UNCLEAR


def test_company_note_listing_every_way_of_working_is_not_a_hybrid_requirement():
    """American Express, 2026-11: location "Remote, Remote, US" was failed as hybrid because of this note."""
    note = ("Depending on role and business needs, colleagues will either work onsite, in a hybrid model "
            "(combination of in-office and virtual days) or fully virtually. Remote within the United States, anywhere in the US.")
    r = location.evaluate("Remote, Remote, US", None, note, "u", True)
    assert r.outcome == PASS and r.data.get("remote") is True
    # a real hybrid requirement still fails
    assert location.evaluate("Remote, US", None, "This is a hybrid role: two days a week in our Denver office.", "u", True).outcome == FAIL


def test_remote_in_the_job_title_counts_as_advertised_remote():
    """Eleos Health via Built In, 2026-11: no location given, title "(US, Remote)"."""
    r = location.evaluate("", None, "Manage our Salesforce org.", "u", False, None, "Salesforce Administrator (US, Remote)")
    assert r.data.get("remote") is True and r.outcome != FAIL
    assert location.evaluate("", None, "Manage our Salesforce org.", "u", False, None, "Salesforce Administrator").outcome == FAIL


# Ported from the public repo's review (2026-12-01): location wording that was read wrongly for New Mexico.
@pytest.mark.parametrize("label,text,want", [
    ("Virtual", "This is a virtual position open to candidates anywhere in the United States.", "pass"),
    ("Telework", "Eligible for full-time telework anywhere in the United States.", "pass"),
    ("Home Based - US", "Home based role, anywhere in the United States.", "pass"),
    ("Remote - US", "We can hire in AZ, CO, TX and UT.", "fail"),
    ("Remote - US", "Applicants must currently reside in AZ, CO, TX or UT.", "fail"),
    ("Remote - US", "Remote. Must reside in AZ, CO, or TX\n- Coordinate programs across our New Mexico sites", "fail"),
    ("Remote - US", "This role is not available in New Mexico. Remote within the United States.", "fail"),
    ("Remote - US", "Remote within the United States. Not eligible: New Mexico, Alaska, Hawaii.", "fail"),
    ("Remote (US) - excludes NM", "Remote role.", "fail"),
    ("Remote - US", "Requirements:\n- Unable to hire in California or New York\n- Preference for candidates in New Mexico\nRemote within the United States.", "pass"),
    ("Remote - US", "Except for quarterly trips to our office in Albuquerque, New Mexico, this role is fully remote within the US.", "pass"),
    ("Remote - Latin America", "Remote role across Latin America.", "notpass"),
])
def test_location_review_cases_for_new_mexico(label, text, want):
    got = location.evaluate(label, None, text, "u", True).outcome
    assert got == want if want != "notpass" else got != "pass"


@pytest.mark.parametrize("text,lo,hi,interval", [
    ("Salary range: $50,000.00 - $60,000.00 per year.", 50000, 60000, "year"),
    ("Salary: $95,000 - $105,000 + bonus.", 95000, 105000, "year"),
    ("Pay: $40-$48 per hour, or $83,200-$99,840 annually.", 83200, 99840, "year"),
    ("Salary range: 80,000 - 95,000 USD per year.", 80000, 95000, "year"),
    ("Salary: 105k - 125k per year.", 105000, 125000, "year"),
])
def test_salary_wording_review_cases(text, lo, hi, interval):
    found = [f for f in salary.extract_text_salaries(text) if f["interval"] == interval and not f.get("currency")]
    assert (found[0]["min"], found[0]["max"]) == (lo, hi)


def test_base_salary_before_ote_and_other_currencies():
    r = salary.evaluate([], "Base salary $90,000; OTE $150,000.", "u", True)
    assert r.outcome == FAIL                       # the base salary is below $100,000; the OTE is not the salary
    assert salary.evaluate([], "Salary range: CAD $120,000 - $140,000 per year.", "u", True).outcome == UNCLEAR

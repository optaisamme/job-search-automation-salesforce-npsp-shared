"""Remote + New Mexico eligibility hard filter, travel and time-zone reporting.

Policy:
  * Must be fully remote. Hybrid / routine office attendance -> fail.
  * Must permit residence in New Mexico. "Remote" alone is NOT nationwide eligibility.
  * Explicit "anywhere in the US" (no conflicting restriction) -> pass.
  * NM explicitly excluded, or an allowed-state list omitting NM -> fail.
  * Otherwise state eligibility ambiguous -> unclear (Needs Verification).
"""
from __future__ import annotations

import re

from ..models import RuleResult, Evidence, PASS, FAIL, UNCLEAR
from ..text import excerpt

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}
_STATE_NAME_RE = re.compile(r"\b(" + "|".join(sorted((re.escape(v) for v in STATES.values()), key=len, reverse=True)) + r")\b", re.I)
_STATE_ABBR_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(STATES.keys()) + r")(?![A-Za-z])")
NM_RE = re.compile(r"(?i:\bnew\s+mexico\b)|(?<![A-Za-z])NM(?![A-Za-z])")

REMOTE_RE = re.compile(r"\b(fully\s+remote|100%\s+remote|remote|work\s+from\s+home|wfh|telecommut\w*|work\s+from\s+anywhere|distributed\s+team"
                       r"|tele[\s-]?work\w*|(fully\s+|100%\s+)?virtual\s+(position|role|job|opportunity)|fully\s+virtual|100%\s+virtual"
                       r"|home[\s-]based\s+(position|role|job))\b", re.I)
# a location label or job title can say it in one word: "Virtual", "Telework", "Home Based - US", "Anywhere (US)"
REMOTE_LABEL_RE = re.compile(r"\b(remote|virtual|tele[\s-]?work\w*|telecommut\w*|home[\s-]based|work\s+from\s+home|wfh|anywhere)\b", re.I)
HYBRID_STRONG = [
    re.compile(r"\b(this|the)\s+(role|position|job|opportunity)\s+is\s+(a\s+)?hybrid\b", re.I),
    re.compile(r"\bhybrid\s+(role|position|schedule|work\s+(model|schedule|arrangement)|model|arrangement)\b", re.I),
    re.compile(r"\b(\d|one|two|three|four)\s+(or\s+more\s+)?days?\s+(per|a|each|every)\s+week\s+(in|at|from)\s+(the|our|an?)\s+\w*\s*office", re.I),
    re.compile(r"\bin[\s-]office\s+(at\s+least\s+)?(\d|one|two|three|four)\s+days", re.I),
    re.compile(r"\b(must|required\s+to|expected\s+to)\s+(be\s+able\s+to\s+)?(report|commute|come)\s+(in)?to\s+(the|our|an?)\s+\w*\s*office\b", re.I),
    re.compile(r"\b(on[\s-]?site|in[\s-]person|in[\s-]office)\s+(role|position|requirement)\b", re.I),
    re.compile(r"\bnot\s+(a\s+)?(fully\s+)?remote\b|\bremote\s+work\s+is\s+not\s+(available|an\s+option)", re.I),
]
# A company note listing every way of working ("colleagues will either work onsite, in a hybrid model ... or fully
# virtually") is not a hybrid requirement for this job.
WORK_OPTIONS = re.compile(r"\b(either|depending\s+on)\b.*\bor\s+(fully\s+|100%\s+|completely\s+)?(remote(ly)?|virtual(ly)?|from\s+home)\b", re.I)
HYBRID_NEGATION = re.compile(r"\b(not\s+(a\s+)?hybrid|no\s+(office|in[\s-]office)\s+(requirement|attendance))\b", re.I)
OFFICE_PERIODIC_UNCLEAR = re.compile(r"\b(monthly|once\s+a\s+month|every\s+month)\b.{0,40}\b(office|on[\s-]?site|in[\s-]person)\b|\b(office|on[\s-]?site|in[\s-]person)\b.{0,40}\b(monthly|once\s+a\s+month)\b", re.I)
LOC_HYBRID = re.compile(r"\bhybrid\b|\bon[\s-]?site\b|\bin[\s-]office\b", re.I)

NATIONWIDE = re.compile(
    r"anywhere\s+(with)?in\s+the\s+(u\.?s\.?a?\.?|united\s+states|us|continental\s+(u\.?s\.?|united\s+states))"
    r"|all\s+50\s+(u\.?s\.?\s+)?states|any\s+(u\.?s\.?|us)\s+state|in\s+any\s+(of\s+the\s+)?(50\s+)?states"
    r"|remote[\s\-–(,:]*(anywhere\s+in\s+the\s+)?(u\.?s\.?|united\s+states|usa)[\s\-–(,:]*nationwide"
    r"|nationwide\s+remote|remote\s+nationwide",
    re.I,
)
RESTRICTION_VAGUE = re.compile(
    r"\b(not\s+(able|eligible|currently\s+able)\s+to\s+(hire|employ)\s+in\s+(all|every|certain|some)\s+states"
    r"|(certain|select|specific|approved|eligible|registered)\s+(u\.?s\.?\s+)?states"
    r"|(hire|hiring|employ)\s+in\s+most\s+states|state\s+restrictions?\s+appl(y|ies))\b", re.I)
EXCLUSION_CUE = re.compile(
    r"\b(unable|not\s+able|cannot|can\s*not|can't|do(es)?\s+not|are\s+not|is\s+not|isn't|not\s+currently|not\s+eligible|not\s+available|ineligible|excluding|except(ion)?|exclude[sd]?|outside\s+of|other\s+than|with\s+the\s+exception)\b", re.I)
# words that show a sentence is about where people can be hired or live (not "our headquarters is in Indiana")
HIRING_CONTEXT = re.compile(r"\b(states?|reside\w*|residents?|resid\w+|hire|hiring|employ\w*|candidates?|applicants?|eligib\w*|available|work\s+from|live\s+in|living\s+in|based\s+in)\b", re.I)
ALLOWED_LIST_CUE = re.compile(
    r"(?:(?:able|eligible|authorized|registered|licensed)\s+to\s+(?:hire|employ|work)(?:\s+\w+){0,3}\s+in"
    r"|(?:currently\s+)?(?:hiring|hire|employ)(?:\s+\w+){0,3}\s+(?:in|from)\s+(?:the\s+following|these|select)"
    r"|must\s+(?:currently\s+)?(?:reside|live|be\s+located|be\s+based|be\s+a\s+resident)\s+(?:in|within)"
    r"|(?:we\s+)?can\s+(?:only\s+)?(?:hire|employ)(?:\s+\w+){0,2}\s+in"
    r"|states\s+we\s+(?:can\s+)?(?:hire|employ)\s+in"
    r"|(?:position|role|job)\s+is\s+(?:only\s+)?available\s+(?:to\s+\w+\s+)?in"
    r"|(?:reside|residing|located|based)\s+in\s+(?:one\s+of\s+)?(?:the\s+following|these)"
    r"|(?:following|these)\s+states\s*:"
    r"|open\s+to\s+(?:candidates|applicants|residents)\s+(?:located|residing|based)?\s*in)", re.I)
NON_US = re.compile(r"\b(canada|united\s+kingdom|\buk\b|europe|emea|apac|latam|latin\s+america|india|philippines|australia|germany|ireland|brazil|argentina|colombia|poland|portugal|spain|netherlands|france|singapore|japan|south\s+africa|costa\s+rica|(?<!new\s)mexico"
                    r"|israel|pakistan|indonesia|morocco|malta|tunisia|albania|moldova|panama|peru|chile|nigeria|kenya|egypt|turkey|ukraine|romania)\b", re.I)
# Foreign cities that job sites write with their country's code, which is also a US state code: "Tel Aviv, IL" is
# Israel, not Illinois; "Berlin, DE" is Germany. Only the city followed by its own country's code counts, because
# many of these names are also US towns ("Berlin, NH", "Lima, OH", "Delhi, NY", "Toronto, OH").
FOREIGN_CITIES = {
    "IL": r"tel[\s-]aviv|jerusalem|haifa|herzliya|petah\s+tikva|ramat\s+gan|be'?er\s+sheva",
    "DE": r"berlin|munich|m[uü]nchen|hamburg|frankfurt|cologne|k[oö]ln|stuttgart|d[uü]sseldorf|leipzig",
    "IN": r"bangalore|bengaluru|mumbai|new\s+delhi|delhi|hyderabad|pune|chennai|gurgaon|gurugram|noida|kolkata|ahmedabad",
    "CO": r"bogot[aá]|medell[ií]n|cali|barranquilla",
    "AR": r"buenos\s+aires|c[oó]rdoba|rosario|mendoza",
    "ID": r"jakarta|bandung|surabaya",
    "MA": r"casablanca|rabat|marrakech|tangier",
    "MT": r"valletta|sliema",
    "TN": r"tunis|sfax",
    "AL": r"tirana",
    "MD": r"chi[sș]in[aă]u",
    "PA": r"panama\s+city",
    "CA": r"toronto|vancouver|montr[eé]al|ottawa|calgary|edmonton|winnipeg|mississauga",
}
_FOREIGN_CODE = {code: re.compile(r"\b(?:" + cities + r")\s*,?\s*" + code + r"\b", re.I) for code, cities in FOREIGN_CITIES.items()}


def _foreign_codes(s: str) -> set[str]:
    """Two-letter codes used as a country right after one of its cities ("Tel Aviv, IL" -> {"IL"})."""
    return {code for code, rx in _FOREIGN_CODE.items() if rx.search(s or "")}
US_RE = re.compile(r"\b(u\.?s\.?a?\.?|united\s+states|us|usa|(?<!latin\s)(?<!south\s)(?<!central\s)america)\b", re.I)
US_LABEL = re.compile(r"\b(us|u\.s\.?|usa|u\.s\.a\.?|united\s+states|(?<!latin\s)(?<!south\s)(?<!central\s)america|nationwide)\b", re.I)
US_TEXT = re.compile(
    r"\b(remote[\s,(\-–:]*(in\s+the\s+|within\s+the\s+)?(us|u\.s\.|usa|united\s+states))\b"
    r"|\b(u\.s\.|us|usa)[\s-]based\b"
    r"|\b(within|in|across|throughout)\s+the\s+(u\.s\.|us|usa|united\s+states)\b"
    r"|\bunited\s+states\b",
    re.I)
TRAVEL_RE = re.compile(r"\btravel", re.I)
NO_TRAVEL = re.compile(r"\bno\s+travel\b|\btravel\s+(is\s+)?not\s+required\b", re.I)
TZ_RE = re.compile(r"\b(EST|EDT|ET|Eastern|CST|CDT|CT|Central|MST|MDT|MT|Mountain|PST|PDT|PT|Pacific)\b\s*(time(\s+zone)?|hours|business\s+hours|tz)?", re.I)


def _clause_window(full: str, start: int, maxlen: int = 400) -> str:
    """Text from start to the end of the sentence or list that follows (bounded)."""
    w = full[start: start + maxlen]
    w = re.split(r"\n\s*\n", w)[0]
    m = re.search(r"[.!?]\s+(?=[A-Z])(?!(" + "|".join(re.escape(v) for v in STATES.values()) + r")\b)", w)
    return w[: m.start() + 1] if m else w


CANADA_PROVINCE = re.compile(r"\b(ON|BC|QC|AB|MB|SK|NS|NB|NL|PE|YT|NT|NU),?\s*CA\b")


def _states_in(s: str) -> set[str]:
    names = {m.group(1).lower() for m in _STATE_NAME_RE.finditer(s)}
    abbrs = {STATES[m.group(1)].lower() for m in _STATE_ABBR_RE.finditer(s)}
    if CANADA_PROVINCE.search(s):   # "Toronto, ON, CA": CA is Canada, and ON is a province
        abbrs -= {"california"}
    for code in _foreign_codes(s):  # "Tel Aviv, IL": IL is Israel here, not Illinois
        if not re.search(r"(?<![A-Za-z])" + code + r"(?![A-Za-z])", _FOREIGN_CODE[code].sub(" ", s)):
            abbrs.discard(STATES[code].lower())
    return names | abbrs


def travel_requirements(text: str) -> list[str]:
    out = []
    for line in re.split(r"(?<=[.!?])\s+|\n", text):
        if TRAVEL_RE.search(line) and not re.search(r"travel\s+(reimburse|stipend|allowance|insurance)", line, re.I):
            out.append(excerpt(line, 200))
    if any(NO_TRAVEL.search(o) for o in out):
        return [o for o in out if NO_TRAVEL.search(o)] or out
    return out[:4]


def timezone_requirements(text: str) -> list[str]:
    out = []
    for line in re.split(r"(?<=[.!?])\s+|\n", text):
        if TZ_RE.search(line) and re.search(r"\b(hours|time\s*zone|timezone|overlap|available|working)\b", line, re.I):
            # avoid matching 'PT' inside unrelated words and 'MT' noise without hour context
            out.append(excerpt(line, 200))
    return out[:3]


def evaluate(location_text: str, workplace_type: str | None, text: str, url: str | None,
             authoritative: bool, structured_locations: list[str] | None = None, title: str = "") -> RuleResult:
    loc = location_text or ""
    full = f"{loc}\n{text}"
    src = "employer_page" if authoritative else "third_party"
    ev: list[Evidence] = []
    data: dict = {"location_label": loc, "travel": travel_requirements(text), "timezone": timezone_requirements(text)}

    def res(outcome: str, reason: str) -> RuleResult:
        return RuleResult("location", outcome, reason, ev[:5], data)

    # ---- 1. fully remote? -------------------------------------------------
    wt = (workplace_type or "").lower()
    if wt in ("hybrid", "onsite", "on-site", "in_office", "in-office"):
        ev.append(Evidence(f"workplace type: {workplace_type}; location: {loc}", url, src))
        return res(FAIL, f"Workplace type is {workplace_type}")
    if LOC_HYBRID.search(loc):
        ev.append(Evidence(f"location: {loc}", url, src))
        return res(FAIL, "Location label indicates hybrid/on-site")
    for pat in HYBRID_STRONG:
        m = pat.search(text)
        if not m:
            continue
        start = max(text.rfind(c, 0, m.start()) for c in ".!?\n") + 1
        ends = [i for i in (text.find(c, m.end()) for c in ".!?\n") if i >= 0]
        sentence = text[start:min(ends) if ends else len(text)]
        if WORK_OPTIONS.search(sentence):
            continue
        if not HYBRID_NEGATION.search(text[max(0, m.start() - 40): m.end() + 40]):
            ev.append(Evidence(excerpt(text[max(0, m.start() - 100): m.end() + 100]), url, src))
            return res(FAIL, "Posting requires hybrid/routine office attendance")
    # the job title counts too: "Salesforce Administrator (US, Remote)" with no location given
    remote = wt == "remote" or bool(REMOTE_LABEL_RE.search(loc)) or bool(REMOTE_RE.search(text)) or bool(REMOTE_LABEL_RE.search(title or ""))
    if not remote:
        ev.append(Evidence(f"location: {loc or '(none)'}", url, src))
        return res(FAIL, "Not advertised as remote")
    m = REMOTE_LABEL_RE.search(loc) or REMOTE_RE.search(text)
    if m:
        hay = loc if REMOTE_LABEL_RE.search(loc) else text
        ev.append(Evidence(excerpt(hay[max(0, m.start() - 80): m.end() + 120]), url, src))
    periodic = OFFICE_PERIODIC_UNCLEAR.search(text)
    data["remote"] = True

    # ---- 2. New Mexico eligibility ----------------------------------------
    # 2a. explicit exclusion of NM
    excl_label = EXCLUSION_CUE.search(loc)   # "Remote (US) - excludes NM"
    if excl_label and NM_RE.search(loc[excl_label.start():]):
        ev.append(Evidence(f"location: {loc}", url, src))
        data["nm_eligible"] = False
        return res(FAIL, "New Mexico explicitly excluded")
    for em in EXCLUSION_CUE.finditer(text):
        window = _clause_window(text, em.start()).split("\n")[0]   # one line: the next bullet is another thought
        # only a sentence about hiring, residence or eligibility ("our headquarters is in ..." is not an exclusion)
        if NM_RE.search(window) and HIRING_CONTEXT.search(window):
            ev.append(Evidence(excerpt(window, 300), url, src))
            data["nm_eligible"] = False
            return res(FAIL, "New Mexico explicitly excluded")

    # 2b. allowed-state list
    for am in ALLOWED_LIST_CUE.finditer(full):
        # an exclusion cue just before the list ("unable to hire in the following states:") makes it a list of
        # EXCLUDED states, not allowed ones
        lead = re.split(r"[.!?\n]", full[max(0, am.start() - 80): am.start() + len(am.group(0))])[-1]
        if EXCLUSION_CUE.search(lead):
            continue
        window = _clause_window(full, am.start(), 600)
        rest = window[len(am.group(0)):]
        first, _, later = rest.partition("\n")
        if _states_in(first):   # the list is on this line; the next line is another thought
            listed = _states_in(first)
        else:                   # "the following states:" then one state per line
            listed = set()
            for ln in later.split("\n"):
                found = _states_in(ln)
                if not found or len(ln.split()) > 8:
                    break
                listed |= found
        if not listed:
            continue
        ev.append(Evidence(excerpt(window, 300), url, src))
        if "new mexico" in listed:
            data["nm_eligible"] = True
            return res(UNCLEAR if periodic else PASS,
                       "New Mexico appears in the allowed-state list" + ("; periodic office attendance mentioned" if periodic else ""))
        data["nm_eligible"] = False
        return res(FAIL, f"Allowed-state list omits New Mexico")

    # 2c. location label names a non-US region only
    loc_states = _states_in(loc) if loc else set()
    if loc and (NON_US.search(loc) or _foreign_codes(loc)) and not US_RE.search(loc) and not loc_states:
        ev.append(Evidence(f"location: {loc}", url, src))
        data["nm_eligible"] = False
        return res(FAIL, "Remote location is outside the United States")
    if "new mexico" in loc_states:
        data["nm_eligible"] = True
        return res(UNCLEAR if periodic else PASS, "Location label names New Mexico")
    if structured_locations:
        sl = " | ".join(structured_locations)
        st = _states_in(sl)
        if "new mexico" in st:
            ev.append(Evidence(f"applicant location requirements: {sl}", url, src))
            data["nm_eligible"] = True
            return res(PASS, "Structured applicant-location list includes New Mexico")

    vague = RESTRICTION_VAGUE.search(full)
    nation = NATIONWIDE.search(full)
    if nation:
        ev.append(Evidence(excerpt(full[max(0, nation.start() - 80): nation.end() + 80]), url, src))
    if vague:
        ev.append(Evidence(excerpt(full[max(0, vague.start() - 100): vague.end() + 150]), url, src))
        data["nm_eligible"] = None
        return res(UNCLEAR, "Posting says hiring is limited to certain states; New Mexico not confirmed")
    remote_us_label = re.search(r"remote[\s\-–,(:/]*(?:in\s+the\s+|within\s+the\s+)?(?:us|u\.s\.|usa|united\s+states)\b", loc, re.I)
    if loc_states and remote_us_label and not nation:
        data["nm_eligible"] = True
        ev.append(Evidence(f"location: {loc}", url, src))
        if periodic:
            return res(UNCLEAR, "Remote within the US offered, but periodic office attendance mentioned")
        return res(PASS, "Remote within the United States offered (the label also names an office location)")
    if loc_states and not nation:
        data["nm_eligible"] = None
        return res(UNCLEAR, f"Location label names {', '.join(sorted(loc_states))}; residency requirement unclear")
    if nation:
        data["nm_eligible"] = True
        if periodic:
            return res(UNCLEAR, "Remote anywhere in US, but periodic office attendance mentioned")
        return res(PASS, "Explicitly remote anywhere in the United States with no conflicting state restriction")
    # Owner policy (2026-11-02): remote within the United States with no state restriction passes.
    us = US_LABEL.search(loc) or US_TEXT.search(text)
    if us:
        hay = loc if US_LABEL.search(loc) else text
        m2 = US_LABEL.search(loc) or US_TEXT.search(text)
        ev.append(Evidence(excerpt(hay[max(0, m2.start() - 80): m2.end() + 80]), url, src))
        data["nm_eligible"] = True
        if periodic:
            return res(UNCLEAR, "Remote within the US, but periodic office attendance mentioned")
        return res(PASS, "Remote within the United States; no state restriction stated")
    data["nm_eligible"] = None
    return res(UNCLEAR, "Remote, but country/state eligibility not stated")

"""Certification hard filter.

  * Required-before-hire Salesforce Administrator or Salesforce Business Analyst cert: allowed.
  * Any other certification required at application / by start date: reject.
  * Preferred / optional certifications: allowed.
  * Certifications that must be obtained AFTER hire: allowed; reported as a condition
    with name and deadline.
  * Mandatory certification with unclear timing: unclear (Needs Verification).
  * Alternatives: if an allowed cert satisfies an "A or B" requirement, it passes.
  * Allowed certs not documented in the profile are reported as fit gaps.
"""
from __future__ import annotations

import re

from ..models import RuleResult, Evidence, PASS, FAIL, UNCLEAR
from ..text import Segment, excerpt

CERT_WORD = re.compile(r"\b(certif\w*|credential\w*|accredit\w*)\b", re.I)
BENEFIT_CTX = re.compile(r"\b(reimburs\w*|we\s+(pay|cover|support|sponsor)|paid\s+for|stipend|budget|learning\s+(and|&)\s+development|professional\s+development\s+(fund|budget|opportunit)|opportunit(y|ies)\s+to\s+(earn|obtain|pursue))\b", re.I)
ORG_CERT = re.compile(r"\b(certified\s+b\s+corp|great\s+place\s+to\s+work|we\s+are\s+(a\s+)?certified|certified\s+(minority|woman|women)[\s-]owned)\b", re.I)

ALLOWED = [
    ("Salesforce Administrator", re.compile(r"(?<!advanced\s)(?<!advanced\s\s)\b(salesforce\s+)?(certified\s+)?(salesforce\s+)?(platform\s+)?admin(istrator)?\b(?!\s*(ii|2)\b)|\badm[\s-]?201\b", re.I)),
    ("Salesforce Business Analyst", re.compile(r"\b(salesforce\s+)?(certified\s+)?(salesforce\s+)?business\s+analyst\b(?!\s+professional)", re.I)),
]
OTHER = [
    ("Salesforce Advanced Administrator", re.compile(r"\badvanced\s+(salesforce\s+)?admin(istrator)?\b|\badministrator\s+(ii|2)\b|\badm[\s-]?211\b", re.I)),
    ("Salesforce Platform App Builder", re.compile(r"\bapp\s+builder\b", re.I)),
    ("Salesforce Platform Developer", re.compile(r"\bplatform\s+developer\b|\bpd\s?[12]\b", re.I)),
    ("Salesforce Cloud Consultant/Specialist", re.compile(r"\b[\w&]+(\s+[\w&]+)?\s+cloud\s+(consultant|specialist|email\s+specialist|administrator|developer|accredited\s+professional)\b", re.I)),
    ("Salesforce CPQ Specialist", re.compile(r"\bcpq\s+(specialist|certif)", re.I)),
    ("Salesforce Architect", re.compile(r"\b(architect|sharing\s+and\s+visibility|data\s+architecture|identity\s+and\s+access)\b", re.I)),
    ("Salesforce AI Associate / Agentforce Specialist", re.compile(r"\b(ai\s+associate|agentforce\s+specialist)\b", re.I)),
    ("Salesforce Associate", re.compile(r"\bsalesforce\s+(certified\s+)?associate\b", re.I)),
    ("Salesforce Strategy Designer / UX Designer", re.compile(r"\b(strategy|ux)\s+designer\b", re.I)),
    ("Tableau", re.compile(r"\btableau\b", re.I)),
    ("PMP", re.compile(r"\bpmp\b|project\s+management\s+professional", re.I)),
    ("CBAP/CCBA (IIBA)", re.compile(r"\b(cbap|ccba|ecba|iiba)\b|business\s+analysis\s+professional", re.I)),
    ("Scrum/Agile (CSM/PSM/SAFe/PMI-ACP)", re.compile(r"\b(csm|psm|safe|pmi[\s-]acp|scrum\s+master|certified\s+scrum|product\s+owner)\b", re.I)),
    ("ITIL", re.compile(r"\bitil\b", re.I)),
    ("CompTIA / Security", re.compile(r"\b(comptia|security\+|cissp|cism)\b", re.I)),
    ("CFRE", re.compile(r"\bcfre\b", re.I)),
    ("Microsoft / AWS / Google", re.compile(r"\b(microsoft|azure|aws|google)\s+(certified|certification)", re.I)),
]
GENERIC_SF = re.compile(r"\bsalesforce\s+(certification|certified|credential)s?\b|\bsalesforce[\s-]certified\b", re.I)

PREFERRED = re.compile(r"\b(preferred|preferably|a\s+plus|nice[\s-]to[\s-]have|bonus|desired|desirable|ideal(ly)?|optional|helpful|advantage(ous)?|beneficial|welcome|not\s+required|appreciated|big\s+plus)\b", re.I)
EQUIV = re.compile(r"\bor\s+(equivalent|comparable)\s+(experience|knowledge|work\s+experience)\b|\bin\s+lieu\s+of\b", re.I)
POST_HIRE = re.compile(
    r"(within|in\s+the\s+first|during\s+the\s+first|by\s+the\s+end\s+of\s+(the\s+|your\s+)?first)\s+(\d+|one|two|three|four|five|six|nine|twelve|eighteen|twenty[\s-]?four)?\s*(days?|weeks?|months?|years?|quarters?|year)"
    r"(\s+(of|after|from|following)\s+(the\s+)?(your\s+)?(hire|hiring|start|starting|joining|employment|date\s+of\s+hire|start\s+date|onboarding))?"
    r"|\b(after|upon|following)\s+(hire|hiring|joining|starting|employment)\b"
    r"|\b(once|after)\s+(hired|on\s+board|onboarded)\b"
    r"|\bwilling(ness)?\s+to\s+(obtain|earn|pursue|achieve|get)\b"
    r"|\b(will|would)\s+be\s+(required|expected)\s+to\s+(obtain|earn|achieve|complete|get)\b"
    r"|\bable\s+to\s+(obtain|earn|achieve)\b"
    r"|\bwork\s+towards?\b",
    re.I)
MANDATORY_FUTURE = re.compile(r"\b(must|required\s+to|need\s+to|expected\s+to)\s+(obtain|earn|achieve|acquire|get|complete)\b", re.I)
PREHIRE = re.compile(r"\b(required|requires?|must\s+(have|hold|possess|be)|minimum|current(ly)?|active|valid|hold(s|ing)?\s+(an?\s+)?(active|current)|possess(es|ion)?|at\s+time\s+of\s+(application|hire)|prior\s+to\s+(start|hire)|by\s+(the\s+)?start\s+date|mandatory|essential|you\s+have|you('|’)re\s+certified)\b", re.I)
ALT = re.compile(r"\b(or|and/or|either|one\s+of|any\s+of)\b", re.I)
COUNT_REQ = re.compile(r"\b(\d+|two|three|four|five|multiple|several)\+?\s*(or\s+more\s+)?(salesforce\s+)?(certifications|certs|credentials)\b", re.I)
_WORDNUM = {"two": 2, "three": 3, "four": 4, "five": 5, "multiple": 2, "several": 3}


def _names(s: str) -> tuple[list[str], list[str], bool]:
    """Return (allowed_names, other_names, generic_salesforce_mentioned)."""
    other = [n for n, p in OTHER if p.search(s)]
    # mask other-cert spans before testing allowed (avoid 'advanced administrator' -> admin)
    masked = s
    for _, p in OTHER:
        masked = p.sub(" ", masked)
    sf_ctx = bool(re.search(r"salesforce|sfdc|adm[\s-]?201", s, re.I))
    allowed = [n for n, p in ALLOWED if sf_ctx and p.search(masked)]
    generic = bool(GENERIC_SF.search(masked)) and not allowed
    return allowed, other, generic


def _deadline(s: str) -> str | None:
    m = POST_HIRE.search(s)
    return excerpt(m.group(0), 80) if m else None


def evaluate(segments: list[Segment], url: str | None, authoritative: bool,
             profile_certs: list[str] | None = None) -> RuleResult:
    profile_certs = [c.lower() for c in (profile_certs or [])]
    src = "employer_page" if authoritative else "third_party"
    disallowed_prehire, unclear, post_hire, allowed_prehire, preferred, ev = [], [], [], [], [], []

    for seg in segments:
        s = seg.text
        if not CERT_WORD.search(s) or ORG_CERT.search(s):
            continue
        if seg.section == "benefits" or BENEFIT_CTX.search(s):
            continue
        allowed, other, generic = _names(s)
        if not (allowed or other or generic):
            # unnamed certification
            if re.search(r"\bdegree\b", s, re.I) and ALT.search(s):
                continue  # degree-or-certification alternative: not a cert-only requirement
            if PREFERRED.search(s) or seg.section == "preferred" or EQUIV.search(s):
                continue
            if PREHIRE.search(s) or seg.section == "required":
                unclear.append({"name": "Unspecified certification", "why": "unnamed certification requirement", "excerpt": excerpt(s)})
                ev.append(Evidence(excerpt(s), url, src))
            continue

        ev.append(Evidence(excerpt(s), url, src))
        names_all = allowed + other + (["Salesforce certification (unspecified)"] if generic else [])
        item_base = {"names": names_all, "excerpt": excerpt(s), "section": seg.section}

        if PREFERRED.search(s) or seg.section == "preferred":
            preferred.append(item_base)
            continue
        if EQUIV.search(s):
            preferred.append(dict(item_base, why="'or equivalent experience' alternative"))
            continue

        if POST_HIRE.search(s):
            post_hire.append(dict(item_base, deadline=_deadline(s)))
            continue
        if MANDATORY_FUTURE.search(s):
            unclear.append(dict(item_base, why="must obtain certification but timing/deadline not stated"))
            continue

        is_prehire = bool(PREHIRE.search(s)) or seg.section == "required"
        if not is_prehire:
            if other:
                unclear.append(dict(item_base, why="certification mentioned; required vs preferred unclear"))
            continue

        # Pre-hire requirement.
        cnt = COUNT_REQ.search(s)
        n_required = 0
        if cnt:
            tok = cnt.group(1).lower()
            n_required = int(tok) if tok.isdigit() else _WORDNUM.get(tok, 2)
        satisfiable_by_allowed = bool(allowed or generic)
        if other and satisfiable_by_allowed and ALT.search(s) and not re.search(r"\band\b(?!/or)", s, re.I):
            allowed_prehire.append(dict(item_base, why="alternatives include an allowed certification"))
            continue
        if other and satisfiable_by_allowed and ALT.search(s):
            unclear.append(dict(item_base, why="mixed 'and'/'or' wording; unclear whether an allowed certification satisfies it"))
            continue
        if other:
            disallowed_prehire.append(dict(item_base, disallowed=other))
            continue
        if n_required > 2:
            disallowed_prehire.append(dict(item_base, disallowed=[f"{n_required}+ Salesforce certifications"]))
            continue
        if generic and n_required == 2 and not allowed:
            unclear.append(dict(item_base, why="two unspecified Salesforce certifications required; satisfiable only by Admin + BA"))
            continue
        allowed_prehire.append(item_base)

    gaps = []
    for it in allowed_prehire:
        for n in it["names"]:
            if n.lower() not in profile_certs:
                gaps.append(f"{n} certification required before hire; not documented in profile")
    data = {"disallowed_prehire": disallowed_prehire, "unclear": unclear, "post_hire": post_hire,
            "allowed_prehire": allowed_prehire, "preferred": preferred, "fit_gaps": gaps}

    if disallowed_prehire:
        names = sorted({n for it in disallowed_prehire for n in it["disallowed"]})
        return RuleResult("certifications", FAIL, f"Requires before hire: {', '.join(names)}", ev[:5], data)
    if unclear:
        return RuleResult("certifications", UNCLEAR, "; ".join(sorted({u.get('why', '') for u in unclear})), ev[:5], data)
    parts = []
    if allowed_prehire:
        parts.append("required certifications are allowed (Admin/BA)")
    if post_hire:
        parts.append("post-hire certification condition(s): " + "; ".join(f"{', '.join(p['names'])} ({p['deadline'] or 'deadline not stated'})" for p in post_hire))
    if preferred:
        parts.append("other certifications preferred only")
    return RuleResult("certifications", PASS, "; ".join(parts) or "No certification requirements", ev[:5], data)

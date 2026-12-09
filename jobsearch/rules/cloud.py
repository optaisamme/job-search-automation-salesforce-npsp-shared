"""Named Salesforce Cloud hard filter.

Reject only when PRIOR experience with a named Salesforce Cloud is a hard requirement.
  * Mention alone, preferred/optional/"a plus" -> acceptable.
  * Working with a Cloud after hire (a responsibility) -> acceptable unless the
    responsibility explicitly demands prior expertise.
  * NPSP is not Nonprofit Cloud. Standalone CPQ is not Revenue Cloud.
  * AWS/Azure/Google Cloud etc. are not Salesforce Clouds.
  * Genuinely ambiguous required-vs-preferred wording -> unclear.
"""
from __future__ import annotations

import re

from ..models import RuleResult, Evidence, PASS, FAIL, UNCLEAR
from ..text import Segment, excerpt

CLOUD_NAMES = [
    "Sales Cloud", "Service Cloud", "Marketing Cloud", "Nonprofit Cloud", "Revenue Cloud", "Experience Cloud",
    "Community Cloud", "Commerce Cloud", "Education Cloud", "Health Cloud", "Financial Services Cloud",
    "Manufacturing Cloud", "Consumer Goods Cloud", "Data Cloud", "Analytics Cloud", "Net Zero Cloud",
    "Automotive Cloud", "Media Cloud", "Communications Cloud", "Energy and Utilities Cloud",
    "Energy & Utilities Cloud", "Public Sector Cloud", "Loyalty Cloud", "Field Service Cloud", "Industries Cloud",
    "Agentforce Cloud", "Slack Cloud", "B2B Commerce Cloud", "B2C Commerce Cloud", "Philanthropy Cloud",
]
_KNOWN = re.compile(r"\b(" + "|".join(re.escape(n) for n in sorted(CLOUD_NAMES, key=len, reverse=True)) + r")\b", re.I)
# Generic "<Word> Cloud" — only counted when not preceded by a non-Salesforce vendor.
_GENERIC = re.compile(r"\b([A-Z][A-Za-z&]+(?:\s+[A-Z][A-Za-z&]+)?)\s+Cloud\b")
NON_SF_VENDOR = re.compile(r"\b(google|aws|amazon|azure|microsoft|oracle|ibm|sap|adobe|workday|veeva|private|public|hybrid|the|a|any|multi|apple|icloud|digital\s+ocean|alibaba|vmware|cisco|blackbaud|zoho|hubspot|ellucian|anthology|raiser'?s?\s+edge|nxt|power\s+bi|dynamics)\b", re.I)
SF_CTX = re.compile(r"salesforce|sfdc|\bclouds?\b.*(salesforce)|lightning", re.I)

# Certification names containing a Cloud name are handled by the certification rule.
CERT_NAME = re.compile(r"\b(" + "|".join(re.escape(n) for n in CLOUD_NAMES) + r")\s+(consultant|specialist|administrator|developer|accredited\s+professional|email\s+specialist)\b", re.I)

PREFERRED_CUE = re.compile(r"\b(preferred|preferably|a\s+plus|is\s+a\s+plus|nice[\s-]to[\s-]have|bonus|desired|desirable|ideal(ly)?|optional|helpful|advantage(ous)?|beneficial|would\s+be\s+great|welcome|not\s+required|appreciated|big\s+plus|added\s+plus)\b", re.I)
NEGATED_REQ = re.compile(r"\b(not\s+(required|necessary|a\s+requirement)|no\s+(prior\s+)?\w+(\s+\w+){0,3}\s+(experience\s+)?(is\s+)?(required|necessary|needed))\b", re.I)
REQUIRED_CUE = re.compile(r"\b(required|requires?|must|minimum|at\s+least|\d+\+?\s*(\+|plus)?\s*years?|proven|demonstrated|strong|extensive|deep|expert|expertise|hands[\s-]on|solid|significant|essential|mandatory|necessary|need\s+to\s+have|you\s+have|you\s+bring|you('|’)ve)\b", re.I)
EXPERIENCE_WORD = re.compile(r"\b(experience[ds]?|expertise|expert|knowledge|knowledgeable|proficien\w*|background|familiar\w*|worked\s+with|hands[\s-]on|track\s+record|understanding|skilled|mastery|fluency)\b", re.I)
EXAMPLE_CUE = re.compile(r"\b(such\s+as|e\.g\.|for\s+example|like)\b", re.I)
ALTERNATIVE_ANY = re.compile(r"\b(or\s+(similar|equivalent|comparable|other)|or\s+another\s+(crm|platform))\b", re.I)
PRIOR_IN_DUTY = re.compile(r"\b(leverage|apply|bring|using)\s+(your\s+)?(prior|existing|deep|expert|extensive|strong)?\s*(experience|expertise|knowledge)|\byour\s+(prior\s+)?(experience|expertise)\b|\bas\s+an?\s+(expert|seasoned)\b", re.I)


def find_clouds(s: str) -> list[str]:
    masked = CERT_NAME.sub(" [cert-name] ", s) if re.search(r"certif|credential", s, re.I) else s
    found = [m.group(1) for m in _KNOWN.finditer(masked)]
    for m in _GENERIC.finditer(masked):
        name = m.group(0)
        if _KNOWN.search(name):
            continue
        pre = masked[max(0, m.start() - 25): m.start() + len(m.group(1))]
        if NON_SF_VENDOR.search(pre) or NON_SF_VENDOR.search(m.group(1)):
            continue
        if SF_CTX.search(masked):
            found.append(name)
    # normalize
    out = []
    for f in found:
        t = " ".join(w.capitalize() if w.lower() != "and" else "and" for w in f.split())
        if t not in out:
            out.append(t)
    return out


def _clause_of(seg: str, name: str) -> str:
    idx = seg.lower().find(name.lower())
    if idx < 0:
        return seg
    start = max(seg.rfind(",", 0, idx), seg.rfind("(", 0, idx), seg.rfind(";", 0, idx)) + 1
    ends = [i for i in (seg.find(",", idx), seg.find(")", idx), seg.find(";", idx)) if i >= 0]
    end = min(ends) if ends else len(seg)
    return seg[start:end]


def classify_mention(seg: Segment, name: str) -> tuple[str, str]:
    """Return (kind, why). kind in: required | preferred | duty | mention | ambiguous | alternative."""
    s = seg.text
    clause = _clause_of(s, name)
    if NEGATED_REQ.search(s):
        return "preferred", "explicitly not required"
    if PREFERRED_CUE.search(clause):
        return "preferred", "preferred/optional wording"
    if ALTERNATIVE_ANY.search(s):
        return "alternative", "'or similar/equivalent' alternative offered"
    seg_pref = bool(PREFERRED_CUE.search(s))
    seg_req = bool(REQUIRED_CUE.search(s))
    exp = bool(EXPERIENCE_WORD.search(s))
    example = bool(EXAMPLE_CUE.search(s))

    if seg.section == "preferred":
        return ("ambiguous", "required wording under a preferred heading") if re.search(r"\b(required|must)\b", s, re.I) else ("preferred", "listed under preferred/nice-to-have heading")
    if seg_pref and seg_req:
        return "ambiguous", "sentence mixes required and preferred wording"
    if seg_pref:
        return "preferred", "preferred/optional wording"
    if seg.section == "responsibilities":
        if PRIOR_IN_DUTY.search(s):
            return "required", "responsibility explicitly demands prior expertise"
        return "duty", "work with the product after hire; prior experience not stated as required"
    if seg.section == "required":
        if exp and example:
            return "ambiguous", "named only as an example ('such as'/'e.g.') in requirements"
        if exp or seg_req:
            return "required", "listed in required qualifications"
        return "ambiguous", "listed in requirements without clear experience wording"
    # section unknown / other
    if exp and re.search(r"\b(required|must|minimum|mandatory|essential)\b", s, re.I):
        return "required", "explicit required wording"
    if exp and seg_req:
        return "ambiguous", "experience wording without a clear required/preferred section"
    if exp:
        return "ambiguous", "experience wording without a clear required/preferred section"
    return "mention", "mentioned only"


def evaluate(segments: list[Segment], url: str | None, authoritative: bool) -> RuleResult:
    src = "employer_page" if authoritative else "third_party"
    required, ambiguous, other = [], [], []
    for seg in segments:
        for name in find_clouds(seg.text):
            kind, why = classify_mention(seg, name)
            item = {"cloud": name, "kind": kind, "why": why, "section": seg.section, "excerpt": excerpt(seg.text)}
            (required if kind == "required" else ambiguous if kind == "ambiguous" else other).append(item)
    data = {"required": required, "ambiguous": ambiguous, "acceptable": other}
    ev = [Evidence(f"[{i['cloud']} – {i['kind']}] {i['excerpt']}", url, src) for i in (required + ambiguous + other)[:5]]
    if required:
        names = sorted({i["cloud"] for i in required})
        return RuleResult("cloud", FAIL, f"Hard requirement for prior {', '.join(names)} experience", ev, data)
    if ambiguous:
        names = sorted({i["cloud"] for i in ambiguous})
        return RuleResult("cloud", UNCLEAR, f"Required vs preferred unclear for {', '.join(names)}", ev, data)
    if other:
        names = sorted({i["cloud"] for i in other})
        return RuleResult("cloud", PASS, f"{', '.join(names)} mentioned but not a hard prior-experience requirement", ev, data)
    return RuleResult("cloud", PASS, "No named Salesforce Cloud mentioned", [], data)

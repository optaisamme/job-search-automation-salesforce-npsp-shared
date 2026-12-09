"""Map a job title to an approved search track / title family."""
from __future__ import annotations

import re


def _c(p: str) -> re.Pattern:
    return re.compile(p, re.I)


class TitleMatcher:
    def __init__(self, profile: dict, skills: list[dict] | None = None):
        from .skills_match import SkillsMatcher
        self.skills = SkillsMatcher(profile.get("skills_matching"), skills)
        self.families = [
            {"track": t["track"], "family": t["family"], "include": [_c(p) for p in t["include"]]}
            for t in profile["titles"]
        ]
        tr = profile.get("title_rules", {})
        self.exclude = [_c(p) for p in tr.get("exclude", [])]
        # plain title words to skip: whole words or phrases, title only (the posting text is never checked)
        self.exclude += [_c(r"\b" + r"\s+".join(map(re.escape, w.split())) + r"\b")
                         for w in tr.get("exclude_words", []) if isinstance(w, str) and w.strip()]
        self.fund_ctx = [w.lower() for w in tr.get("fundraising_context", [])]

    def match(self, title: str, text: str = "") -> dict | None:
        t = re.sub(r"\s+", " ", title or "").strip()
        if not t:
            return None
        if any(p.search(t) for p in self.exclude):
            return None
        low_text = (text or "").lower()
        sf_in_title = bool(re.search(r"salesforce|sfdc", t, re.I))
        sf_in_text = "salesforce" in low_text or "sfdc" in low_text
        title_matched = False
        for f in self.families:
            if not any(p.search(t) for p in f["include"]):
                continue
            title_matched = True
            fam = f["family"]
            # Generic titles need Salesforce in the posting body.
            if not sf_in_title and not sf_in_text:
                continue
            if fam.startswith("A2") and not sf_in_title:
                # generic Business Systems Analyst: require substantive Salesforce focus
                if low_text.count("salesforce") < 2:
                    continue
            if fam.startswith(("B2", "B4")) and not any(w in low_text for w in self.fund_ctx):
                continue
            return {"track": f["track"], "family": fam}
        if title_matched:
            return None   # one of your titles, but a title condition failed: not a skills match either
        return self.skills.match(t, text)   # other titles: skills-based matching (when on)

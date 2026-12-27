"""Separate attributable evidence, search leads and creative hypotheses."""

import os
from urllib.parse import urlsplit

from .common import DATA, load
from .network import post

FOCUS = {
    "notes_and_reviews": "(site:fragrantica.com OR site:parfumo.com) notes perfumer",
    "inci_ingredients": '"Alcohol Denat" "Parfum" ingredients OR INCI',
    "gcms_and_diy_formula": "(site:reddit.com/r/DIYfragrance OR site:basenotes.com) formula OR GC-MS OR accord",
    "perfumer_signature": "perfumer interview aroma chemicals signature",
}
REVERSE = load(DATA / "kb/reverse.json")


def intel(home, perfume_name, search_focus):
    bank = REVERSE["perfumes"].copy()
    if (home / "intel.json").is_file():
        bank.extend(load(home / "intel.json"))
    evidence = [
        r
        for r in bank
        if r["perfume_name"].casefold() == perfume_name.casefold()
        and r["focus"] in search_focus
        and r["summary"].strip()
        and urlsplit(r["url"]).scheme == "https"
        and urlsplit(r["url"]).hostname
    ]
    queries = {focus: f'"{perfume_name}" {FOCUS[focus]}' for focus in dict.fromkeys(search_focus)}
    key = os.getenv("TAVILY_API_KEY")
    leads = []
    errors = []
    if key:
        for focus, query in queries.items():
            try:
                reply = post(
                    "https://api.tavily.com/search", {"query": query, "max_results": 3}, key
                )
                for r in reply["results"][:3]:
                    if urlsplit(r["url"]).scheme == "https" and r["content"].strip():
                        leads.append(
                            {"focus": focus, "url": r["url"], "summary": r["content"][:420]}
                        )
            except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                errors.append(focus)
    return {
        "evidence": evidence,
        "unverified": leads,
        "queries": queries,
        "errors": errors,
        "missing_verified": [k for k in queries if not any(x["focus"] == k for x in evidence)],
    }


def substitutes(home, target_ingredient, constraint=None):
    bank = list(REVERSE["substitutes"])
    custom = home / "substitutes.json"
    if custom.is_file():
        bank.extend(load(custom))
    query = target_ingredient.strip().casefold()
    hypotheses = []
    for row in bank:
        names = [row["target"], *row.get("aliases", [])]
        if not any(query == n.casefold() or query in n.casefold() for n in names):
            continue
        if constraint is not None and row.get("constraint") != constraint:
            continue
        hypotheses.append(dict(row))
    return {
        "target_ingredient": target_ingredient,
        "constraint": constraint,
        "hypotheses": hypotheses,
        "verified_safe": False,
        "note": "替代方案仅作调香推演假设；任何替换组合均需独立核对 IFRA 限值与实测嗅觉表现。",
    }
